"""Как Джарвис показывается на экране — меняется голосом.

«Работай без окна», «режим кругляша», «большое окно», «автоматический режим»
и «перейди на второй монитор» / «встань в левый угол» для обычного Джарвиса
(персонаж с 3D-моделью ходит сам — avatar_motion). Выбор сохраняется в
data/settings.json, а приложение получает событие и показывает его в настройках.
"""

from shelter_core.paths import ROOT_DIR

import json
import math
import os
import re
import tempfile

ROOT = ROOT_DIR
SETTINGS = os.path.join(ROOT, "data", "settings.json")

# (шаблон фразы, режим, что сказать)
MODES = [
    (r"(?:работай|будь|режим|включи режим|переключись в режим)\s*(?:без окна|в фоне|фонов\w*|сверну\w*|скрыт\w*|невидим\w*)"
     r"|(?:не показывай|скрой|убери) (?:окно|интерфейс|себя)(?: совсем| насовсем| навсегда)?"
     r"|(?:сверни|скрой|убери) (?:джарвиса|персонажа|помощника|реактор)"
     r"|сверни (?:интерфейс|себя)(?: совсем| насовсем| навсегда)?",      # «сверни окно» — про текущее окно
     "hidden", "Хорошо, сэр, буду работать без окна. Скажите «покажи окно», чтобы вернуть."),
    (r"(?:режим|включи режим|переключись (?:в|на) режим|сделай)\s*(?:кругляш\w*|компактн\w*|маленьк\w*)(?: окно| режим)?"
     r"|(?:включи|сделай) компактн\w* режим|показывайся в углу",
     "orb", "Перехожу в компактный режим, сэр."),
    (r"(?:режим|включи режим|переключись (?:в|на) режим|покажи|сделай)\s*(?:больш\w* окн\w*|полн\w* интерфейс\w*)",
     "full", "Буду показываться большим окном, сэр."),
    (r"(?:режим|включи режим|переключись (?:в|на) режим)\s*(?:автоматическ\w*|авто|как обычно)"
     r"|(?:покажи|верни|показывай) (?:окно|интерфейс)|автоматическ\w* режим",
     "auto", "Вернул обычный режим, сэр: большое окно, а в игре — компактно."),
]


PRESENCE = [
    (r"(?:исчезни|пропади|сгинь|скройся|спрячься|уйди|испарись|убирайся|свали|кыш)(?: с экрана| отсюда| пожалуйста)?"
     r"|(?:убери|скрой) себя с экрана|уйди с экрана", "dismiss", "Исчезаю, сэр."),
    (r"(?:появись|покажись|вернись на экран|выйди на экран|покажи себя)(?: пожалуйста)?", "appear", "Я здесь, сэр."),
]


def presence_command(text):
    """«Исчезни» / «появись» -> (действие, ответ) или None."""
    q = text.lower().replace("ё", "е").strip(" .!?,")
    for pattern, action, reply in PRESENCE:
        if re.fullmatch(pattern, q):
            return action, reply
    return None


def mode_command(text):
    """Фраза о режиме окна -> (режим, ответ) или None."""
    q = text.lower().replace("ё", "е").strip(" .!?,")
    for pattern, mode, reply in MODES:
        if re.fullmatch(pattern, q):
            return mode, reply
    return None


def remember(config, **ui):
    """Применить сразу и сохранить в настройках приложения (раздел ui)."""
    config.setdefault("ui", {}).update(ui)
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    section = data.setdefault("ui", {})
    if isinstance(section, dict):
        section.update(ui)
    os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=os.path.dirname(SETTINGS), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(temporary, SETTINGS)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    from shelter_core import bus
    bus.publish("settings", ui=ui)          # приложение обновит переключатели без перезапуска


def set_mode(config, mode):
    from shelter_core import actions
    from shelter_core.audio import LISTENING
    from shelter_core import tasks

    remember(config, layout=mode)
    # Размер окна у большого и компактного режима разный — окно открывается заново.
    actions.close_hud()
    actions.AVATAR.refresh_options(config)
    if mode == "hidden":
        actions.AVATAR.dismiss()
    if LISTENING.is_set():
        actions.run_action({"type": "overlay", "seconds": 0, "text": "AWAITING ORDERS"})
    tasks.continue_dialogue()


def move(config, monitor=0, position="center"):
    """Переставить окно Джарвиса на монитор/в угол; живое окно переезжает сразу."""
    from shelter_core import actions
    remember(config, monitor=int(monitor), position=position)
    actions.place_hud(int(monitor), position)
    where = {1: "основной монитор", 2: "второй монитор", 3: "третий монитор"}.get(int(monitor), "")
    return f"Перехожу на {where}, сэр." if where else "Перехожу, сэр."


def resize(config, size):
    """Scale the reactor without changing the selected window layout."""
    from shelter_core import actions, tasks
    from shelter_core.audio import LISTENING

    ui = config.get("ui") or {}
    if not os.path.isfile(actions.HUD_EXE) or ui.get("hud", "rust") == "python":
        raise ValueError("Масштаб реактора доступен с нативным окном. Можно изменить размер 3D-персонажа.")
    if (not isinstance(size, dict) or len(size) != 1 or set(size) - {"delta", "factor", "scale"}
            or any(type(value) not in (int, float) or not math.isfinite(value) for value in size.values())):
        raise ValueError("Укажите размер в процентах или число раз.")
    old = ui.get("hud_scale", 1)
    if type(old) not in (int, float) or not math.isfinite(old):
        old = 1
    requested = size.get("scale", old * size.get("factor", 1) + size.get("delta", 0))
    if "delta" not in size and not 0.25 <= requested <= 2:
        raise ValueError("Масштаб реактора — от 25 до 200 процентов.")
    value = round(max(0.25, min(2, requested)), 3)
    remember(config, hud_scale=value)
    actions.close_hud()
    if LISTENING.is_set():
        actions.run_action({"type": "overlay", "seconds": 0, "text": "AWAITING ORDERS"})
    tasks.continue_dialogue()
    return f"Масштаб реактора — {value * 100:g} процентов."
