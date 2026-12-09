import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from shelter_core import factorio_companion, factorio_link, game_assist


CFG = {"factorio": {"player": "Engineer", "rcon_port": 27015, "rcon_password": "fixture"}}
BASE = {"ok": True, "player": "Engineer", "surface": "nauvis", "research": "",
        "x": 0, "y": -4, "progress": 0, "inventory": {}}


def packet(request, kind, payload):
    body = struct.pack("<ii", request, kind) + payload.encode() + bytes(2)
    return struct.pack("<i", len(body)) + body


def response(data):
    return packet(2, 0, "SHELTER/1 " + json.dumps(data))


class FakeSocket:
    def __init__(self, *chunks):
        self.incoming = io.BytesIO(b"".join(chunks))
        self.sent = []
        self.timeouts = []
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def sendall(self, data):
        self.sent.append(data)
    def settimeout(self, timeout):
        self.timeouts.append(timeout)
    def recv(self, size):
        return self.incoming.read(min(size, 3))


class FactorioLinkTests(unittest.TestCase):
    def request(self, reply, operation="status", **kw):
        self.sock = FakeSocket(packet(1, 0, ""), packet(1, 2, ""), reply)
        with patch.object(factorio_link.socket, "create_connection", return_value=self.sock) as connect:
            try:
                return factorio_link.request(CFG, operation, **kw)
            finally:
                connect.assert_called_once_with(("127.0.0.1", 27015), timeout=2)

    def test_fragmented_frames_and_empty_inventory(self):
        out = self.request(response(BASE))
        self.assertEqual((out["player"], out["inventory"], out["job"]), ("Engineer", [], None))
        self.assertIn(b"/shelter-bridge Engineer status", self.sock.sent[-1])

    def test_crafting_requires_matching_recipe_quantity_and_state(self):
        job = {"recipe": "iron-gear-wheel", "done": 0, "total": 2, "state": "waiting"}
        self.assertEqual(self.request(response({**BASE, "job": job}), "craft",
                                      recipe="iron-gear-wheel", count=2)["job"], job)
        self.assertRaisesRegex(ValueError, "могла выполниться", self.request, response({**BASE, "job": job}),
                               "craft", recipe="iron-gear-wheel", count=3)

    def test_mutation_disconnect_is_not_retried(self):
        self.assertRaisesRegex(ValueError, "могла выполниться", self.request, b"", "stop")
        self.assertEqual(len(self.sock.sent), 2)
        self.assertRaisesRegex(ValueError, "могла выполниться", self.request,
                               response({"ok": True, "research": "wrong"}), "research", recipe="automation")

    def test_explicit_denial_is_not_ambiguous(self):
        self.assertRaisesRegex(ValueError, "администратора", self.request, response({"error": "admin"}),
                               "research", recipe="automation")

    def test_authentication_failure_never_sends_command(self):
        sock = FakeSocket(packet(-1, 2, ""))
        with patch.object(factorio_link.socket, "create_connection", return_value=sock):
            with self.assertRaisesRegex(ValueError, "пароль"):
                factorio_link.request(CFG, "stop")
        self.assertEqual(len(sock.sent), 1)

    def test_fragmentation_does_not_reset_deadline(self):
        sock = FakeSocket(packet(1, 2, ""))
        with patch.object(factorio_link.time, "monotonic", side_effect=[0.0, 0.75, 1.0]):
            with self.assertRaises(TimeoutError):
                factorio_link._receive(sock, deadline=1.0)
        self.assertEqual(sock.timeouts, [1.0, 0.25])

    def test_stop_only_reports_new_transition(self):
        job = {"recipe": "iron-gear-wheel", "done": 1, "total": 2, "state": "stopped"}
        current = self.request(response({**BASE, "job": job, "stopped": True}), "stop")
        self.assertIn("может закончиться", game_assist.factorio_stop_message(current))
        repeated = self.request(response({**BASE, "job": job, "stopped": False}), "stop")
        self.assertEqual(game_assist.factorio_stop_message(repeated), "Активной задачи производства нет.")
        old_mod = self.request(response({**BASE, "job": job}), "stop")
        self.assertIn("не сообщает", game_assist.factorio_stop_message(old_mod))

    def test_status_fallback_is_labeled_and_must_match_configured_player(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / game_assist.SNAPSHOT
            state = {**BASE, "format": "shelter-factorio-1", "inventory": []}
            path.write_text(json.dumps(state), encoding="utf-8")
            with patch.object(factorio_link, "request", side_effect=ValueError("Сервер недоступен")):
                report = game_assist.factorio_status(CFG, path)
                self.assertEqual(report["state"]["player"], "Engineer")
                self.assertIn("не состояние сервера", report["message"])
                self.assertEqual(report["source"], "snapshot")
                path.write_text(json.dumps({**state, "player": "SomeoneElse"}), encoding="utf-8")
                self.assertIsNone(game_assist.factorio_status(CFG, path)["state"])


class FactorioCompanionTests(unittest.TestCase):
    def test_invalid_roster_never_mutates(self):
        game = {"connected": True, "snapshot": {"companions": [None]}}
        with patch.object(factorio_companion, "_state", return_value=(game, {})), \
                patch.object(factorio_companion, "_call") as call:
            with self.assertRaisesRegex(ValueError, "неверного напарника"):
                factorio_companion.action({}, "spawn")
            call.assert_not_called()

    def test_spawn_checks_ids_beyond_display_cap(self):
        # ID 1 is live but is not one of the first 100 rows returned to the UI.
        companions = [{"id": i, "name": str(i)} for i in [*range(2, 102), 1]]
        game = {"connected": True, "snapshot": {"companions": companions}}
        with patch.object(factorio_companion, "_state", return_value=(game, {})), \
                patch.object(factorio_companion, "_call", return_value={}) as call:
            self.assertEqual(len(factorio_companion.action({}, "status")["companions"]), 100)
            self.assertEqual(factorio_companion.action({}, "spawn")["id"], 102)
            self.assertEqual(call.call_args.args[2]["args"]["companionId"], 102)
