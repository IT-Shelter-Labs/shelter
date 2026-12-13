"""Игровой режим и приглушение звука.

busy()   — на переднем плане игра или программа из ui.busy_apps.
display() — отдельно определяет занятые экраны для размещения персонажа.
duck()   — приглушить остальные программы, пока Джарвис слушает и говорит;
restore() — вернуть громкость. Исходные уровни сохраняются в файл, чтобы
           после аварийного завершения громкость вернулась при следующем запуске.
earcon() — короткий сигнал: «слышу» и «сделано» — вместо фраз во время игры.

Всё — несколько системных вызовов, без фоновых потоков.
"""

from shelter_core.paths import ROOT_DIR

import ctypes
from dataclasses import dataclass
from functools import lru_cache
import json
import os
import threading
import time

import numpy as np

ROOT = ROOT_DIR
DUCK_STATE = os.path.join(ROOT, "logs", "ducked.json")

_lock = threading.Lock()
_ducked = {}          # pid -> исходная громкость


@dataclass(frozen=True)
class Display:
    in_game: bool = False
    fullscreen: tuple = ()  # physical monitor centres, foreground first
    windowed: tuple = ()

    @property
    def occupied(self):
        return self.fullscreen + tuple(p for p in self.windowed if p not in self.fullscreen)


OWN_PROCESSES = {"jarvis.exe", "jarvis-hud.exe", "shelter.exe"}
GAME_PROCESSES = {"minecraft.windows.exe", "factorio.exe", "hoi4.exe", "dota2.exe",
                  "cs2.exe", "valorant-win64-shipping.exe", "fortniteclient-win64-shipping.exe"}
_display_cache = None


def _classify(foreground, apps, active, fullscreen, foreground_full):
    configured = bool(foreground and foreground not in OWN_PROCESSES and foreground in apps)
    game = configured or (foreground_full and (foreground in GAME_PROCESSES or foreground.endswith("-win64-shipping.exe")))
    return Display(game, tuple(fullscreen), (active,) if configured and active else ())


@lru_cache(maxsize=1)
def _display_api():
    from ctypes import wintypes as w

    user = ctypes.WinDLL("user32")
    dwm = ctypes.WinDLL("dwmapi")
    user.GetForegroundWindow.restype = w.HWND
    user.MonitorFromWindow.restype = w.HANDLE
    user.MonitorFromWindow.argtypes = [w.HWND, w.DWORD]
    user.GetMonitorInfoW.argtypes = [w.HANDLE, ctypes.c_void_p]

    class MonitorInfo(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("bounds", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]

    set_dpi = getattr(user, "SetThreadDpiAwarenessContext", None)
    if set_dpi:
        set_dpi.restype = ctypes.c_void_p
        set_dpi.argtypes = [ctypes.c_void_p]
    return user, dwm, MonitorInfo, set_dpi


def _windows_display(apps):
    from ctypes import wintypes as w
    import psutil

    user, dwm, MonitorInfo, set_dpi = _display_api()
    fg = user.GetForegroundWindow()
    pid = w.DWORD()
    user.GetWindowThreadProcessId(w.HWND(fg), ctypes.byref(pid))
    try:
        process = psutil.Process(pid.value).name().lower() if pid.value else ""
    except psutil.Error:
        process = ""

    def inspect():
        # DWM bounds are physical pixels. Request monitor coordinates in the same
        # space even when the Python host is not DPI-aware.
        monitors = {}

        def monitor(hwnd):
            handle = user.MonitorFromWindow(hwnd, 0)
            if handle not in monitors:
                info = MonitorInfo()
                info.size = ctypes.sizeof(info)
                if not handle or not user.GetMonitorInfoW(handle, ctypes.byref(info)):
                    return None
                r = info.bounds
                monitors[handle] = (((r.left + r.right) // 2, (r.top + r.bottom) // 2), r, info.work)
            return monitors[handle]

        active = monitor(fg) if fg else None
        fullscreen = []
        covered = set()
        foreground_full = False
        # EnumWindows is front to back. Keep playing video on a second display
        # even if focus moves away. Ignore minimized, cloaked and overlay windows.
        @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        def visit(handle, _):
            nonlocal foreground_full
            h = w.HWND(handle)
            if not user.IsWindowVisible(h) or user.IsIconic(h):
                return True
            if user.GetWindowLongW(h, -20) & (0x80 | 0x08000000):  # tool / noactivate
                return True
            item = monitor(handle)
            if not item or item[0] in covered:
                return True
            center, m, work = item
            cloaked = w.DWORD()
            dwm.DwmGetWindowAttribute(h, 14, ctypes.byref(cloaked), 4)
            if cloaked.value:
                return True
            r = w.RECT()
            if dwm.DwmGetWindowAttribute(h, 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:
                if not user.GetWindowRect(h, ctypes.byref(r)):
                    return True
            if not (r.left <= center[0] < r.right and r.top <= center[1] < r.bottom):
                return True
            name = ctypes.create_unicode_buffer(96)
            user.GetClassNameW(h, name, len(name))
            if name.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
                return True
            covered.add(center)
            style = user.GetWindowLongW(h, -16)
            # A maximized framed window can cover a monitor with an auto-hidden taskbar.
            # With a visible taskbar, DWM bounds distinguish it from browser fullscreen.
            if (style & 0x00C40000 == 0x00C40000 and work.right - work.left == m.right - m.left
                    and work.bottom - work.top == m.bottom - m.top
                    or handle == fg and process in OWN_PROCESSES):
                return True
            if r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom:
                if handle == fg:
                    fullscreen.insert(0, center)
                    foreground_full = True
                else:
                    fullscreen.append(center)
            return True

        user.EnumWindows(visit, 0)
        return _classify(process, apps, active and active[0], fullscreen, foreground_full)

    previous = set_dpi(-4) if set_dpi else None
    try:
        return inspect()
    finally:
        if previous:
            set_dpi(previous)


def display(config):
    global _display_cache
    if os.name != "nt":
        return Display()
    apps = tuple(str(a).strip().lower() for a in (config.get("ui") or {}).get("busy_apps") or [])
    now = time.monotonic()
    cached = _display_cache
    if cached and cached[1] == apps and now - cached[0] < 0.75:
        return cached[2]
    try:
        result = _windows_display(apps)
    except (OSError, AttributeError):
        result = Display()
    _display_cache = (now, apps, result)
    return result


def busy(config):
    return display(config).in_game


# ------------------------------------------------------------- приглушение

def _sessions():
    from pycaw.pycaw import AudioUtilities
    own = os.getpid()
    for session in AudioUtilities.GetAllSessions():
        if session.Process and session.ProcessId != own and session.Process.name().lower() not in (
                "python.exe", "pythonw.exe", "jarvis-hud.exe"):
            yield session


def duck(level):
    """Приглушить другие программы до level (0..1 от их громкости). Повторный вызов — ничего."""
    if os.name != "nt" or level >= 1.0:
        return
    with _lock:
        if _ducked:
            return
        try:
            for session in _sessions():
                volume = session.SimpleAudioVolume
                current = volume.GetMasterVolume()
                if current > 0.01:
                    _ducked[session.ProcessId] = current
                    volume.SetMasterVolume(current * level, None)
        except Exception as error:
            print(f"[duck] {error}")
        if _ducked:
            _write_state()


def restore():
    """Вернуть громкость, которую убавил duck()."""
    with _lock:
        if not _ducked:
            return
        try:
            for session in _sessions():
                original = _ducked.get(session.ProcessId)
                if original is not None:
                    session.SimpleAudioVolume.SetMasterVolume(original, None)
        except Exception as error:
            print(f"[duck] {error}")
        _ducked.clear()
        _write_state()


def ducked():
    return bool(_ducked)


def _write_state():
    try:
        os.makedirs(os.path.dirname(DUCK_STATE), exist_ok=True)
        if _ducked:
            with open(DUCK_STATE, "w", encoding="utf-8") as file:
                json.dump({str(k): v for k, v in _ducked.items()}, file)
        elif os.path.exists(DUCK_STATE):
            os.remove(DUCK_STATE)
    except OSError:
        pass


def recover():
    """Прошлый запуск умер с приглушённым звуком — вернуть громкость."""
    try:
        with open(DUCK_STATE, encoding="utf-8") as file:
            saved = {int(k): float(v) for k, v in json.load(file).items()}
    except (OSError, ValueError):
        return
    with _lock:
        _ducked.update(saved)
    restore()


# ---------------------------------------------------------------- сигналы

_tones = {}


def _tone(kind, rate=48000):
    if kind not in _tones:
        # Две мягкие ноты: «слышу» — вверх, «сделано» — вниз, «ошибка» — низкая.
        notes = {"wake": (880.0, 1320.0), "done": (1320.0, 990.0), "error": (330.0, 262.0)}[kind]
        parts = []
        for freq in notes:
            t = np.arange(int(rate * 0.07)) / rate
            envelope = np.sin(np.pi * t / t[-1]) ** 2
            parts.append(0.18 * envelope * np.sin(2 * np.pi * freq * t))
        _tones[kind] = np.concatenate(parts).astype(np.float32)
    return _tones[kind]


def earcon(kind="wake"):
    """Сыграть сигнал, не дожидаясь конца (свой поток вывода, не мешает речи)."""
    def play():
        # Отдельный поток вывода: общий sd.play занят фразами голоса и оборвал бы их.
        try:
            import sounddevice as sd
            with sd.OutputStream(samplerate=48000, channels=1, dtype="float32") as stream:
                stream.write(_tone(kind).reshape(-1, 1))
        except Exception as error:
            print(f"[earcon] {error}")
    threading.Thread(target=play, name="earcon", daemon=True).start()
