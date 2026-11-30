"""Discord bot REST calls for an explicitly configured guild, user and channel."""
import json
import os
import re
import time
import urllib.error
import urllib.request

from app_version import VERSION


SNOWFLAKE = re.compile(r"[0-9]{16,22}")
BASE = "https://discord.com/api/v10"


def _id(cfg, key):
    value = str(cfg.get(key) or "").strip()
    if not SNOWFLAKE.fullmatch(value):
        raise ValueError({"guild_id": "Укажите ID сервера Discord.", "user_id": "Укажите свой ID пользователя Discord.",
                          "channel_id": "Укажите ID канала для сообщений Discord."}[key])
    return value


def bot_token(cfg):
    token = str(cfg.get("bot_token") or os.environ.get("SHELTER_DISCORD_BOT_TOKEN") or "").strip()
    if not token:
        raise ValueError("Укажите токен бота Discord.")
    if len(token) > 300 or not token.isascii() or any(not 33 <= ord(char) <= 126 for char in token):
        raise ValueError("Вставьте токен бота Discord без пробелов и приставок.")
    return token


class DiscordResponseError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _request(cfg, route, payload=None, *, timeout=5):
    token = bot_token(cfg)
    headers = {"Authorization": "Bot " + token, "User-Agent": f"DiscordBot (https://github.com/IT-Shelter-Labs/shelter, {VERSION})",
               "Content-Type": "application/json"}
    request = urllib.request.Request(BASE + route, headers=headers,
                                     data=json.dumps(payload).encode() if payload is not None else None)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read(256_000))
            if not isinstance(result, dict):
                raise ValueError("Discord вернул неожиданный ответ.")
            return result
    except urllib.error.HTTPError as error:
        if error.code == 404:
            try:
                body = json.loads(error.read(4096))
            except ValueError:
                body = {}
            if isinstance(body, dict) and body.get("code") == 10065:  # Unknown Voice State.
                return None
        message = {401: "Discord отклонил токен бота.", 403: "Discord не разрешил боту доступ к каналу.",
                   404: "Discord не нашёл указанный сервер, канал или пользователя.",
                   429: "Discord ограничил частоту запросов. Повторите позже."}
        raise DiscordResponseError(error.code, message.get(error.code, f"Discord вернул ошибку {error.code}.")) from None
    except (UnicodeError, json.JSONDecodeError):
        raise ValueError("Discord вернул неожиданный ответ.") from None
    except OSError:
        raise ValueError("Не удалось связаться с Discord.") from None


def voice_state(cfg):
    guild, user = _id(cfg, "guild_id"), _id(cfg, "user_id")
    result = _request(cfg, f"/guilds/{guild}/voice-states/{user}")
    if not result or not result.get("channel_id"):
        return None
    if any(type(result.get(key)) is not bool for key in ("self_mute", "self_deaf", "mute", "deaf")):
        raise ValueError("Discord не вернул полное состояние звука.")
    return {key: result[key] for key in ("self_mute", "self_deaf", "mute", "deaf")}


def voice_status(cfg):
    state = voice_state(cfg)
    if state is None:
        return "Вы сейчас вне голосового канала Discord."
    return _audio_summary(state)


def _audio_summary(state):
    mic = "выключен сервером" if state["mute"] else "выключен" if state["self_mute"] else "включён"
    sound = "выключен сервером" if state["deaf"] else "выключен" if state["self_deaf"] else "включён"
    return f"Discord подтвердил: микрофон {mic}, звук {sound}."


def check_connection(cfg):
    guild, user = _id(cfg, "guild_id"), _id(cfg, "user_id")
    deadline = time.monotonic() + 7

    def get(route, forbidden=None, missing=None):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError("Discord не ответил вовремя. Повторите проверку.")
        try:
            return _request(cfg, route, timeout=min(remaining, 4))
        except DiscordResponseError as error:
            reason = {403: forbidden, 404: missing}.get(error.status)
            if reason:
                raise ValueError(reason) from None
            raise

    bot = get("/users/@me")
    if not bot or not bot.get("bot") or not bot.get("id"):
        raise ValueError("Discord не подтвердил, что токен принадлежит боту.")
    if bot["id"] == user:
        raise ValueError("В поле «Ваш ID пользователя» укажите ID своего аккаунта, отличный от ID бота.")
    guild_error = "Бот не видит сервер. Проверьте ID сервера и добавьте на него бота."
    server = get(f"/guilds/{guild}", guild_error, guild_error)
    if not server or server.get("id") != guild:
        raise ValueError(guild_error)
    result = {"ok": True, "bot": str(bot.get("username") or bot["id"])[:100], "guild": str(server.get("name") or guild)[:100]}
    voice_error = "Бот видит сервер, но Discord запретил доступ к голосовому каналу. Проверьте права просмотра и входа."
    state = get(f"/guilds/{guild}/voice-states/{user}", voice_error)
    if not state or not state.get("channel_id"):
        get(f"/guilds/{guild}/members/{user}", missing="Пользователь с таким ID не найден на этом сервере Discord.")
        return {**result, "text": "Токен и сервер в порядке. Войдите в голосовой канал Discord и подключите бота."}
    channel_id = _id({"channel_id": state["channel_id"]}, "channel_id")
    channel = get(f"/channels/{channel_id}", voice_error, voice_error)
    if not channel or channel.get("guild_id") != guild or channel.get("type") != 2:
        raise ValueError("Для разговора с ботом войдите в обычный голосовой канал Discord.")
    return {**result, "channel": str(channel.get("name") or channel_id)[:100],
            "text": "Голосовой канал найден. Нажмите «Подключить к моему каналу».",
            **({"audio": _audio_summary(state)} if all(type(state.get(key)) is bool for key in ("self_mute", "self_deaf", "mute", "deaf")) else {})}


def notify(cfg, text):
    channel, guild = _id(cfg, "channel_id"), _id(cfg, "guild_id")
    text = text.strip()
    if not 1 <= len(text) <= 1800:
        raise ValueError("Укажите текст сообщения Discord длиной до 1800 знаков.")
    result = _request(cfg, f"/channels/{channel}")
    if not result or result.get("guild_id") != guild:
        raise ValueError("Канал уведомлений не относится к настроенному серверу Discord.")
    result = _request(cfg, f"/channels/{channel}/messages", {"content": text, "allowed_mentions": {"parse": []}})
    if not result or result.get("channel_id") != channel or not result.get("id"):
        raise ValueError("Discord не подтвердил отправку сообщения.")
    return "Сообщение отправлено в настроенный канал Discord."


def voice_action(question):
    text = question.strip(" .!?")
    if re.fullmatch(r"(?:статус|состояние)(?: микрофона| звука)? в (?:discord|дискорде)", text, re.I):
        return "status", ""
    command = re.fullmatch(r"(выключи|включи|отключи|заглуши) (микрофон|звук) в (?:discord|дискорде)", text, re.I)
    if command:
        field = "mute" if command[2].lower() == "микрофон" else "deafen"
        return field, command[1].lower() != "включи"
    message = re.fullmatch(r"(?:отправь|напиши) в (?:discord|дискорд)(?:е)?[: ]+(.+)", text, re.I | re.S)
    return ("notify", message[1]) if message else None


def set_audio(config, action, desired):
    from shelter_core import pc
    cfg = config.get("discord") or {}
    if not cfg.get("guild_id") or not cfg.get("user_id"):
        pc.discord(action, config)
        return "Отправил горячую клавишу Discord. Текущее состояние неизвестно."
    state = voice_state(cfg)
    if state is None:
        return "Вы сейчас вне голосового канала Discord."
    key = "self_mute" if action == "mute" else "self_deaf"
    enforced = "mute" if action == "mute" else "deaf"
    if state[enforced]:
        return "Звук выключен сервером Discord."
    if state[key] != desired:
        pc.discord(action, config)
        from shelter_core import tasks
        import time
        for _ in range(3):
            tasks.check()
            time.sleep(.25)
            state = voice_state(cfg)
            if state is None or state[key] == desired:
                break
    if state is None or state[key] != desired:
        return "Отправил горячую клавишу, но Discord не подтвердил изменение."
    name = "Микрофон" if action == "mute" else "Звук"
    return f"{name} в Discord {'выключен' if desired else 'включён'}."
