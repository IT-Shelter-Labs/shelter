"""Bounded suggestions based on local context; inferred intent never mutates state."""
import re
from dataclasses import dataclass

from shelter_core import policy

# Give the least costly adequate tool first. Wooden, stone and gold cannot mine diamond ore.
PICKAXES = ("iron_pickaxe", "diamond_pickaxe", "netherite_pickaxe")
NAMES = dict(zip(PICKAXES, ("железная", "алмазная", "незеритовая")))
ANIME = re.compile(r"(?:(?:мне )?хочется|(?:я )?хочу|(?:я )?хотел[а]? бы) (?:посмотреть|глянуть|включить) (?:какое-нибудь )?аниме")
DIAMONDS = re.compile(r"(?:мне нечем (?:добыть|добывать|копать|накопать) алмазы|(?:у меня )?нет кирки (?:для алмазов|чтобы (?:добыть|добывать) алмазы))")


@dataclass(frozen=True)
class Suggestion:
    reply: str
    action: dict | None = None
    game: bool = False


def suggest(text, config, *, game_session=None):
    text = re.sub(r"\s+", " ", text.casefold().replace("ё", "е")).strip(" .!?")
    if ANIME.fullmatch(text) and policy.allowed(config, "app"):
        return Suggestion("Открыть Кинопоиск? Там можно поискать аниме.",
                          {"type": "tool", "name": "app", "arg": "кинопоиск"})
    if not DIAMONDS.fullmatch(text) or not policy.allowed(config, "minecraft_pickaxe_offer"):
        return None
    if not game_session:
        return Suggestion("Для алмазной руды нужна железная кирка или лучше. Чтобы я помог с киркой, подключи напарника в Minecraft.")
    state = config.get("_minecraft_state") or {}
    items = state.get("items")
    if not isinstance(items, list):
        return Suggestion("Для алмазов нужна железная кирка или лучше. Пока не удалось проверить мой инвентарь.", game=True)
    stock = {row[0] for row in items if isinstance(row, (list, tuple)) and len(row) == 2
             and isinstance(row[0], str) and isinstance(row[1], int) and row[1] > 0}
    item = next((name for name in PICKAXES if name in stock), None)
    if item:
        reply = f"У меня есть {NAMES[item]} кирка. Передать тебе?"
        operation = "give_stock"
    else:
        reply = "Подходящей кирки у меня нет. Попробовать добыть материалы, сделать железную кирку и принести тебе?"
        operation, item = "give", "iron_pickaxe"
    action = {"type": "tool", "name": "minecraft_pickaxe_offer",
              "arg": f"{game_session[1]}:{operation}:{item}", "confirmed": True}
    return Suggestion(reply, action, game=True)


def accept_pickaxe(companion, arg, confirmed):
    """Recheck the exact game session; give_stock will recheck inventory on the bridge."""
    match = re.fullmatch(r"(\d{1,15}):(give_stock|give):([a-z_]+)", arg) if isinstance(arg, str) else None
    if not confirmed or not match:
        return "fail", "Сначала подтвердите предложение о кирке."
    epoch, operation, item = match.groups()
    if item not in PICKAXES or (operation == "give" and item != "iron_pickaxe"):
        return "fail", "Неподдерживаемый вариант передачи кирки."
    session = companion.reply_session()
    if session is None or session[1] != int(epoch):
        return "fail", "Сессия Minecraft изменилась. Попросите ещё раз."
    try:
        reply = companion.execute({"op": operation, "item": item, "count": 1}, session[0], epoch=session[1])
    except RuntimeError as error:
        return "fail", str(error)
    return "say", reply
