"""Campaign operations against the explicitly configured HOI4 Live Tools server."""
import json
import math

from shelter_core import integrations, policy


SERVER = "hoi4-live"
TOOLS = ("hoi4_status", "hoi4_briefing", "hoi4_clock", "hoi4_advance", "hoi4_research", "hoi4_production", "hoi4_focus")


def _reply(result):
    if isinstance(result, str):
        raw, data = result, None
    else:
        raw, data = result["text"], result.get("data")
    # Older MCP servers send the JSON after a short summary instead.
    title, sep, body = raw.partition("\n{")
    if not isinstance(data, dict):
        try:
            candidate = json.loads("{" + body if sep else raw)
        except (ValueError, TypeError):
            candidate = None
        data = candidate if isinstance(candidate, dict) else {}
    return raw, title if sep else raw, data


class AdapterError(ValueError):
    def __init__(self, message, code=""):
        super().__init__(message)
        self.code = code


def _call(config, name, arguments, *, confirmed=False):
    policy.require(config, "mcp")
    request = json.dumps({"server": SERVER, "tool": name, "arguments": arguments}, ensure_ascii=False)
    outcome, result = integrations.execute(config, request, confirmed=confirmed, max_chars=64_000, include_structured=True)
    raw, summary, data = _reply(result)
    if outcome != "data" or data.get("ok") is False or data.get("error"):
        code = data.get("error")
        if code == "campaign_telemetry_required":
            raise AdapterError("Телеметрия HOI4 не установлена. Закройте игру, включите мод телеметрии адаптера и загрузите кампанию снова.", code)
        message = data.get("reason") or summary or raw
        raise AdapterError(str(message)[:2000], code)
    markdown = data.get("markdown")
    text = markdown if isinstance(markdown, str) and markdown else summary
    response = {"text": text[:12_000]}
    if name == "hoi4_status":
        game = data.get("game")
        if isinstance(game, dict) and type(game.get("running")) is bool:
            response["game_running"] = game["running"]
    elif name == "hoi4_advance":
        if data.get("background") is not True:
            raise ValueError("Адаптер не подтвердил запуск автохода. Проверьте прогресс, прежде чем повторять команду.")
        response["running"] = True
    elif name == "hoi4_clock":
        op = arguments["action"]
        date = data.get("date")
        if op != "pause":
            active = data.get("running_in_background")
            days_run = data.get("days_run")
            reported_duration = type(days_run) is int or (type(days_run) is float and math.isfinite(days_run))
            if type(active) is bool:
                response["running"] = active
            elif op in ("join", "stop") and reported_duration:
                response.update(running=False, finished=True)
                date = data.get("end") or date
            else:
                raise ValueError("Адаптер не вернул состояние автохода. Его результат пока неизвестен.")
        if data.get("progress"):
            extra = json.dumps(data["progress"], ensure_ascii=False, indent=2)
            response["text"] = (response["text"] + "\n" + extra)[:12_000]
        if isinstance(date, str):
            response["date"] = date
    elif name in ("hoi4_research", "hoi4_production", "hoi4_focus"):
        response["text"] = raw[:12_000]
    return response


def action(config, operation, *, days=None, equipment="", factories=None, target=""):
    if not isinstance(operation, str):
        raise ValueError("Укажите действие кампании.")
    if operation == "connect":
        policy.require(config, "mcp")
        allowed = next((server.get("tools", []) for server in integrations.servers(config)
                        if server.get("id") == SERVER and server.get("enabled")), [])
        found = integrations.probe(config, SERVER)["tools"]
        available = [item["name"] for item in found if item["name"] in TOOLS and item["name"] in allowed]
        response = {"text": "HOI4 Live Tools", "available": available}
        if "hoi4_status" in available:
            try:
                result = _call(config, "hoi4_status", {"look": False}, confirmed=True)
            except (ValueError, OSError, RuntimeError) as error:
                response["status_error"] = str(error)
            else:
                response["game_running"] = result.get("game_running")
        if "hoi4_clock" in available:
            try:
                result = _call(config, "hoi4_clock", {"action": "status"}, confirmed=True)
            except (ValueError, OSError, RuntimeError) as error:
                response["clock_error"] = str(error)
                if isinstance(error, AdapterError) and error.code == "campaign_telemetry_required":
                    response["telemetry_required"] = True
            else:
                response.update(running=result["running"], date=result.get("date"))
        return response
    actions = {
        "status": ("hoi4_status", {"look": True}),
        "briefing": ("hoi4_briefing", {"save": "latest", "world": False, "remember": False}),
        "research": ("hoi4_research", {"action": "slots"}),
        "focus": ("hoi4_focus", {"action": "progress"}),
        "production": ("hoi4_production", {"action": "lines"}),
        "progress": ("hoi4_clock", {"action": "status"}),
        "result": ("hoi4_clock", {"action": "join", "wait_s": 0}),
        "stop": ("hoi4_clock", {"action": "stop"}),
        "pause": ("hoi4_clock", {"action": "pause"}),
    }
    if operation == "advance":
        if type(days) is not int or not 1 <= days <= 14:
            raise ValueError("Укажите число игровых дней от 1 до 14.")
        name, args = "hoi4_advance", {"days": days, "popups": "stop", "background": True, "max_seconds": 90}
    elif operation == "line":
        if not isinstance(equipment, str) or not equipment.strip() or len(equipment.strip()) > 120:
            raise ValueError("Укажите ID или имя снаряжения.")
        if type(factories) is not int or not 1 <= factories <= 5:
            raise ValueError("Укажите от 1 до 5 военных заводов.")
        name, args = "hoi4_production", {"action": "add", "equipment": equipment.strip(), "factories": factories}
    elif operation in ("start-research", "start-focus"):
        if not isinstance(target, str) or not target.strip() or len(target.strip()) > 120:
            raise ValueError("Укажите ID или точное имя в игре.")
        if operation == "start-research":
            name, args = "hoi4_research", {"action": "start", "tech": target.strip(), "replace": False}
        else:
            name, args = "hoi4_focus", {"action": "select", "focus": target.strip(), "if_idle": True, "replace": False}
    elif operation in actions:
        name, args = actions[operation]
    else:
        raise ValueError("Неизвестная операция кампании.")
    # This route receives explicit UI operations. Read-only voice requests
    # use the same fixed argument mapping below.
    return _call(config, name, args, confirmed=True)
