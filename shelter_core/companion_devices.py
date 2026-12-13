"""Сопряжённые устройства пульта (телефон, планшет, Telegram) и защита от повторов.

Сопряжение: окно Джарвиса показывает одноразовый код (6 цифр, 5 минут),
телефон вводит код и имя — получает свой ключ. На диске хранится только хэш
ключа, поэтому файл устройств не даёт доступа. Отозванное устройство больше
ничего не выполняет. Старый общий токен (secrets/companion_token.txt) работает
как устройство «Основной ключ», пока его не отозвать.

Повтор одного запроса (обрыв связи, двойное нажатие, переотправка сообщения)
опознаётся по request_id и возвращает прежний ответ, ничего не выполняя снова.
"""

from shelter_core.paths import ROOT_DIR

import hashlib
import hmac
import json
import os
import secrets
import tempfile
import threading
import time

ROOT = ROOT_DIR
STORE = os.path.join(ROOT, "data", "companion_devices.json")
CODE_TTL = 300
REQUEST_TTL = 600

_lock = threading.Lock()
_codes = {}            # код -> (срок действия, тип устройства)
_requests = {}         # (устройство, request_id) -> (время, ответ)


def _hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _load(*, for_update=False):
    try:
        with open(STORE, encoding="utf-8") as f:
            data = json.load(f)
        if (not isinstance(data, dict) or not isinstance(data.get("devices"), list)
                or not isinstance(data.get("legacy_revoked", False), bool)
                or not all(isinstance(d, dict) and isinstance(d.get("id"), str)
                           and isinstance(d.get("revoked"), bool)
                           and isinstance(d.get("hash"), str) and d["hash"].isascii()
                           and isinstance(d.get("last_seen", 0), (int, float))
                           for d in data["devices"])):
            raise ValueError("invalid device list")
        return data
    except FileNotFoundError:
        return {"devices": []}
    except (OSError, ValueError) as error:
        # Unreadable is not a fresh profile. Preserve revocations and the original file.
        if for_update:
            raise ValueError("Не удалось прочитать список устройств. Проверьте data/companion_devices.json.") from error
        return {"devices": [], "legacy_revoked": True}


def _save(data):
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=os.path.dirname(STORE), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(temporary, STORE)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def pairing_code(*, kind=None):
    """Issue a one-time code; a QR phone code cannot be redeemed by Telegram."""
    with _lock:
        now = time.time()
        retired = {code for code, (until, scope) in _codes.items() if until <= now or (kind and scope == kind)}
        for old in retired:
            del _codes[old]
        code = f"{secrets.randbelow(1_000_000):06d}"
        while code in _codes or code in retired:
            code = f"{secrets.randbelow(1_000_000):06d}"
        _codes[code] = (now + CODE_TTL, kind)
    return {"code": code, "expires": CODE_TTL}


def _claim_code(code, kind):
    with _lock:
        until, scope = _codes.get(code, (0, None))
        if until <= time.time() or (scope is not None and scope != kind):
            return False
        del _codes[code]
        return True


def pair(code, name, kind="phone"):
    """Обменять код на ключ устройства. -> (id, ключ) или ValueError."""
    code = str(code or "").strip()
    if not _claim_code(code, kind):
        raise ValueError("код неверный или устарел — получите новый в окне Джарвиса")
    token = secrets.token_urlsafe(32)
    device = {"id": "dev_" + secrets.token_hex(4), "name": str(name or "Устройство").strip()[:40] or "Устройство",
              "kind": kind, "hash": _hash(token), "created": time.time(), "last_seen": time.time(), "revoked": False}
    with _lock:
        data = _load(for_update=True)
        data["devices"].append(device)
        _save(data)
    return device["id"], token


def pair_chat(code, chat_id, name):
    """Telegram: «/start 123456» от владельца — запомнить его чат (ключа нет, вход по номеру чата)."""
    code = str(code or "").strip()
    if not _claim_code(code, "telegram"):
        raise ValueError("код неверный или устарел")
    device = {"id": "tg_" + secrets.token_hex(4), "name": str(name or "Telegram")[:40], "kind": "telegram",
              "chat": int(chat_id), "hash": "", "created": time.time(), "last_seen": time.time(), "revoked": False}
    with _lock:
        data = _load(for_update=True)
        data["devices"] = [d for d in data["devices"] if d.get("chat") != int(chat_id)] + [device]
        _save(data)
    return device["id"]


def chat_device(chat_id):
    """Сопряжённый и не отозванный чат Telegram -> устройство, иначе None."""
    for device in _load()["devices"]:
        if device.get("kind") == "telegram" and device.get("chat") == chat_id and not device.get("revoked"):
            return {k: v for k, v in device.items() if k != "hash"}
    return None


def verify(token, legacy=""):
    """Ключ -> устройство (без хэша) или None. Отозванное — None."""
    if not isinstance(token, str) or not token or not token.isascii():
        return None
    digest = _hash(token)
    with _lock:
        data = _load()
        for device in data["devices"]:
            if device.get("hash") and hmac.compare_digest(device.get("hash", ""), digest):
                if device.get("revoked"):
                    return None
                if time.time() - device.get("last_seen", 0) > 60:
                    device["last_seen"] = time.time()
                    _save(data)
                return {k: v for k, v in device.items() if k != "hash"}
        if legacy and hmac.compare_digest(token, legacy) and not data.get("legacy_revoked"):
            return {"id": "legacy", "name": "Основной ключ", "kind": "phone", "revoked": False}
    return None


def devices():
    data = _load()
    out = [{k: v for k, v in d.items() if k != "hash"} for d in data["devices"]]
    out.append({"id": "legacy", "name": "Основной ключ (общий)", "kind": "phone", "revoked": bool(data.get("legacy_revoked")),
                "created": 0, "last_seen": 0})
    return out


def revoke(device_id):
    with _lock:
        data = _load(for_update=True)
        if device_id == "legacy":
            data["legacy_revoked"] = True
        else:
            found = [d for d in data["devices"] if d["id"] == device_id]
            if not found:
                raise ValueError("нет такого устройства")
            found[0]["revoked"] = True
        _save(data)


def remember(device_id, request_id, run):
    """Выполнить один раз: повтор того же request_id вернёт прежний ответ.

    run() вызывается только для нового запроса. Без request_id — без защиты (старые клиенты)."""
    if not request_id:
        return run(), False
    key = (device_id, str(request_id)[:80])
    now = time.monotonic()
    with _lock:
        for old in [k for k, (t, _) in _requests.items() if now - t > REQUEST_TTL]:
            del _requests[old]
        if key in _requests:
            result = _requests[key][1]
            if isinstance(result, ValueError):
                raise ValueError(str(result))
            return result, True
        _requests[key] = (now, {"accepted": True, "pending": True})
    try:
        result = run()
    except Exception as error:
        # Don't retry a potentially partial action or retain its traceback.
        reason = str(error) if isinstance(error, (ValueError, TypeError, IndexError, KeyError)) else "Ошибка выполнения команды"
        with _lock:
            _requests[key] = (time.monotonic(), ValueError(reason))
        raise
    with _lock:
        _requests[key] = (time.monotonic(), result)
    return result, False
