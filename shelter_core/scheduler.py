"""Таймеры и напоминания, которые переживают перезапуск.

«Таймер на 10 минут», «напомни через час позвонить маме», «напомни завтра в
9 про встречу», «каждый будний день в 8:30 напоминай выпить таблетку».
Всё лежит в data/schedule.json. Если Джарвис был выключен, когда что-то
должно было сработать, он скажет об этом при следующем запуске (если прошло
не больше 12 часов).
"""

from shelter_core.paths import ROOT_DIR

import json
import math
import os
import re
import shutil
import threading
import time
import uuid
from datetime import datetime, timedelta

ROOT = ROOT_DIR
PATH = os.path.join(ROOT, "data", "schedule.json")
STALE = 12 * 3600          # пропущенное дольше — уже неактуально
MAX_DUE = 253402214400  # Leave a day for local timezone conversion before year 10000.

_lock = threading.Lock()
_items = None
_fire = None
_unsaved = False

DAY_WORDS = {
    "пн": 0, "понедельник": 0, "вт": 1, "вторник": 1, "ср": 2, "среда": 2, "среду": 2,
    "чт": 3, "четверг": 3, "пт": 4, "пятница": 4, "пятницу": 4, "сб": 5, "суббота": 5,
    "субботу": 5, "вс": 6, "воскресенье": 6,
    "понедельникам": 0, "вторникам": 1, "средам": 2, "четвергам": 3,
    "пятницам": 4, "субботам": 5, "воскресеньям": 6,
}


def _valid_item(item):
    if (not isinstance(item, dict) or item.get("kind") not in ("timer", "reminder")
            or not isinstance(item.get("label"), str) or not isinstance(item.get("id"), str)
            or type(item.get("due")) not in (int, float) or not 0 <= item["due"] < MAX_DUE):
        return False
    repeat = item.get("repeat")
    if repeat is None:
        return True
    if not isinstance(repeat, dict) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", str(repeat.get("time"))):
        return False
    days = repeat.get("days")
    return isinstance(days, list) and bool(days) and all(type(day) is int and 0 <= day <= 6 for day in days)


def _load():
    global _items
    if _items is None:
        try:
            with open(PATH, encoding="utf-8") as file:
                data = json.load(file)
            if not isinstance(data, dict) or not isinstance(data.get("items"), list):
                raise ValueError("invalid schedule")
            valid = [item for item in data["items"] if _valid_item(item)]
            if len(valid) != len(data["items"]):
                shutil.copyfile(PATH, PATH + ".invalid-" + uuid.uuid4().hex[:8])
                print("[schedule] Пропущены повреждённые записи расписания")
            _items = valid
        except FileNotFoundError:
            _items = []
        except ValueError:
            # Keep a copy before any later change replaces an unreadable schedule.
            shutil.copyfile(PATH, PATH + ".invalid-" + uuid.uuid4().hex[:8])
            _items = []
    return _items


def _save():
    global _unsaved
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    temporary = PATH + ".tmp"
    with open(temporary, "w", encoding="utf-8") as file:
        json.dump({"items": _items}, file, ensure_ascii=False, indent=1)
    os.replace(temporary, PATH)
    _unsaved = False
    from shelter_core import bus
    bus.publish("timers", items=[dict(i) for i in _items if i.get("kind") == "timer"])


def _replace(items):
    """User edits are only effective after a successful save. Caller holds _lock."""
    global _items
    previous, _items = _items, items
    try:
        _save()
    except OSError:
        _items = previous
        raise


def parse_days(text):
    """«будни», «каждый день», «пн, ср», «завтра», «сегодня» -> (дни недели | None, сдвиг в днях)."""
    text = (text or "").strip().lower()
    if not text or text in ("сегодня", "once", "однажды", "один раз"):
        return None, 0
    if "послезавтра" in text:
        return None, 2
    if "завтра" in text:
        return None, 1
    if any(w in text for w in ("каждый день", "ежедневно", "daily", "всегда", "каждое утро", "каждый вечер")):
        return list(range(7)), 0
    if "будн" in text or "weekday" in text:
        return [0, 1, 2, 3, 4], 0
    if "выходн" in text or "weekend" in text:
        return [5, 6], 0
    days = sorted({DAY_WORDS[w] for w in re.findall(r"[а-яё]+", text) if w in DAY_WORDS})
    if days:
        # «в пятницу» — один раз, «каждую пятницу», «по пятницам» — повтор.
        repeat = len(days) > 1 or "кажд" in text or bool(re.search(r"\bпо\s|(?:ам|ям)\b", text))
        if repeat:
            return days, 0
        today = datetime.now().weekday()
        return None, (days[0] - today) % 7
    return None, 0


def parse_clock(text):
    """«9», «9:30», «21.15», «в 8 утра» -> (часы, минуты) или None."""
    match = re.fullmatch(r"\s*(?:в\s+)?(\d{1,2})(?:[:.](\d{2}))?(?:\s+(утра|дня|вечера|ночи))?\s*", str(text).lower())
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2) or 0)
    if match[3] in ("дня", "вечера") and 0 < hour < 12:
        hour += 12
    elif match[3] == "ночи" and hour == 12:
        hour = 0
    return (hour, minute) if 0 <= hour < 24 and 0 <= minute < 60 else None


def _next_due(hour, minute, days, shift=0, after=None):
    now = after or datetime.now()
    base = (now + timedelta(days=shift)).replace(hour=hour, minute=minute, second=0, microsecond=0)
    if days is None:
        if base <= now:
            base += timedelta(days=1)
        return base.timestamp()
    for add in range(8):
        candidate = base + timedelta(days=add)
        if candidate.weekday() in days and candidate > now:
            return candidate.timestamp()
    return (base + timedelta(days=1)).timestamp()


def timers():
    with _lock:
        return [dict(i) for i in _load() if i.get("kind") == "timer"]


def all_items():
    """Таймеры и повторяющиеся напоминания — для карточки на главной."""
    with _lock:
        return [dict(i) for i in _load()]


def add_timer(seconds, label=""):
    """Таймер: через seconds секунд."""
    seconds = float(seconds)
    now = time.time()
    if not math.isfinite(seconds) or seconds <= 0 or now + seconds >= MAX_DUE:
        raise ValueError("Укажите положительную длительность таймера")
    item = {"id": uuid.uuid4().hex[:8], "due": now + max(1, seconds),
            "label": label.strip(), "kind": "timer"}
    with _lock:
        _replace([*_load(), item])
    return item


def add_reminder(clock, days_text, label):
    """Напоминание на время: разово или по дням недели. None — время не понял."""
    parsed = parse_clock(clock)
    if parsed is None:
        return None
    days, shift = parse_days(days_text)
    now = datetime.now()
    # A single weekday named today means next week if its time has passed.
    if days is None and shift == 0 and any(w in DAY_WORDS for w in re.findall(r"[а-яё]+", (days_text or "").lower())):
        if parsed <= (now.hour, now.minute):
            shift = 7
    item = {"id": uuid.uuid4().hex[:8], "due": _next_due(*parsed, days, shift, after=now),
            "label": label.strip(), "kind": "reminder",
            "repeat": {"time": f"{parsed[0]:02d}:{parsed[1]:02d}", "days": days} if days else None}
    with _lock:
        _replace([*_load(), item])
    return item


def cancel_id(item_id):
    """Отменить одно напоминание кнопкой в окне. -> True, если было."""
    with _lock:
        items = _load()
        keep = [i for i in items if i.get("id") != item_id]
        if len(keep) == len(items):
            return False
        _replace(keep)
    return True


def cancel(query=""):
    """Отменить подходящие по словам (или все, если запрос пустой/«все»). Вернуть число."""
    words = set(re.findall(r"[а-яёa-z0-9]{3,}", (query or "").lower()))
    if not words and (query or "").strip():
        return 0
    timers = {w for w in words if w.startswith("таймер")}
    reminders = {w for w in words if w.startswith(("напомин", "будильн"))}
    topic = words - timers - reminders - {"все", "всё", "всех", "all", "про", "для", "отмени", "удали"}
    if words and not topic and not timers and not reminders and not words.intersection({"все", "всё", "всех", "all"}):
        return 0
    with _lock:
        items = _load()
        if topic:                                     # «отмени напоминание про маму»
            target = "timer" if timers and not reminders else "reminder" if reminders and not timers else None
            keep = [i for i in items if (target and i["kind"] != target)
                    or not topic.issubset(set(re.findall(r"[а-яёa-z0-9]{3,}", i["label"].lower())))]
        elif timers and not reminders:                # «отмени таймер»
            keep = [i for i in items if i["kind"] != "timer"]
        elif reminders and not timers:                # «отмени напоминания»
            keep = [i for i in items if i["kind"] != "reminder"]
        else:                                         # «отмени всё»
            keep = []
        removed = len(items) - len(keep)
        if removed:
            _replace(keep)
    return removed


def _spoken_time(timestamp):
    moment = datetime.fromtimestamp(timestamp)
    today = datetime.now().date()
    day = "сегодня" if moment.date() == today else (
        "завтра" if moment.date() == today + timedelta(days=1) else moment.strftime("%d.%m"))
    return f"{day} в {moment:%H:%M}"


def describe():
    """Список для ответа «какие у меня таймеры / напоминания»."""
    with _lock:
        items = sorted(_load(), key=lambda i: i["due"])
    if not items:
        return "Таймеров и напоминаний нет, сэр."
    parts = []
    for item in items[:6]:
        left = item["due"] - time.time()
        if item["kind"] == "timer":
            remaining = f"{max(1, round(left))} с" if left < 60 else f"{round(left / 60)} мин"
            what = f"таймер{(' «' + item['label'] + '»') if item['label'] else ''}: осталось {remaining}"
        else:
            what = f"«{item['label']}» {_spoken_time(item['due'])}"
            if item.get("repeat"):
                what += " (повторяется)"
        parts.append(what)
    return "У вас " + "; ".join(parts) + "."


def today():
    """Напоминания на сегодня — для утренней сводки."""
    end = datetime.now().replace(hour=23, minute=59, second=59).timestamp()
    with _lock:
        return [i for i in sorted(_load(), key=lambda i: i["due"]) if i["due"] <= end and i["kind"] == "reminder"]


def _tick():
    global _unsaved
    now = time.time()
    fired = []
    with _lock:
        items = _load()
        keep = []
        changed = False
        for item in items:
            if item["due"] > now:
                keep.append(item)
                continue
            changed = True
            missed = now - item["due"] > 60
            if now - item["due"] <= STALE:
                fired.append((dict(item), missed))
            repeat = item.get("repeat")
            if repeat:
                hour, minute = map(int, repeat["time"].split(":"))
                item["due"] = _next_due(hour, minute, repeat["days"])
                keep.append(item)
        if changed or _unsaved:
            items[:] = keep
            try:
                _save()
            except OSError:
                if not _unsaved:
                    print("[schedule] Не удалось сохранить расписание, повторю запись")
                _unsaved = True
    for item, missed in fired:
        try:
            _fire(item, missed)
        except Exception as error:
            print(f"[schedule] {error}")


def start(on_fire):
    """on_fire(item, missed) — сработало; missed — пока ассистент был выключен."""
    global _fire
    _fire = on_fire

    def loop():
        time.sleep(4.0)          # дать ассистенту подняться: пропущенное не должно потеряться
        while True:
            try:
                _tick()
            except OSError as error:
                print(f"[schedule] {error}")
                time.sleep(4.0)
            time.sleep(1.0)
    threading.Thread(target=loop, name="schedule", daemon=True).start()
