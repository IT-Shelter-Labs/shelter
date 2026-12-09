import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from shelter_core import hoi4_link, integrations


def setup(*names, args=None):
    return {"integrations": {"enabled": True, "servers": [{"id": "hoi4-live", "enabled": True,
            "command": sys.executable, "args": args or [], "tools": list(names), "timeout": 4}]}}


class Hoi4Reliability(unittest.TestCase):
    def test_probe_checks_the_game_separately_and_only_calls_allowed_tools(self):
        with patch.object(integrations, "probe", return_value={"tools": [{"name": n} for n in hoi4_link.TOOLS]}), \
                patch.object(integrations, "execute", side_effect=[
                    ("data", {"text": "not running", "data": {"game": {"running": False}}}),
                    ("data", {"text": "clock", "data": {"date": None, "running_in_background": False}}),
                ]) as calls:
            result = hoi4_link.action(setup("hoi4_status", "hoi4_clock"), "connect")
        self.assertEqual(result["available"], ["hoi4_status", "hoi4_clock"])
        self.assertIs(result["game_running"], False)
        self.assertIs(result["running"], False)
        self.assertIsNone(result["date"])
        self.assertEqual(json.loads(calls.call_args_list[0].args[1])["arguments"], {"look": False})

    def test_clock_handles_structured_data_and_older_embedded_json(self):
        replies = [
            ("data", {"text": "clock", "data": {"running_in_background": True, "date": "1936.1.3"}}),
            ("data", 'Отчёт\n{"days_run":2,"end":"1936.1.3"}'),
            ("data", {"text": "clock paused", "data": {"changed": True}}),
        ]
        with patch.object(integrations, "execute", side_effect=replies) as call:
            status = hoi4_link.action({}, "progress")
            self.assertIs(hoi4_link.action({}, "result")["finished"], True)
            self.assertEqual(hoi4_link.action({}, "pause"), {"text": "clock paused"})
        self.assertEqual((status["running"], status["date"]), (True, "1936.1.3"))
        self.assertEqual(json.loads(call.call_args.args[1])["arguments"], {"action": "pause"})

    def test_unknown_reply_is_never_a_success_or_completion(self):
        for op, args in (("advance", {"days": 3}), ("progress", {}), ("stop", {}), ("result", {})):
            with self.subTest(op=op), patch.object(integrations, "execute",
                    return_value=("data", {"text": "success?", "data": {"unexpected": True}})) as execute:
                with self.assertRaises(ValueError):
                    hoi4_link.action({}, op, **args)
                execute.assert_called_once()

    def test_probe_explains_missing_campaign_telemetry_without_claiming_idle(self):
        with patch.object(integrations, "probe", return_value={"tools": [{"name": "hoi4_clock"}]}), \
                patch.object(integrations, "execute", return_value=("fail", 'Telemetry needed\n{"error":"campaign_telemetry_required"}')):
            result = hoi4_link.action(setup("hoi4_clock"), "connect")
        self.assertTrue(result["telemetry_required"])
        self.assertIn("Телеметрия", result["clock_error"])
        self.assertNotIn("running", result)

    def test_stop_preserves_still_running_state(self):
        with patch.object(integrations, "execute", return_value=("data", '{"running_in_background":true}')):
            self.assertIs(hoi4_link.action({}, "stop")["running"], True)

    def test_completed_campaign_preserves_fractional_days_in_the_report(self):
        report = {"start": "1936.1.1.12", "end": "1936.1.3.0", "days_run": 1.5}
        for operation in ("result", "stop"):
            with self.subTest(operation=operation), patch.object(
                integrations, "execute", return_value=("data", {"text": "1.5 days", "data": report})
            ):
                self.assertEqual(hoi4_link.action({}, operation),
                                 {"text": "1.5 days", "running": False, "finished": True, "date": report["end"]})
        for invalid in (True, "1.5", float("inf"), float("nan")):
            with self.subTest(invalid=invalid), patch.object(
                integrations, "execute",
                return_value=("data", {"text": "unknown", "data": {**report, "days_run": invalid}}),
            ):
                with self.assertRaises(ValueError):
                    hoi4_link.action({}, "result")

    def test_failed_stdio_call_is_not_replayed_and_following_check_reconnects(self):
        fixture = '''import json, pathlib, sys
p = pathlib.Path(sys.argv[1])
for line in sys.stdin:
    req = json.loads(line)
    if "id" not in req:
        continue
    method = req["method"]
    if method == "initialize":
        result = {"protocolVersion": "2025-11-25", "capabilities": {}}
    elif method == "tools/list":
        result = {"tools": [{"name": "hoi4_clock", "inputSchema": {"type": "object"}}]}
    elif not p.exists():
        p.write_text(req["params"]["arguments"]["action"])
        sys.exit(0)
    else:
        assert req["params"]["arguments"]["action"] == "status"
        result = {"content": [{"type":"text","text":"clock"}],
                  "structuredContent": {"running_in_background": False, "date":"1936.1.1"}}
    print(json.dumps({"jsonrpc":"2.0", "id":req["id"], "result":result}), flush=True)
'''
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            script = root / "adapter.py"
            script.write_text(fixture, encoding="utf-8")
            hit = root / "seen"
            cfg = setup("hoi4_clock", args=[str(script), str(hit)])
            try:
                with self.assertRaisesRegex(RuntimeError, "не повторялся"):
                    hoi4_link.action(cfg, "stop")
                self.assertEqual(hit.read_text(), "stop")
                self.assertEqual(hoi4_link.action(cfg, "progress")["date"], "1936.1.1")
            finally:
                integrations.stop()
