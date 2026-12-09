"""Loopback transport for the Shelter Factorio mod's typed commands."""

import json
import math
import os
import re
import socket
import struct
import time


IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,160}")
PLAYER = re.compile(r"[A-Za-z0-9_.-]{1,60}")
PREFIX = "SHELTER/1 "
READ_TIMEOUT = 2.0
MUTATIONS = {"craft", "stop", "research", "build", "machine"}
UNKNOWN_OUTCOME = "Factorio не подтвердила результат. Команда могла выполниться: сначала обновите статус или проверьте игру."


def _read(sock, size, deadline):
    data = bytearray()
    while len(data) < size:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Factorio RCON response exceeded its deadline")
        sock.settimeout(remaining)
        part = sock.recv(size - len(data))
        if not part:
            raise ValueError("Factorio закрыл соединение RCON.")
        data.extend(part)
    return data


def _send(sock, request, kind, value):
    body = value.encode("utf-8") + b"\0\0"
    sock.sendall(struct.pack("<iii", len(body) + 8, request, kind) + body)


def _receive(sock, deadline):
    size, = struct.unpack("<i", _read(sock, 4, deadline))
    if not 10 <= size <= 65_536:
        raise ValueError("Неверный размер ответа Factorio RCON.")
    body = _read(sock, size, deadline)
    if body[-2:] != b"\0\0" or b"\0" in body[8:-2]:
        raise ValueError("Неверное завершение пакета Factorio RCON.")
    request, kind = struct.unpack_from("<ii", body)
    return request, kind, bytes(body[8:-2]).decode("utf-8")


def configured(config):
    return bool((config.get("factorio") or {}).get("player"))


def _integer(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


def _number(value, minimum, maximum):
    return type(value) in (int, float) and minimum <= value <= maximum and math.isfinite(value)


def _rows(value):
    # The Factorio serializer may encode an empty Lua table as an object.
    return [] if value == {} else value


def _valid_job(job):
    return (isinstance(job, dict) and isinstance(job.get("recipe"), str) and IDENTIFIER.fullmatch(job["recipe"])
            and job.get("state") in ("waiting", "crafting", "stopped", "complete", "blocked", "timeout")
            and _integer(job.get("total"), 1, 100) and _integer(job.get("done"), 0, job["total"]))


def _validated_result(result, operation, player, recipe, count):
    if operation in ("status", "craft", "stop"):
        inventory = _rows(result.get("inventory"))
        job = result.get("job")
        if (not isinstance(result.get("player"), str) or result["player"].casefold() != player.casefold()
                or not isinstance(result.get("surface"), str) or not result["surface"]
                or not isinstance(result.get("research"), str)
                or not all(_number(result.get(axis), -10_000_000, 10_000_000) for axis in ("x", "y"))
                or not _number(result.get("progress"), 0, 1)
                or not isinstance(inventory, list) or len(inventory) > 12
                or any(not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"]
                       or not _integer(item.get("count"), 1, 2**53) for item in inventory)
                or (job is not None and not _valid_job(job))):
            raise ValueError("Factorio вернула неверное состояние игрока.")
        if operation == "craft" and (not job or job["recipe"] != recipe or job["total"] != count
                                      or job["state"] not in ("waiting", "crafting", "complete")):
            raise ValueError("Factorio не подтвердила постановку выбранного рецепта в очередь.")
        if operation == "stop" and "stopped" in result and (type(result["stopped"]) is not bool
                or (result["stopped"] and (not job or job["state"] != "stopped"))
                or (job and job["state"] in ("waiting", "crafting"))):
            raise ValueError("Factorio не подтвердила остановку производства.")
        return {**result, "inventory": inventory, "job": job}
    if operation == "plan":
        ingredients = _rows(result.get("ingredients"))
        if (_integer(result.get("craftable"), 0, 2**53) and isinstance(ingredients, list)
                and all(isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"]
                        and item.get("type") in ("item", "fluid") and _number(item.get("required"), 0, 2**53)
                        and _integer(item.get("carried"), 0, 2**53) for item in ingredients)):
            return {**result, "ingredients": ingredients}
    if operation == "research" and result.get("research") == recipe:
        return result
    if operation == "machine" and result.get("recipe") == recipe and isinstance(result.get("machine"), str) and result["machine"]:
        return result
    if operation == "build" and _integer(result.get("total"), 1, 120) and _integer(result.get("placed"), 0, result["total"]):
        return result
    raise ValueError("Factorio не подтвердила параметры команды.")


def request(config, operation, *, recipe="", count=None, x=None, y=None):
    cfg = config.get("factorio") or {}
    player = cfg.get("player", "")
    port = cfg.get("rcon_port", 27015)
    password = os.environ.get("SHELTER_FACTORIO_PASSWORD") or cfg.get("rcon_password", "")
    if not isinstance(player, str) or not PLAYER.fullmatch(player):
        raise ValueError("Укажите имя игрока в настройках Factorio.")
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Неверный порт Factorio RCON.")
    if not isinstance(password, str) or not password or len(password) > 512 or "\0" in password:
        raise ValueError("Укажите пароль RCON для своего сервера Factorio.")
    command = f"/shelter-bridge {player} {operation}"
    if operation in ("plan", "craft"):
        if not isinstance(recipe, str) or not IDENTIFIER.fullmatch(recipe):
            raise ValueError("Укажите ID рецепта Factorio.")
        if type(count) is not int or not 1 <= count <= 100:
            raise ValueError("Укажите число выполнений рецепта от 1 до 100.")
        command += f" {recipe} {count}"
    elif operation == "research":
        if not isinstance(recipe, str) or not IDENTIFIER.fullmatch(recipe):
            raise ValueError("Укажите ID технологии Factorio.")
        command += f" {recipe}"
    elif operation in ("build", "machine"):
        if any(type(value) is not int or abs(value) > 1_000_000 for value in (x, y)):
            raise ValueError("Укажите две целые координаты Factorio.")
        if operation == "machine":
            if not isinstance(recipe, str) or not IDENTIFIER.fullmatch(recipe):
                raise ValueError("Укажите ID рецепта Factorio.")
            command += f" {recipe}"
        command += f" {x} {y}"
    elif operation not in ("status", "stop"):
        raise ValueError("Неизвестная операция Factorio.")
    submitted = False
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=READ_TIMEOUT) as sock:
            _send(sock, 1, 3, password)
            deadline = time.monotonic() + READ_TIMEOUT
            for _ in range(3):
                request_id, kind, _ = _receive(sock, deadline)
                if request_id == -1:
                    raise ValueError("Factorio отклонил пароль RCON.")
                if request_id == 1 and kind == 2:
                    break
            else:
                raise ValueError("Factorio не подтвердил подключение RCON.")
            submitted = True
            sock.settimeout(READ_TIMEOUT)
            _send(sock, 2, 2, command)
            request_id, kind, payload = _receive(sock, time.monotonic() + READ_TIMEOUT)
        if request_id != 2 or kind != 0 or not payload.startswith(PREFIX):
            raise ValueError("Сервер не ответил через мост Shelter. Проверьте версию мода.")
        result = json.loads(payload[len(PREFIX):])
        if not isinstance(result, dict):
            raise ValueError("Мод Factorio вернул неверные данные.")
    except (OSError, ValueError) as error:
        if submitted and operation in MUTATIONS:
            raise ValueError(UNKNOWN_OUTCOME) from error
        if isinstance(error, OSError):
            raise ValueError("Factorio RCON не отвечает на этом компьютере.") from error
        if isinstance(error, (UnicodeError, json.JSONDecodeError)):
            raise ValueError("Мод Factorio вернул нечитаемые данные.") from error
        raise
    if result.get("ok") is not True:
        messages = {
            "player": "Игрок отсутствует на сервере.",
            "disabled": "Включите управление командой /shelter-remote в игре.",
            "busy": "Сначала завершите или остановите текущую задачу производства.",
            "recipe": "Рецепт недоступен для этой команды.",
            "research": "Игра не приняла технологию в очередь исследования.",
            "admin": "Для управления исследованиями нужны права администратора мира.",
            "blueprint": "Возьмите в курсор настроенный чертёж Factorio.",
            "blueprint_size": "Выберите чертёж до 120 объектов без плиток, размером до 48 на 48 клеток.",
            "position": "Укажите точку не дальше 24 клеток от персонажа.",
            "machine": "В пределах досягаемости должен быть один ваш сборочный автомат у указанных координат.",
            "assigned": "У автомата уже задан другой рецепт. Очистите его в игре, чтобы сохранить материалы.",
            "machine_recipe": "Factorio не подтвердила рецепт для этого автомата.",
        }
        code = result.get("error")
        if not isinstance(code, str) or not code:
            raise ValueError(UNKNOWN_OUTCOME if operation in MUTATIONS else "Мод Factorio не подтвердил ответ.")
        raise ValueError(messages.get(code, "Мод Factorio отклонил команду."))
    try:
        return _validated_result(result, operation, player, recipe, count)
    except ValueError as error:
        if operation in MUTATIONS:
            raise ValueError(UNKNOWN_OUTCOME) from error
        raise
