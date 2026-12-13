from datetime import datetime
import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from shelter_core import fastpath, scheduler


class VoiceIntervals(unittest.TestCase):
    def test_whole_numbers_and_compound_spans(self):
        for phrase, expected in [
            ("двадцать пять минут", 1500), ("два часа тридцать пять минут", 9300),
            ("одиннадцать секунд", 11), ("час двадцать минут", 4800),
            ("пять минут и тридцать секунд", 330), ("полчаса", 1800),
            ("полторы минуты", 90), ("полтора часа", 5400), ("1,5 часа", 5400),
            ("-3 минуты", None), ("потом", None), ("час и что-нибудь", None),
        ]:
            with self.subTest(phrase=phrase):
                self.assertEqual(fastpath.duration(phrase), expected)

    def test_reminder_keeps_label_after_all_time_units(self):
        run = Mock(return_value=("done", ""))
        fastpath.handle("напомни через час и пять минут позвонить маме", {}, run)
        run.assert_called_once_with("timer", "3900.0 | позвонить маме")

    def test_unknown_delay_does_not_trigger_default_power_action(self):
        run = Mock()
        reply, acted = fastpath.handle("выключи компьютер через какое-то время", {}, run)
        self.assertFalse(acted)
        self.assertIn("интервал", reply)
        run.assert_not_called()


class Schedule(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(scheduler, "PATH", str(Path(folder) / "schedule.json")))
        self.enterContext(patch.object(scheduler, "_items", []))
        self.enterContext(patch.object(scheduler, "_unsaved", False))
        self.now = datetime(2026, 12, 11, 15, 30)
        clock = self.enterContext(patch.object(scheduler, "datetime", wraps=datetime))
        clock.now.return_value = self.now
        self.enterContext(patch.object(scheduler.time, "time", return_value=self.now.timestamp()))

    def test_weekdays_and_afternoon_clock(self):
        self.assertEqual(scheduler.parse_days("по пятницам"), ([4], 0))
        self.assertEqual(scheduler.parse_days("пн, ср"), ([0, 2], 0))
        self.assertEqual(scheduler.parse_clock("в 2 дня"), (14, 0))
        self.assertEqual(scheduler.parse_clock("в 12 ночи"), (0, 0))
        once = scheduler.add_reminder("14:00", "в пятницу", "Встреча")
        self.assertEqual(datetime.fromtimestamp(once["due"]), datetime(2026, 12, 18, 14))
        self.assertIsNone(once["repeat"])

    def test_missed_weekly_reminder_is_rescheduled_on_disk(self):
        item = scheduler.add_reminder("10", "по пятницам", "Звонок")
        item["due"] = self.now.timestamp() - scheduler.STALE - 1
        scheduler._save()
        with patch.object(scheduler, "_fire") as notify:
            scheduler._tick()
            notify.assert_not_called()
        scheduler._items = None
        self.assertGreater(scheduler.all_items()[0]["due"], self.now.timestamp())

    def test_cancel_respects_kind_and_full_topic(self):
        scheduler.add_timer(15, "проверить почту")
        scheduler.add_reminder("22", "завтра", "проверить почту")
        scheduler.add_reminder("21", "завтра", "проверить календарь")
        self.assertEqual(scheduler.cancel("напоминание про проверить почту"), 1)
        self.assertEqual(len(scheduler.all_items()), 2)
        self.assertEqual(len(scheduler.timers()), 1)
        self.assertIn("15 с", scheduler.describe())

    def test_bad_entry_does_not_disable_valid_timers(self):
        path = Path(scheduler.PATH)
        item = scheduler.add_timer(20)
        payload = json.dumps({"items": [None, {"kind": "timer"}, item]})
        path.write_text(payload, encoding="utf-8")
        scheduler._items = None
        scheduler._tick()
        self.assertEqual(scheduler.timers(), [item])
        self.assertEqual(next(path.parent.glob("*.invalid-*")).read_text(encoding="utf-8"), payload)

    def test_failed_save_rolls_back_user_actions_and_retries_expiry(self):
        with patch.object(scheduler, "_save", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                scheduler.add_timer(10)
        self.assertEqual(scheduler.timers(), [])
        item = scheduler.add_timer(1)
        item["due"] -= 2
        with patch.object(scheduler, "_fire") as notify:
            with patch.object(scheduler, "_save", side_effect=OSError("disk")):
                with self.assertRaises(OSError):
                    scheduler.cancel_id(item["id"])
                scheduler._tick()
            scheduler._tick()
            notify.assert_called_once()
        scheduler._items = None
        self.assertEqual(scheduler.timers(), [])
