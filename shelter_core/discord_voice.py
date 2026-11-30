"""An owner-scoped Discord voice connection through the Node voice adapter."""
import base64
import binascii
from contextlib import contextmanager, suppress
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import urllib.request

from shelter_core import channel_conversation, tasks
from shelter_core.discord_link import _id, bot_token
from shelter_core.discord_node import distribution, node_info, npm_command
from shelter_core.paths import ROOT_DIR
from shelter_core.process_runtime import service_options

ROOT = Path(ROOT_DIR) / "discord_voice"
MAX_AUDIO = 18 * 48000 * 4
MAX_STOP_PCM_ENCODED = 3 * 48000 * 4 // 3 * 4
MAX_REPLY_FRAMES = 45 * 48000
PCM_CHUNK_BYTES = 48000 * 4
LONG_UTTERANCE_REPLY = "Фраза слишком длинная. Разбейте её на несколько коротких."
CHILD_ENV = set((
    "PATH PATHEXT SYSTEMROOT WINDIR SYSTEMDRIVE COMSPEC TEMP TMP TMPDIR APPDATA LOCALAPPDATA "
    "USERPROFILE HOMEDRIVE HOMEPATH HOME LANG LC_ALL HTTP_PROXY HTTPS_PROXY NO_PROXY ALL_PROXY "
    "NODE_EXTRA_CA_CERTS PROCESSOR_ARCHITECTURE PROCESSOR_ARCHITEW6432"
).split())
ERRORS = {
    "token": "Discord отклонил токен бота.",
    "gateway": "Не удалось подключиться к Discord. Проверьте сеть и токен бота.",
    "guild": "Бот не видит указанный сервер Discord.",
    "owner-id": "В поле «Ваш ID пользователя» укажите ID своего аккаунта, отличный от ID бота.",
    "owner-voice": "Войдите в обычный голосовой канал на настроенном сервере Discord.",
    "owner-left": "Голосовой сеанс завершён после выхода из канала.",
    "permissions": "Боту нужны права «Просматривать канал», «Подключаться» и «Говорить».",
    "channel-full": "В голосовом канале нет места для бота. Освободите место или войдите в другой канал.",
    "voice-signalling": "Discord не выдал данные голосового сервера. Проверьте канал и попробуйте подключиться снова.",
    "voice-socket": "Не удалось установить WebSocket-соединение с голосовым сервером Discord. Проверьте сеть или прокси.",
    "voice-udp": "Discord не подтвердил UDP-соединение для звука. Проверьте, пропускает ли его ваша сеть.",
    "voice-protocol": "Discord не подтвердил параметры шифрования звука. Переподключитесь или обновите голосовой компонент.",
    "voice": "Discord не подтвердил голосовое подключение. Проверьте права и доступ сети к голосу Discord.",
    "reconnect": "Голосовое соединение Discord не восстановилось. Войдите в канал и подключите бота снова.",
    "bridge": "Ошибка голосового клиента Discord. Переустановите компонент.",
}
AUDIO_ISSUES = {
    "bot-deaf": "Бот не слышит канал. Проверьте, включён ли ему звук на сервере Discord.",
    "bot-muted": "Бот не может говорить. Проверьте, включён ли ему микрофон на сервере Discord.",
    "owner-server-muted": "Ваш микрофон отключён сервером Discord. Попросите модератора включить его.",
    "owner-server-deaf": "Ваш звук отключён сервером Discord. Попросите модератора включить его.",
    "owner-muted": "Включите свой микрофон в Discord, чтобы бот услышал вас.",
    "owner-deaf": "Включите звук в Discord, чтобы слышать ответы бота.",
}


def _pcm_chunks(sentence, frame_limit):
    from contextlib import closing
    import numpy as np
    from scipy.signal import resample_poly
    from shelter_core import voice

    with closing(voice.synthesize_chunks(sentence, cache=False)) as chunks:
        for rate, output in chunks:
            tasks.check()
            if rate <= 0 or not len(output):
                continue
            samples = np.asarray(output)
            if samples.ndim > 1:
                samples = samples[:, 0]
            if np.issubdtype(samples.dtype, np.floating):
                samples = samples * 32767
            scale = math.gcd(rate, 48000)
            mono = resample_poly(samples.astype(np.float32), 48000 // scale, rate // scale)
            mono = np.clip(mono[:frame_limit], -32768, 32767).astype("<i2")
            audio = np.repeat(mono, 2).tobytes()
            for offset in range(0, len(audio), PCM_CHUNK_BYTES):
                yield audio[offset:offset + PCM_CHUNK_BYTES]
            frame_limit -= len(mono)
            if not frame_limit:
                return


def _recognize(config, pcm, *, phrases=()):
    from shelter_core import asr
    import numpy as np
    from scipy.signal import resample_poly

    raw = base64.b64decode(pcm, validate=True)
    if not 0 < len(raw) <= MAX_AUDIO or len(raw) % 4:
        raise ValueError("Некорректный голосовой пакет Discord.")
    samples = np.frombuffer(raw, dtype="<i2").reshape(-1, 2).mean(axis=1).astype(np.float32) / 32768
    return asr.transcribe_recording(resample_poly(samples, 1, 3), config, phrases=phrases)[:2000].strip()


class Bridge:
    def __init__(self):
        self.lock = threading.RLock()
        self.process = None
        self.installer = None
        self.turn = None
        self.current_turn = None
        self.pending_reply = None
        self.conversation = channel_conversation.Conversation()
        self.stop_probe = threading.Lock()
        self.phase = "idle"
        self.error = ""
        self.audio_issue = ""
        self.channel = ""
        self.bot = ""
        self.timings = None
        self.watchdog = None
        self.install_step = None
        self.connect_step = None

    def installed(self):
        try:
            declared = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["dependencies"]
            return all(json.loads((ROOT / "node_modules" / name / "package.json").read_text(
                encoding="utf-8"))["version"] == version for name, version in declared.items())
        except (OSError, ValueError, KeyError):
            return False

    def status(self):
        with self.lock:
            node, version = node_info()
            return {"phase": self.phase, "installed": self.installed(), "node": bool(node), "nodeVersion": version,
                    "managedNodeAvailable": distribution() is not None,
                    "error": self.error, "audioIssue": self.audio_issue,
                    "channel": self.channel, "bot": self.bot, "timings": self.timings,
                    "installStep": self.install_step, "connectStep": self.connect_step, "turn": self.current_turn}

    def _start(self, args, protocol=False):
        options = service_options()
        options.update(stdin=subprocess.PIPE if protocol else subprocess.DEVNULL,
                       stdout=subprocess.PIPE if protocol else subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        environment = {key: value for key, value in os.environ.items() if key.upper() in CHILD_ENV}
        # urllib discovers Windows' system proxy even when the environment has
        # no proxy variables. Node and npm need the same settings explicitly.
        proxies = urllib.request.getproxies()
        configured = {key.upper() for key in environment}
        for kind in ("http", "https", "no"):
            key = kind.upper() + "_PROXY"
            if key not in configured and proxies.get(kind):
                environment[key] = proxies[kind]
        return subprocess.Popen(args, cwd=ROOT, text=True, encoding="utf-8", errors="replace",
                                bufsize=1, env=environment, **options)

    def install(self):
        with self.lock:
            if self.process or self.installer:
                raise ValueError("Сначала завершите текущую операцию Discord.")
            installer = self._start([sys.executable, "-X", "utf8", str(ROOT.parent / "setup_tool.py"),
                                     "install", "discord-node"], protocol=True)
            installer.stdin.close()
            self.installer = installer
            self.phase, self.error = "installing", ""
            self.install_step = None
            threading.Thread(target=self._wait_install, args=(installer,), daemon=True).start()
        return self.status()

    def _wait_install(self, process):
        error = ""
        timer = threading.Timer(420, self._stop_install, args=(process,))
        timer.daemon = True
        timer.start()
        try:
            for line in process.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get("component") != "discord-node":
                    continue
                if event.get("status") == "error":
                    error = str(event.get("message") or "")[:600]
                if event.get("stage") in ("download", "extract", "install"):
                    with self.lock:
                        if self.installer is process:
                            self.install_step = {key: event.get(key) for key in ("stage", "done", "total")}
        finally:
            process.stdout.close()
            ok = process.wait() == 0
            timer.cancel()
        with self.lock:
            if self.installer is not process:
                return
            node, _ = node_info()
            npm = npm_command(node) if node and ok else None
            if not npm:
                self._finish_install(error or "Не удалось подготовить Node.js для Discord.")
                return
            try:
                self.installer = npm_process = self._start([*npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"])
            except OSError:
                self._finish_install("Не удалось запустить npm для Discord.")
                return
            self.install_step = {"stage": "install"}
        try:
            ok = npm_process.wait(timeout=150) == 0 and self.installed()
        except subprocess.TimeoutExpired:
            npm_process.kill()
            npm_process.wait()
            ok = False
        with self.lock:
            if self.installer is npm_process:
                self._finish_install("" if ok else "Не удалось установить библиотеки Discord. Проверьте доступ к registry.npmjs.org.")

    def _finish_install(self, error):
        self.installer = None
        self.install_step = None
        self.phase = "error" if error else "idle"
        self.error = error

    def _stop_install(self, process):
        with self.lock:
            if self.installer is process and process.poll() is None:
                try:
                    process.terminate()
                except OSError:
                    pass

    def join(self, config):
        if channel_conversation.destination(config) in ("disabled", "unavailable"):
            raise ValueError("Выберите рабочую модель разговора в настройках Shelter.")
        cfg = config.get("discord") or {}
        settings = {"op": "join", "token": bot_token(cfg), "guildId": _id(cfg, "guild_id"), "userId": _id(cfg, "user_id")}
        with self.lock:
            if self.process or self.installer:
                raise ValueError("Сначала завершите текущую операцию Discord.")
            node, _ = node_info()
            if not node or not self.installed():
                raise ValueError("Установите голосовой компонент и Node.js 24.17 или новее.")
            self.process = process = self._start([node, "--use-env-proxy", "--use-system-ca", "bridge.mjs"], protocol=True)
            self.phase, self.error, self.channel, self.bot = "connecting", "", "", ""
            self.conversation = channel_conversation.Conversation()
            self.connect_step = "sign-in"
            self.timings = None
            self.watchdog = threading.Timer(45, self._join_timeout, args=(process,))
            self.watchdog.daemon = True
            self.watchdog.start()
            threading.Thread(target=self._read, args=(process, config, settings), daemon=True).start()
        return self.status()

    def _join_timeout(self, process):
        with self.lock:
            if self.process is process and self.phase == "connecting":
                self.error = "Голосовой клиент Discord не подтвердил подключение за 45 секунд."
                try:
                    process.terminate()
                except OSError:
                    pass

    def _cancel_watchdog(self):
        if self.watchdog is not None:
            self.watchdog.cancel()
            self.watchdog = None

    def _write(self, process, message):
        if self.process is not process:
            return
        process.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
        process.stdin.flush()

    def _clear_turn(self):
        if self.turn:
            self.turn.cancel()
        self.turn = self.current_turn = self.pending_reply = None

    def interrupt(self, turn):
        with self.lock:
            if not self.process or not turn or self.current_turn != turn:
                return
            try:
                self._write(self.process, {"op": "interrupt", "turn": turn})
            finally:
                self._clear_turn()
                self.phase, self.error = "listening", ""

    @contextmanager
    def persona_change(self):
        """Keep Discord turns outside the transition between persona and voice."""
        with self.lock:
            with suppress(OSError):
                self.interrupt(self.current_turn)
            try:
                yield
            finally:
                self.conversation = channel_conversation.Conversation()
                self.timings = None

    def _read(self, process, config, settings):
        try:
            for line in iter(lambda: process.stdout.readline(5_000_000), ""):
                if len(line) >= 5_000_000:
                    break
                event = json.loads(line)
                kind = event.get("kind")
                with self.lock:
                    if self.process is not process:
                        return
                    if kind == "hello" and settings:
                        self._write(process, settings)
                        settings = None
                    elif kind == "connect-step" and self.phase == "connecting":
                        self.connect_step = event.get("step")
                    elif kind == "ready":
                        self._cancel_watchdog()
                        self.connect_step = None
                        self.error = ""
                        self.phase, self.channel, self.bot = "listening", str(event["channel"]), str(event["bot"])
                    elif kind == "reconnecting":
                        self.phase, self.error = "reconnecting", ""
                        self.audio_issue = ""
                        self._clear_turn()
                    elif kind == "audio-status" and self.phase in ("listening", "thinking", "speaking"):
                        self.audio_issue = AUDIO_ISSUES.get(event.get("issue"), "")
                        if self.audio_issue and event.get("stopOutput") is True:
                            self._clear_turn()
                            self.phase = "listening"
                    elif kind == "error":
                        self.error = ERRORS.get(event.get("error"), ERRORS["bridge"])
                    elif kind == "network":
                        self.error = ERRORS["gateway"]
                    elif kind == "interrupted" and self.current_turn and event.get("turn") == self.current_turn:
                        self._clear_turn()
                        self.phase, self.error = "listening", ""
                    elif kind == "stop-candidate" and self.current_turn and event.get("turn") == self.current_turn:
                        pcm = event.get("pcm")
                        if isinstance(pcm, str) and len(pcm) <= MAX_STOP_PCM_ENCODED and self.stop_probe.acquire(blocking=False):
                            threading.Thread(target=self._check_stop, args=(process, config, self.current_turn, pcm),
                                             daemon=True).start()
                    elif kind == "audio-error":
                        if self.phase != "reconnecting" and event.get("turn") == self.current_turn:
                            self._clear_turn()
                            self.error, self.phase = "Не удалось обработать звук Discord.", "listening"
                    elif kind == "playing" and event.get("turn") == self.current_turn:
                        self.phase = "speaking"
                    elif kind == "idle" and event.get("turn") == self.current_turn:
                        if self.pending_reply:
                            profile, question, reply, timings = self.pending_reply
                            if profile is not None:
                                self.timings = timings
                                self.conversation.remember(profile, question, reply)
                        self._clear_turn()
                        self.phase = "listening"
                    elif kind in ("utterance", "utterance-too-long") and self.phase == "listening":
                        token = self.turn = tasks.Token(timeout=90)
                        self.current_turn = event["turn"]
                        self.phase, self.error = "thinking", ""
                        pcm = event["pcm"] if kind == "utterance" else None
                        args = (process, config, self.conversation, token, self.current_turn, pcm)
                        threading.Thread(target=self._reply, args=args, daemon=True).start()
        except (OSError, UnicodeError, ValueError, KeyError, TypeError, AttributeError):
            pass
        finally:
            process.stdout.close()
            self.leave(process, unexpected=True)

    def _check_stop(self, process, config, turn, pcm):
        from shelter_core import voice

        try:
            if _recognize(config, pcm, phrases=voice.STOP_WORDS).casefold() in voice.STOP_WORDS:
                with self.lock:
                    if self.process is process:
                        self.interrupt(turn)
        except Exception:
            # A failed short probe should leave the active reply alone.
            pass
        finally:
            self.stop_probe.release()

    def _reply(self, process, config, conversation, token, turn, pcm):
        from contextlib import closing, nullcontext
        from shelter_core import voice

        error = ""
        first_audio = None
        completed = None
        frames = 0
        try:
            with tasks.scope(token):
                started = time.perf_counter()
                question = _recognize(config, pcm) if pcm is not None else ""
                tasks.check()
                if pcm is None or (question and question.casefold() not in voice.STOP_WORDS):
                    recognized = time.perf_counter()
                    if pcm is None:
                        profile, sentences = None, (("text", LONG_UTTERANCE_REPLY),)
                    else:
                        profile, sentences = conversation.reply(config, question)
                    spoken = []
                    synth_time = 0
                    with (nullcontext() if profile is None else closing(sentences)):
                        for kind, sentence in sentences:
                            if kind != "text":
                                continue
                            synth_started = time.perf_counter()
                            before = frames
                            with closing(_pcm_chunks(sentence, MAX_REPLY_FRAMES - frames)) as chunks:
                                for audio in chunks:
                                    packet = {"op": "play-chunk", "turn": turn,
                                              "pcm": base64.b64encode(audio).decode("ascii")}
                                    with self.lock:
                                        tasks.check()
                                        if self.process is not process or self.turn is not token:
                                            raise tasks.Cancelled()
                                        self._write(process, packet)
                                    frames += len(audio) // 4
                                    if first_audio is None:
                                        first_audio = time.perf_counter() - started
                            synth_time += time.perf_counter() - synth_started
                            if frames >= MAX_REPLY_FRAMES:
                                break
                            if frames > before:
                                spoken.append(sentence)
                    if not frames:
                        raise RuntimeError("Озвучка выбранного персонажа не вернула звук.")
                    timings = {"recognition": round(1000 * (recognized - started)),
                               "model": round(1000 * max(0, time.perf_counter() - recognized - synth_time)),
                               "speech": round(1000 * synth_time), "firstAudio": round(1000 * first_audio)}
                    completed = (profile, question, " ".join(spoken), timings)
                tasks.check()
        except tasks.Cancelled:
            pass
        except (RuntimeError, ValueError) as failure:
            error = str(failure) if not isinstance(failure, binascii.Error) else "Некорректный голосовой пакет Discord."
        except Exception:
            error = "Не удалось распознать фразу или озвучить ответ Discord."
        finally:
            with self.lock:
                if self.process is process and self.turn is token:
                    self.turn = None
                    self.error = error
                    try:
                        if completed and not token.is_set():
                            self.pending_reply = completed
                            self._write(process, {"op": "play-end", "turn": turn})
                        else:
                            self._write(process, {"op": "interrupt" if first_audio is not None else "release", "turn": turn})
                            self.current_turn = None
                            self.phase = "listening"
                    except OSError:
                        pass

    def leave(self, process=None, unexpected=False):
        with self.lock:
            if process is not None and self.process is not process:
                return
            self._cancel_watchdog()
            running = self.process
            try:
                if running and running.poll() is None and not unexpected:
                    self._write(running, {"op": "stop"})
            except OSError:
                pass
            self.process = self.channel = self.bot = None
            self.connect_step = None
            self.timings = None
            self.audio_issue = ""
            self._clear_turn()
            self.conversation = channel_conversation.Conversation()
            self.error = self.error or ERRORS["bridge"] if unexpected else ""
            self.phase = "error" if unexpected else "idle"
        if running:
            running.stdin.close()
            try:
                running.wait(timeout=2)
            except subprocess.TimeoutExpired:
                running.kill()
                running.wait()

    def close(self):
        self.leave()
        with self.lock:
            if self.installer:
                self.installer.terminate()
                self.installer = None
                self.install_step = None


BRIDGE = Bridge()


def api(data, config):
    op = data.get("op")
    if op == "install":
        return BRIDGE.install()
    if op == "join":
        return BRIDGE.join(config)
    if op == "leave":
        BRIDGE.leave()
    elif op == "interrupt":
        BRIDGE.interrupt(data.get("turn"))
    elif op != "status":
        raise ValueError("Неизвестная операция Discord.")
    return {**BRIDGE.status(), "modelDestination": channel_conversation.destination(config)}


def stop():
    BRIDGE.close()
