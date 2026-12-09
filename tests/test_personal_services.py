import datetime as dt
import queue
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from shelter_core import personal_services as personal


class Inbox:
    def __init__(self):
        self.ids = [10, 11]
        self.sections = []

    def uid(self, operation, *args):
        if operation == "SEARCH":
            return "OK", [" ".join(map(str, self.ids)).encode()]
        self.sections.append(args[1])
        return "OK", [(b"FETCH", (b"From: Alex <test@example.test>\r\nSubject: Hello\r\n"
                                  b"Content-Type: text/html; charset=utf-8\r\n\r\n"
                                  b"<p>First line.</p><script>hidden message</script><div>Second line.</div>"))]


class PersonalServicesTest(unittest.TestCase):
    def setUp(self):
        self.mailbox = Inbox()

        @contextmanager
        def connected(_options):
            yield self.mailbox, "42"

        self.enterContext(patch.object(personal, "_inbox", connected))
        self.enterContext(patch.object(personal, "NOTICES", []))

    def test_inbox_and_explicit_read_use_peek(self):
        data = personal.inbox({})
        self.assertEqual(data["unread"], 2)
        self.assertEqual([message["id"] for message in data["messages"]], ["42:11", "42:10"])
        self.assertTrue(all("HEADER.FIELDS" in section for section in self.mailbox.sections))
        with self.assertRaises(ValueError):
            personal.letter({}, "40:11")
        letter = personal.letter({}, "42:11")
        self.assertEqual(letter["body"], "First line.\nSecond line.")
        self.assertIn("BODY.PEEK[]<0.65536>", self.mailbox.sections[-1])
        self.assertEqual(personal._summary(letter), "First line. Second line.")
        self.assertIn("Tomorrow works.", personal._draft({}, letter, "Tomorrow works.", {}))

    def test_phone_access_needs_separate_permission(self):
        config = {"personal": {"mail": {"provider": "gmail", "address": "test@example.test", "password": "synthetic"}}}
        self.assertFalse(personal.dispatch(config, {"op": "status"}, phone=True)["mail"])
        with self.assertRaises(PermissionError):
            personal.dispatch(config, {"op": "read"}, phone=True)
        personal._notify(queue.Queue(), "mail", "Новый отправитель", config["personal"]["mail"])
        self.assertFalse(personal.dispatch(config, {"op": "notices", "after": 0}, phone=True)["notices"])
        config["personal"]["mail"]["phone"] = True
        self.assertEqual(personal.dispatch(config, {"op": "read"}, phone=True)["message"]["sender"], "Alex")
        notices = personal.dispatch(config, {"op": "notices", "after": 0}, phone=True)["notices"]
        self.assertEqual(notices[0]["text"], "Новый отправитель")
        self.assertNotIn("password", str(personal.dispatch(config, {"op": "status"}, phone=True)))

    def test_monitor_announces_new_senders_once(self):
        options = {"provider": "gmail", "address": "test@example.test"}
        state, events = {}, queue.Queue()
        personal._watch_mail(options, state, events)
        self.assertTrue(events.empty())
        self.mailbox.ids.append(12)
        personal._watch_mail(options, state, events)
        self.assertEqual(events.get_nowait(), ("personal_notice", "Вам пришло письмо от Alex."))
        personal._watch_mail(options, state, events)
        self.assertTrue(events.empty())

    def test_private_calendar_recurring_dates_and_reminders(self):
        now = dt.datetime(2026, 12, 5, 8, tzinfo=dt.timezone.utc)
        feed = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Test//Shelter//EN\r\nX-WR-TIMEZONE:Asia/Yekaterinburg\r\n"
                "BEGIN:VEVENT\r\nUID:fixture-1\r\nDTSTAMP:20261128T120000Z\r\nDTSTART:20261129T070000Z\r\n"
                "RRULE:FREQ=WEEKLY\r\nSUMMARY:День рождения\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n").encode()
        events = personal._parse_calendar(feed, now, 8)
        self.assertEqual([event["start"][:10] for event in events], ["2026-12-06", "2026-12-13"])
        self.assertIn("T12:00:00+05:00", events[0]["start"])
        self.assertNotEqual(events[0]["id"], events[1]["id"])
        self.assertIn("подарок", events[0]["tip"])
        imminent = {**events[0], "start": (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=3)).isoformat()}
        with patch.object(personal, "calendar_events", return_value=[imminent]):
            state, bus = {}, queue.Queue()
            personal._watch_calendar({}, state, bus)
            personal._watch_calendar({}, state, bus)
        self.assertEqual(bus.qsize(), 1)
        with self.assertRaises(ValueError):
            personal._calendar_url({"ical_secret": "https://calendar.google.com.invalid/calendar/ical/a/private-b/basic.ics"})
        self.assertEqual(personal._calendar_url({"ical_secret": "https://calendar.google.com/calendar/ical/a/private-b/basic.ics"}),
                         "https://calendar.google.com/calendar/ical/a/private-b/basic.ics")

    def test_notices_cannot_cross_account_changes(self):
        old = {"provider": "gmail", "address": "old@example.test", "password": "old", "phone": True}
        replacement = {**old, "address": "new@example.test"}
        config = {"personal": {"mail": old}}
        personal._notify(queue.Queue(), "mail", "old notice", old)
        self.assertEqual(len(personal.dispatch(config, {"op": "notices", "after": 0}, phone=True)["notices"]), 1)
        config["personal"]["mail"] = replacement
        self.assertEqual(personal.dispatch(config, {"op": "notices", "after": 0}, phone=True)["notices"], [])
        personal._notify(queue.Queue(), "mail", "new notice", replacement)
        notices = personal.dispatch(config, {"op": "notices", "after": 0}, phone=True)["notices"]
        self.assertEqual([n["text"] for n in notices], ["new notice"])
        self.assertNotIn("scope", notices[0])

    def test_failed_fetch_retries_without_announcing_later_uids_twice(self):
        options = {"provider": "gmail", "address": "test@example.test"}
        state, bus = {}, queue.Queue()
        personal._watch_mail(options, state, bus)
        self.mailbox.ids += [12, 13]
        normal = personal._fetch
        with patch.object(personal, "_fetch", side_effect=lambda c, uid, section: None if uid == 12 else normal(c, uid, section)):
            personal._watch_mail(options, state, bus)
        self.assertEqual(state["mail"]["uid"], 11)
        personal._watch_mail(options, state, bus)
        personal._watch_mail(options, state, bus)
        self.assertEqual(bus.qsize(), 2)

    def test_calendar_reminders_are_due_only_within_24h_and_not_limited(self):
        now = dt.datetime.now(dt.timezone.utc)
        event = lambda i, hours: {"id": str(i), "start": (now + dt.timedelta(hours=hours)).isoformat(),
                                  "title": f"Test {i}", "tip": "", "all_day": False}
        scope, bus = {}, queue.Queue()
        with patch.object(personal, "calendar_events", return_value=[event(i, 23.99) for i in range(23)] + [event(23, 24.01), event(24, -1)]) as fetch:
            personal._watch_calendar({}, scope, bus)
            personal._watch_calendar({}, scope, bus)
        self.assertEqual(fetch.call_args.kwargs, {"days": 1, "limit": None})
        self.assertEqual(bus.qsize(), 23)


    def test_phone_endpoint_rejects_plain_lan_even_with_spoofed_proxy_header(self):
        import http.client
        import json
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from shelter_core import companion, companion_devices

        config = {"companion": {"enabled": True, "port": 0}, "personal": {
            "mail": {"provider": "gmail", "address": "test@example.test", "password": "unused", "phone": True}}}
        with tempfile.TemporaryDirectory() as folder, patch.object(companion_devices, "STORE", str(Path(folder) / "devices.json")), patch.object(companion, "_token", return_value="fixture"):
            server = companion.CompanionServer(config, queue.Queue())
            server.start()
            try:
                code = companion_devices.pairing_code()["code"]
                _, token = companion_devices.pair(code, "Synthetic paired phone")
                def request(token, headers=None):
                    conn = http.client.HTTPConnection("127.0.0.1", server.server.server_address[1], timeout=3)
                    try:
                        conn.request("POST", "/api/personal", '{"op":"status"}', {
                            "Authorization": "Bearer " + token, "Content-Type": "application/json", **(headers or {})})
                        response = conn.getresponse()
                        return response.status, json.loads(response.read())
                    finally:
                        conn.close()

                self.assertEqual(request("fixture")[0], 403)
                status, payload = request(token)
                self.assertEqual(status, 200)
                self.assertTrue(payload["mail"])
                self.assertNotIn("unused", str(payload))
                with patch.object(companion.ipaddress, "ip_address", return_value=SimpleNamespace(is_loopback=False)):
                    self.assertEqual(request(token, {"X-Forwarded-Proto": "https"})[0], 403)
            finally:
                server.stop()

