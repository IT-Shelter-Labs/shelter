"""Run the optional OpenANI-1 CPU generator without blocking the avatar renderer."""
import base64
import hashlib
import importlib.util
from pathlib import Path
import secrets
import subprocess
import tempfile
import threading
import time
import urllib.request
import wave

from shelter_core.paths import ROOT_DIR

_lock = threading.Lock()


def _checkpoint(engine):
    path = Path(ROOT_DIR, "models", "openani", "openani-1-body.safetensors")
    if path.is_file() and path.stat().st_size == engine.BODY_BYTES:
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() == engine.BODY_SHA256:
                return path
    path.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    request = urllib.request.Request(engine.BODY_URL, headers={"User-Agent": "Shelter OpenANI"})
    deadline = time.monotonic() + 50
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        part = Path(folder, path.name)
        with urllib.request.urlopen(request, timeout=15) as response, part.open("xb") as target:
            total = 0
            while chunk := response.read(256 * 1024):
                total += len(chunk)
                if total > engine.BODY_BYTES or time.monotonic() > deadline:
                    raise ValueError("Загрузка модели OpenANI-1 не завершилась. Попробуйте ещё раз.")
                target.write(chunk)
                digest.update(chunk)
        if total != engine.BODY_BYTES or digest.hexdigest() != engine.BODY_SHA256:
            raise ValueError("Контрольная сумма весов OpenANI-1 не совпадает")
        part.replace(path)
    return path


def generate(data, config=None):
    from tools import bake_openani as engine

    gesture, duration, style = data.get("gesture"), data.get("duration"), data.get("style")
    if gesture not in (*engine.GESTURES, "speech", "description", "keyframes"):
        raise ValueError("Выберите движение OpenANI-1")
    if type(duration) is not int or not 3 <= duration <= 20 or type(style) is not int or not 0 <= style <= 82:
        raise ValueError("Длительность 3–20 секунд, стиль 0–82")
    speech = Path(data["speech"]) if type(data.get("speech")) is str and data["speech"] else None
    destination = Path(data["output"]) if type(data.get("output")) is str and data["output"] else None
    if destination is not None and (not destination.is_absolute() or destination.suffix.lower() != ".vrma"):
        raise ValueError("Выберите путь для файла .vrma")
    if destination is not None and destination.exists():
        raise ValueError("Файл .vrma уже существует. Выберите другое имя.")
    if gesture in ("description", "keyframes"):
        from shelter_core import avatar_choreography
        frames = data.get("frames") if gesture == "keyframes" else None
        if gesture == "keyframes" and not isinstance(frames, list):
            raise ValueError("Добавьте массив ключевых кадров")
        payload = avatar_choreography.bake(data.get("description"), duration, config or {}, frames)
        if destination is not None:
            with destination.open("xb") as file:
                file.write(payload)
        return {"vrma": base64.b64encode(payload).decode("ascii")}
    if gesture == "speech" and speech is None:
        raise ValueError("Выберите запись WAV")
    if speech is not None:
        if speech.suffix.lower() != ".wav" or speech.stat().st_size > 16 * 1024**2:
            raise ValueError("Выберите локальный WAV размером до 16 МБ")
        with wave.open(str(speech), "rb") as recording:
            if not 0 < recording.getnframes() / recording.getframerate() <= 20:
                raise ValueError("Запись WAV должна быть не длиннее 20 секунд")
    if any(importlib.util.find_spec(module) is None for module in ("torch", "scipy", "numpy")):
        raise ValueError("Для генерации нужны PyTorch, SciPy и NumPy в Python Shelter")
    if not _lock.acquire(blocking=False):
        raise ValueError("Дождитесь завершения текущей генерации")
    try:
        weights = _checkpoint(engine)
        payload = engine.bake(weights, gesture, duration, style, speech, seed=secrets.randbelow(2**30), timeout=58)
        if destination is not None:
            with destination.open("xb") as file:
                file.write(payload)
        return {"vrma": base64.b64encode(payload).decode("ascii")}
    except subprocess.TimeoutExpired as error:
        raise ValueError("OpenANI-1 не успела создать движение. Уменьшите длительность.") from error
    finally:
        _lock.release()
