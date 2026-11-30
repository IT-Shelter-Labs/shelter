"""Text-only model calls for integrations, with context owned by the channel."""
from collections import deque
import ipaddress
from urllib.parse import urlsplit


def destination(config):
    """Report where the conversation text goes without returning credentials or URLs."""
    from shelter_core import llm_connections

    settings = config.get("llm") or {}
    if not settings.get("enabled"):
        return "disabled"
    try:
        resolved = llm_connections.resolve(settings, "conversation")
        host = urlsplit(llm_connections.endpoint(resolved)).hostname
    except (TypeError, ValueError):
        return "unavailable"
    if host == "localhost":
        return "local"
    try:
        if ipaddress.ip_address(host).is_loopback:
            return "local"
    except ValueError:
        pass
    return "network"


def _pieces(config, system, question, history, maximum):
    from shelter_core import llm, llm_connections, tasks

    settings = config.get("llm") or {}
    if not settings.get("enabled"):
        raise ValueError("Выберите модель для разговора в настройках Shelter.")
    cfg = llm_connections.resolve(settings, "conversation")
    messages = [{"role": "system", "content": system}, *history,
                {"role": "user", "content": question}]
    try:
        tasks.check()
        pieces = llm._provider(cfg)(messages, cfg, min(45, float(cfg.get("timeout", 30))))
        remaining = maximum
        has_text = False
        try:
            for piece in pieces:
                tasks.check()
                part = piece[:remaining]
                remaining -= len(part)
                has_text = has_text or bool(part.strip())
                if part:
                    yield part
                if not remaining:
                    break
        finally:
            pieces.close()
    except tasks.Cancelled:
        raise
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        raise RuntimeError("Модель разговора не ответила. Проверьте подключение в Shelter.") from error
    if not has_text:
        raise RuntimeError("Модель вернула пустой ответ.")


def text(config, system, question, history=(), maximum=1600):
    return "".join(_pieces(config, system, question, history, maximum)).strip()


class Conversation:
    """One bounded dialogue per live connection. Never includes desktop history."""
    def __init__(self):
        self.history = deque(maxlen=12)
        self.profile = None

    def reply(self, config, question):
        from shelter_core import llm, llm_connections

        persona = config.get("persona") or {}
        model = llm_connections.resolve(config.get("llm") or {}, "conversation")
        profile = (persona.get("id"), model.get("connection_id"), llm_connections.endpoint(model), model.get("model"))
        history = list(self.history) if self.profile == profile else []
        system = ("Отвечай естественно и кратко, как в голосовом разговоре, на языке пользователя. "
                  "Ты разговариваешь в Discord. У тебя нет доступа к рабочему столу пользователя, "
                  "его сообщениям или действиям в Discord. Не заявляй, что выполнил внешнее действие. "
                  f"Твой персонаж — {persona.get('name') or 'Джарвис'}. {persona.get('system') or ''}")
        sentences = llm._split(_pieces(config, system, question, history, 650))
        return profile, sentences

    def remember(self, profile, question, reply):
        if self.profile != profile:
            self.history.clear()
            self.profile = profile
        self.history.extend(({"role": "user", "content": question},
                             {"role": "assistant", "content": reply}))
