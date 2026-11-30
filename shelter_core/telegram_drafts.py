"""Resolve a real Telegram contact, draft locally and send on explicit review."""
from dataclasses import dataclass
import re
import secrets
import threading
import time

from shelter_core import channel_conversation, telegram_account, tasks

_lock = threading.Lock()
_draft = None
_inflight = False
MAX_TEXT = 1600
TTL = 600
VOICE_TTL = 15
VOICE_PHRASE = "отправь черновик"
_platform = re.compile(r'[«][^»]*»|"[^"]*"|\b(?P<destination>(?:в|через)\s+(?:личку\s+(?:в\s+)?)?(?:телеграмм?е?|telegram))\b', re.I)
_action = re.compile(
    r"^(?:(?:пожалуйста|можешь)[, ]+)?"
    r"(напиши|отправь|пошли|передай|скажи|сообщи|поприветствуй|поздравь|попроси|пожелай|поблагодари)\s+", re.I)
_verbatim = re.compile(r"\bсообщение\s*:", re.I)
_guided = {
    "поприветствуй": "Поприветствуй собеседника",
    "поздравь": "Поздравь собеседника",
    "попроси": "Попроси собеседника",
    "пожелай": "Пожелай собеседнику",
    "поблагодари": "Поблагодари собеседника",
}


@dataclass(frozen=True, slots=True)
class Request:
    name: str
    instruction: str
    verbatim: bool = False
    guidance: str = ""
    split_tail: bool = False


def intent(question):
    """Return an explicit Telegram-only outbound intent before desktop dictation."""
    question = question.strip()
    action = _action.match(question)
    if not action:
        return None
    arguments = question[action.end():]
    literal = _verbatim.search(arguments)
    destination = next((match for match in _platform.finditer(arguments) if match["destination"]
                        and (not literal or match.start() < literal.start())), None)
    if destination is None:
        return None
    cleaned = (arguments[:destination.start()].rstrip() + " " + arguments[destination.end():].lstrip()).strip(" ,")
    verb = action[1].lower()
    rest = re.sub(r"^(?:(?:личное )?сообщение\s+)?(?:контакту\s+)?", "", cleaned, flags=re.I)
    name = ""
    explicit = False
    quoted = re.fullmatch(r'[«"]([^»"]+)[»"]\s*(.*)', rest, re.S)
    if quoted:
        name, rest = quoted.groups()
        explicit = bool(re.match(r"^(?:сообщение\s*)?:", rest, re.I))
    else:
        exact = re.fullmatch(r'([^,:]+?)(?:\s+|\s*:\s*)(«[^»]+»|"[^"]+")', rest, re.S)
        if exact and not _verbatim.search(cleaned):
            name = re.sub(r"\s+(?:сообщение|что)$", "", exact[1].strip(), flags=re.I)
            rest = exact[2]
        else:
            parts = re.split(r"\s+сообщение(?:[: ,]+|\s+)|\s*[:,]\s*|\s+что\s+", rest, maxsplit=1, flags=re.I)
            name, rest = parts[0], parts[1] if len(parts) > 1 else ""
            explicit = bool(_verbatim.search(cleaned))
    rest = re.sub(r"^(?:сообщение\s*)?[:, ]+|^что\s+", "", rest.strip(), flags=re.I)
    if len(rest) >= 2 and (rest[0], rest[-1]) in (("«", "»"), ('"', '"')):
        rest = rest[1:-1]
        explicit = True
    return Request(name.strip()[:160 if rest else MAX_TEXT + 160], rest[:MAX_TEXT], explicit,
                   _guided.get(verb, ""), not (rest or quoted or explicit))


def _normalized(value):
    return " ".join(value.strip(" @«»\".").casefold().replace("ё", "е").split())


def matching(query, contacts):
    if query.startswith("@"):
        return [c for c in contacts if c["username"] and _normalized(c["username"]) == _normalized(query)]
    from shelter_core import speech_text
    morph = speech_text.morph()

    def tokens(value):
        words = re.findall(r"[^\W_]+", _normalized(value))
        return [{word, *(p.normal_form for p in morph.parse(word)[:3])} if morph and re.search("[а-я]", word)
                else {word} for word in words]

    name = tokens(query)
    result = []
    for contact in contacts:
        words = tokens(contact["name"])
        if (contact["username"] and _normalized(contact["username"]) == _normalized(query)) or (
            name and any(all(part & candidate for part, candidate in zip(name, words[i:]))
                         for i in range(len(words) - len(name) + 1))
        ):
            result.append(contact)
    return result


def snapshot():
    with _lock:
        draft = _draft
        if not draft or draft["expires"] <= time.monotonic():
            return {"draft": None}
        review = _voice_review(draft)
        return {"draft": {"id": draft["id"], "text": draft["text"], "sending": _inflight,
                          "locked": draft["attempt"] is not None,
                          "selected": draft.get("selected", ""), "voiceArmed": review is not None,
                          "contacts": [{k: c.get(k, "") for k in ("id", "name", "username", "phone_tail")}
                                       for c in draft["contacts"]]}}


def _require_clear_review():
    if _inflight:
        raise ValueError("Дождитесь результата отправки открытого черновика.")
    if _draft and _draft["expires"] > time.monotonic():
        raise ValueError("Уже открыт черновик Telegram. Отправьте его или отмените, чтобы создать новый.")


def prepare(config, request):
    global _draft
    name, instruction = request.name, request.instruction
    hint = "Назовите контакт и сообщение. Например, «Напиши в Телеграме Саше, что буду через десять минут»."
    if not name or (not instruction and not request.guidance
                    and (not request.split_tail or len(name.split()) < 2)):
        raise ValueError(hint)
    with _lock:
        _require_clear_review()
    account, contacts = telegram_account.contacts()
    options = matching(name, contacts)
    if not options and request.split_tail:
        # Voice recognition often returns no punctuation or «что». Resolve the
        # longest prefix against contacts before treating the rest as the message.
        words = name.split()
        for end in range(min(8, len(words) - 1), 0, -1):
            options = matching(" ".join(words[:end]), contacts)
            if options:
                instruction = " ".join(words[end:])[:MAX_TEXT]
                break
    if not options:
        raise ValueError("Контакт не найден. Назовите имя из списка контактов Telegram или укажите его @имя.")
    if not instruction and request.guidance in (_guided["попроси"], _guided["пожелай"]):
        raise ValueError(hint)
    if not request.verbatim and request.guidance:
        instruction = f"{request.guidance} {instruction}".strip()
    if not instruction.strip():
        raise ValueError(hint)
    message = instruction.strip() if request.verbatim else channel_conversation.text(
        config, "Напиши одно короткое личное сообщение от лица пользователя. Верни только готовый текст. "
        "Сохрани смысл просьбы, язык и упомянутые факты. Не добавляй объяснений, кавычек или подписи от ИИ.",
        instruction, maximum=MAX_TEXT)
    tasks.check()
    with _lock:
        _require_clear_review()
        _draft = {"id": secrets.token_hex(16), "text": message, "account": account, "contacts": options,
                  "expires": time.monotonic() + TTL, "attempt": None}


def _voice_review(draft):
    review = draft.get("voice") if draft else None
    if review and time.monotonic() < min(review["until"], draft["expires"]):
        return review
    return None


def voice_ticket():
    with _lock:
        review = _voice_review(_draft)
        return review["ticket"] if review else None


def matches_voice(text, original=""):
    if re.search(r"\b(?:не|нет)\b", original.casefold()):
        return False
    return " ".join(text.casefold().strip(" .!?,").split()) == VOICE_PHRASE


def stop_voice_review(ticket=None):
    with _lock:
        review = _voice_review(_draft)
        if _draft and (ticket is None or (review and review["ticket"] == ticket)):
            _draft.pop("voice", None)


def _checked_draft(draft_id):
    if not _draft or _draft["id"] != draft_id or _draft["expires"] <= time.monotonic():
        raise ValueError("Этот черновик уже закрыт или истёк.")
    if _inflight:
        raise ValueError("Отправка уже идёт.")
    return _draft


def _selection(draft, data):
    contact = next((c for c in draft["contacts"] if c["id"] == data.get("recipient")), None)
    message = data.get("text")
    if not contact or not isinstance(message, str) or len(message) > MAX_TEXT or not message.strip():
        raise ValueError("Выберите получателя и проверьте текст сообщения.")
    return contact, message


def voice_review(data):
    with _lock:
        draft = _checked_draft(data.get("id"))
        if data.get("op") == "disarm-voice":
            draft.pop("voice", None)
        else:
            if draft["attempt"]:
                raise ValueError("Чтобы повторить отправку, нажмите «Отправить».")
            contact, message = _selection(draft, data)
            draft.update(text=message, selected=contact["id"],
                         voice={"ticket": secrets.token_hex(16), "until": time.monotonic() + VOICE_TTL})
    return snapshot()


def confirm(data, *, ticket=None):
    global _draft, _inflight
    with _lock:
        if ticket is not None:
            review = _voice_review(_draft)
            if not review or review["ticket"] != ticket:
                raise ValueError("Время голосового подтверждения истекло. Проверьте черновик в Shelter.")
            data = {"op": "send", "id": _draft["id"], "recipient": _draft["selected"], "text": _draft["text"]}
        draft = _checked_draft(data.get("id"))
        if data.get("op") == "discard":
            _draft = None
            return {"ok": True}
        contact, message = _selection(draft, data)
        retrying = draft["attempt"] is not None
        if retrying and draft["attempt"][:2] != (contact["id"], message):
            raise ValueError("Для изменения сообщения после попытки отправки создайте новый черновик.")
        if not retrying:
            draft.update(text=message, selected=contact["id"], attempt=(contact["id"], message, secrets.randbits(63)))
        draft.pop("voice", None)
        _inflight = True
    try:
        telegram_account.send(draft["account"], contact, message, draft["attempt"][2])
        with _lock:
            _draft = None
        return {"ok": True}
    except telegram_account.SendRejected:
        if not retrying:
            with _lock:
                draft["attempt"] = None
        raise
    finally:
        with _lock:
            _inflight = False


def api(data):
    op = data.get("op")
    if op == "draft":
        return snapshot()
    if op in ("send", "discard"):
        return confirm(data)
    if op == "start":
        return telegram_account.start(data)
    if op == "start-qr":
        return telegram_account.start_qr(data)
    if op == "verify":
        return telegram_account.verify(data)
    if op == "cancel-login":
        return telegram_account.cancel()
    if op == "disconnect":
        return telegram_account.disconnect()
    if op == "reset-unreadable":
        return telegram_account.reset_unreadable()
    if op == "status":
        return telegram_account.status()
    raise ValueError("Неизвестная операция Telegram.")
