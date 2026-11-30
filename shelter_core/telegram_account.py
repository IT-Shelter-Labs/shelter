"""Private Telegram account transport for owner-confirmed contact messages."""
import asyncio
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import time
from urllib.request import getproxies, proxy_bypass

from shelter_core import secrets_store, telegram_qr
from shelter_core.paths import ROOT_DIR

SESSION = Path(ROOT_DIR) / "data" / "telegram-account.json"
_lock = threading.RLock()
_login = None
QR_TIMEOUT = 180


class SendRejected(RuntimeError):
    """Telegram definitively refused this send request."""


def _save(data):
    SESSION.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=SESSION.parent, prefix=".telegram-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(secrets_store.encode(json.dumps(data)), file)
        os.replace(temporary, SESSION)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _read():
    try:
        saved = json.loads(secrets_store.decode(json.loads(SESSION.read_text(encoding="utf-8"))))
        if (not isinstance(saved, dict) or type(saved.get("id")) is not int or type(saved.get("api_id")) is not int
                or any(not isinstance(saved.get(key), str) or not saved[key]
                       for key in ("api_hash", "session", "account"))):
            raise ValueError("invalid Telegram account record")
        return saved
    except FileNotFoundError:
        return None
    except (ValueError, TypeError, OSError) as error:
        raise RuntimeError("Не удалось открыть локальный сеанс Telegram. Подключите аккаунт заново.") from error


def status():
    with _lock:
        if _login and _login["until"] <= time.monotonic():
            _clear_login()
        installed = importlib.util.find_spec("telethon") is not None
        needs_proxy_support = installed and _needs_proxy_support()
        availability = {"installed": installed, "needsProxySupport": needs_proxy_support,
                        "qrAvailable": installed and telegram_qr.available()}
        try:
            saved = _read()
        except RuntimeError:
            return {**availability, "phase": "unreadable", "account": ""}
        result = {**availability, "phase": _login["phase"] if _login else "connected" if saved else "disconnected",
                  "account": saved["account"] if saved else ""}
        if result["phase"] == "qr":
            result.update(qrImage=_login["image"], qrExpiresAt=_login["expires"], qrError=_login["error"])
        return result


def _clear_login():
    global _login
    if _login and _login.get("stop"):
        _login["stop"].set()
    _login = None


def _needs_proxy_support():
    proxies = getproxies()
    proxy = proxies.get("wss") or proxies.get("https") or ""
    if not proxy.lower().startswith(("http://", "https://")) or proxy_bypass("venus.web.telegram.org:443"):
        return False
    try:
        return importlib.util.find_spec("websockets.proxy") is None
    except ModuleNotFoundError:
        return True


def _client(state, *, receive_updates=False, request_retries=1):
    try:
        from telethon import TelegramClient
        from telethon.sessions import StringSession
    except ImportError as error:
        raise RuntimeError("Сначала установите компонент «Личные сообщения Telegram».") from error
    options = {}
    try:
        from shelter_core.telegram_transport import TelegramConnection
    except ImportError:
        if _needs_proxy_support():
            raise RuntimeError("Обновите компонент «Личные сообщения Telegram» для подключения через системный прокси.")
    else:
        options["connection"] = TelegramConnection
    return TelegramClient(StringSession(state.get("session")), state["api_id"], state["api_hash"],
                          receive_updates=receive_updates, request_retries=request_retries, connection_retries=1,
                          timeout=8, flood_sleep_threshold=0, auto_reconnect=receive_updates,
                          raise_last_call_error=request_retries == 0, device_model="Shelter Desktop", **options)


async def _call(state, operation, *, request_retries=1):
    client = _client(state, request_retries=request_retries)
    try:
        async with asyncio.timeout(25):
            await client.connect()
            return await operation(client)
    except (OSError, TimeoutError) as error:
        raise RuntimeError("Telegram не ответил. Проверьте соединение.") from error
    finally:
        await client.disconnect()


def _credentials(data):
    api_id, api_hash = (str(data.get(key) or "").strip() for key in ("api_id", "api_hash"))
    if (not re.fullmatch(r"[1-9][0-9]{0,9}", api_id) or int(api_id) >= 2**31
            or not re.fullmatch(r"[a-fA-F0-9]{32}", api_hash)):
        raise ValueError("Укажите API ID и API Hash приложения Telegram.")
    return {"api_id": int(api_id), "api_hash": api_hash}


def _authorized(state, client, user):
    return {"api_id": state["api_id"], "api_hash": state["api_hash"],
            "session": client.session.save(), "id": user.id,
            "account": f"@{user.username}" if user.username else user.first_name or "Telegram"}


def start(data):
    global _login
    state = _credentials(data)
    phone = str(data.get("phone") or "").strip()
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", phone):
        raise ValueError("Укажите номер телефона в международном формате.")

    async def request(client):
        from telethon.errors import RPCError
        try:
            sent = await client.send_code_request(phone)
        except RPCError as error:
            raise RuntimeError("Telegram не выдал код. Проверьте номер и данные приложения.") from error
        return {**state, "session": client.session.save(), "phone": phone, "hash": sent.phone_code_hash,
                "phase": "code", "until": time.monotonic() + 300}

    with _lock:
        _clear_login()
        _login = asyncio.run(_call(state, request))
    return status()


def start_qr(data):
    global _login
    state = _credentials(data)
    if not telegram_qr.available():
        raise ValueError("Обновите компонент Telegram, чтобы войти по QR-коду.")
    with _lock:
        if _read():
            raise ValueError("Сначала отключите текущий аккаунт Telegram.")
        _clear_login()
        state.update(phase="qr", stop=threading.Event(), image="", expires=0, error="",
                     until=time.monotonic() + QR_TIMEOUT + 20)
        _login = state
        threading.Thread(target=_qr_worker, args=(state,), daemon=True, name="telegram-qr").start()
    return status()


def _qr_worker(state):
    def publish(image, expires):
        with _lock:
            if _login is state:
                state.update(image=image, expires=expires)

    def failed(message):
        with _lock:
            if _login is state:
                state.update(image="", expires=0, error=message, until=time.monotonic() + 300)

    async def run():
        from telethon.errors import SessionPasswordNeededError

        client = _client(state, receive_updates=True)
        approval = asyncio.create_task(telegram_qr.wait_for_approval(client, publish))
        cancel_wait = asyncio.create_task(telegram_qr.cancelled(state["stop"]))
        authorized = committed = False
        try:
            async with asyncio.timeout(QR_TIMEOUT):
                done, _ = await asyncio.wait((approval, cancel_wait), return_when=asyncio.FIRST_COMPLETED)
                if approval not in done:
                    return
                try:
                    user = approval.result()
                except SessionPasswordNeededError:
                    with _lock:
                        if _login is state:
                            state.update(phase="password", session=client.session.save(), image="",
                                         expires=0, until=time.monotonic() + 300)
                    return
                authorized = True
                with _lock:
                    if _login is state and not state["stop"].is_set():
                        _save(_authorized(state, client, user))
                        committed = True
                        _clear_login()
        finally:
            for task in (approval, cancel_wait):
                task.cancel()
            await asyncio.gather(approval, cancel_wait, return_exceptions=True)
            try:
                if authorized and not committed:
                    async with asyncio.timeout(5):
                        await client.log_out()
            finally:
                await client.disconnect()

    try:
        asyncio.run(run())
    except TimeoutError:
        failed("Время входа по QR-коду истекло. Начните вход заново.")
    except Exception:
        failed("Вход по QR-коду не завершился. Проверьте соединение и данные приложения Telegram.")


def verify(data):
    with _lock:
        state = _login
        if not state or state["until"] <= time.monotonic():
            _clear_login()
            raise ValueError("Код входа истёк. Запросите новый.")
        if state["phase"] not in ("code", "password"):
            raise ValueError("Подтвердите QR-код в приложении Telegram.")
        code, password = str(data.get("code") or "").strip(), str(data.get("password") or "")
        if state["phase"] == "code" and not re.fullmatch(r"[0-9]{4,10}", code):
            raise ValueError("Введите код входа из Telegram.")
        if state["phase"] == "password" and not 1 <= len(password) <= 1024:
            raise ValueError("Введите пароль двухэтапной аутентификации.")
        from telethon.errors import PhoneCodeExpiredError

        async def sign_in(client):
            from telethon.errors import RPCError, SessionPasswordNeededError
            try:
                if state["phase"] == "password":
                    user = await client.sign_in(password=password)
                else:
                    user = await client.sign_in(state["phone"], code=code, phone_code_hash=state["hash"])
            except SessionPasswordNeededError:
                state.update(phase="password", session=client.session.save())
                return None
            except PhoneCodeExpiredError:
                raise
            except RPCError as error:
                raise ValueError("Telegram отклонил код или пароль. Проверьте введённые данные.") from error
            return _authorized(state, client, user)

        try:
            saved = asyncio.run(_call(state, sign_in))
        except PhoneCodeExpiredError as error:
            _clear_login()
            raise ValueError("Код входа истёк. Запросите новый.") from error
        if saved:
            _save(saved)
            _clear_login()
    return status()


def cancel():
    with _lock:
        _clear_login()
    return status()


def disconnect():
    with _lock:
        state = _read()
        if state:
            async def logout(client):
                from telethon.errors import RPCError, UnauthorizedError
                from telethon.tl.functions.auth import LogOutRequest
                try:
                    await client(LogOutRequest())
                except UnauthorizedError:
                    # Telegram already revoked the key, so there is no remote
                    # session left to log out of.
                    pass
                except RPCError as error:
                    raise RuntimeError("Telegram не подтвердил завершение сеанса.") from error
            asyncio.run(_call(state, logout))
            SESSION.unlink(missing_ok=True)
        _clear_login()
    return status()


def reset_unreadable():
    with _lock:
        try:
            _read()
        except RuntimeError:
            SESSION.unlink(missing_ok=True)
            _clear_login()
        else:
            raise ValueError("Для отключения действующего аккаунта нажмите «Отключить аккаунт».")
    return status()


def _session_reference(state):
    return state["id"], hashlib.sha256(state["session"].encode()).digest()


def _use_session(state, operation, *, request_retries=1):
    try:
        from telethon.errors import UnauthorizedError
    except ImportError as error:
        raise RuntimeError("Сначала установите компонент «Личные сообщения Telegram».") from error

    try:
        return asyncio.run(_call(state, operation, request_retries=request_retries))
    except UnauthorizedError as error:
        SESSION.unlink(missing_ok=True)
        raise RuntimeError("Сеанс Telegram завершён. Войдите в аккаунт заново.") from error


def contacts():
    async def fetch(client):
        from telethon.errors import RPCError, UnauthorizedError
        from telethon.tl.functions.contacts import GetContactsRequest
        try:
            result = await client(GetContactsRequest(hash=0))
        except UnauthorizedError:
            raise
        except RPCError as error:
            raise RuntimeError("Telegram не открыл список контактов. Проверьте подключение аккаунта.") from error
        known = {entry.user_id for entry in result.contacts}
        return [{"id": str(user.id), "name": " ".join(filter(None, [user.first_name, user.last_name])),
                 "username": user.username or "", "access": user.access_hash,
                 "phone_tail": (user.phone or "")[-4:]}
                for user in result.users
                if user.id in known and not getattr(user, "bot", False) and not getattr(user, "deleted", False)
                and getattr(user, "access_hash", None) is not None]
    with _lock:
        state = _read()
        if not state:
            raise ValueError("Подключите личный аккаунт в «Подключения → Telegram».")
        return _session_reference(state), _use_session(state, fetch)


def send(account, recipient, message, nonce):
    async def transmit(client):
        from telethon.errors import RPCError, RandomIdDuplicateError, UnauthorizedError
        from telethon.tl.functions.messages import SendMessageRequest
        from telethon.tl.types import InputPeerUser, UpdateMessageID, UpdateShortSentMessage
        try:
            result = await client(SendMessageRequest(
                peer=InputPeerUser(int(recipient["id"]), recipient["access"]), message=message, random_id=nonce,
                no_webpage=True))
        except RandomIdDuplicateError:
            # This ID is generated and retained only for this exact message and recipient.
            return
        except UnauthorizedError:
            raise
        except RPCError as error:
            if error.code in (400, 403, 420):
                raise SendRejected("Telegram отклонил отправку. Проверьте доступ к чату с контактом.") from error
            raise RuntimeError("Telegram не подтвердил отправку. Проверьте чат перед повтором.") from error
        if not isinstance(result, UpdateShortSentMessage) and not any(
            isinstance(update, UpdateMessageID) and update.random_id == nonce for update in getattr(result, "updates", ())
        ):
            raise RuntimeError("Telegram не подтвердил отправку. Проверьте чат перед повтором.")

    with _lock:
        state = _read()
        if not state or _session_reference(state) != account:
            raise ValueError("Сеанс Telegram изменился. Создайте новый черновик.")
        # Each user-approved attempt issues one RPC. Retries belong to the draft,
        # which can distinguish a refused first attempt from an uncertain delivery.
        return _use_session(state, transmit, request_retries=0)
