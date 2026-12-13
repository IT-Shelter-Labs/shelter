import base64
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from shelter_core import media_dashboard as dashboard


class MediaDashboardTests(unittest.TestCase):
    def test_windows_cold_start_uses_time_since_player_published_position(self):
        state = SimpleNamespace(start_time=timedelta(),
                                last_updated_time=datetime.now(timezone.utc) - timedelta(seconds=40))
        item = {"source": "firefox.exe", "key": "music", "playing": True,
                "timeline": dashboard._timeline(0.25, 174.07, True)}
        clock = dashboard._WindowsPlaybackClock()
        position = clock.update(item, state)["position"]
        self.assertAlmostEqual(position, 40.25, delta=0.5)

    def test_windows_cold_start_respects_pause_rate_and_unreliable_timestamps(self):
        now = datetime.now(timezone.utc)
        item = {"source": "firefox.exe", "key": "music", "playing": True,
                "timeline": dashboard._timeline(12, 180, True, 1.5)}
        state = SimpleNamespace(start_time=timedelta(), last_updated_time=now - timedelta(seconds=30))
        self.assertAlmostEqual(dashboard._WindowsPlaybackClock().update(item, state)["position"], 57, delta=0.5)
        self.assertEqual(dashboard._WindowsPlaybackClock().update({**item, "playing": False}, state)["position"], 12)
        state.last_updated_time = now + timedelta(seconds=30)
        self.assertEqual(dashboard._WindowsPlaybackClock().update(item, state)["position"], 12)
        state.last_updated_time = datetime(1601, 1, 1, tzinfo=timezone.utc)
        self.assertEqual(dashboard._WindowsPlaybackClock().update(item, state)["position"], 12)
        state.last_updated_time = now - timedelta(seconds=180)
        self.assertIsNone(dashboard._WindowsPlaybackClock().update(item, state))

    def test_windows_timeline_does_not_add_time_spent_in_another_tab(self):
        timeline = SimpleNamespace(position=timedelta(seconds=152), start_time=timedelta(),
                                   end_time=timedelta(seconds=180),
                                   last_updated_time=datetime.now(timezone.utc) - timedelta(seconds=42))
        session = SimpleNamespace(get_timeline_properties=lambda: timeline)
        info = SimpleNamespace(playback_rate=1.0, controls=SimpleNamespace(is_playback_position_enabled=True))
        reading, state = dashboard._windows_timeline(session, info)
        self.assertEqual(reading, dashboard._timeline(152, 180, True))
        self.assertIs(state, timeline)

    def test_windows_switch_between_firefox_music_and_video(self):
        clock = dashboard._WindowsPlaybackClock()
        track = {"source": "firefox.exe", "key": "music", "playing": True}
        video = {"source": "firefox.exe", "key": "video", "playing": True}
        now = 0
        stale_update = datetime.now(timezone.utc) - timedelta(seconds=42)

        def sample(item, position, duration, update, playing=True):
            state = SimpleNamespace(start_time=timedelta(), last_updated_time=update)
            timeline = dashboard._timeline(position, duration, True)
            snapshot = {**item, "timeline": timeline, "playing": playing}
            return clock.update(snapshot, state)

        with patch.object(dashboard.time, "monotonic", side_effect=lambda: now):
            self.assertEqual(sample(track, 144, 180, 1)["position"], 144)
            now = 3
            self.assertEqual(sample(track, 144, 180, 1)["position"], 147)
            now = 6
            self.assertEqual(sample(track, 148, 180, 2, playing=False)["position"], 148)
            now = 9
            self.assertIsNone(sample(video, 148, 180, 2))
            self.assertFalse(clock.can_seek({**video, "timeline": dashboard._timeline(148, 180, True)},
                                            SimpleNamespace(start_time=timedelta(), last_updated_time=2)))
            now = 12
            self.assertIsNone(sample(video, 148, 180, 2))
            now = 15
            self.assertEqual(sample(video, 6, 1440, 3)["duration"], 1440)
            now = 45
            self.assertIsNone(sample(track, 6, 1440, 3))
            now = 48
            self.assertEqual(sample(track, 152, 180, stale_update)["position"], 152)
            now = 51
            self.assertEqual(sample(track, 152, 180, stale_update)["position"], 155)
            now = 90
            self.assertIsNone(sample(track, 152, 180, stale_update))
            now = 93
            self.assertEqual(sample(track, 12, 180, 5)["position"], 12)
            now = 96
            self.assertIsNone(sample(video, 12, 180, 5))
            now = 99
            self.assertEqual(sample(track, 12, 180, 5)["position"], 12)

    def test_windows_pause_resume_same_sample_excludes_paused_seconds(self):
        state = SimpleNamespace(start_time=timedelta(), last_updated_time=None)
        item = {"source": "firefox.exe", "key": "music", "playing": True,
                "timeline": dashboard._timeline(10, 180, True)}
        clock = dashboard._WindowsPlaybackClock()
        with patch.object(dashboard.time, "monotonic", side_effect=[0, 3, 6, 70, 73, 103]):
            self.assertEqual(clock.update(item, state)["position"], 10)
            self.assertEqual(clock.update(item, state)["position"], 13)
            self.assertEqual(clock.update({**item, "playing": False}, state)["position"], 13)
            self.assertEqual(clock.update(item, state)["position"], 13)
            self.assertEqual(clock.update(item, state)["position"], 16)
            self.assertEqual(clock.update(item, state)["position"], 46)

    def test_cover_is_bounded_and_excludes_active_content(self):
        png = b"\x89PNG\r\n\x1a\nexample"
        with TemporaryDirectory() as directory:
            file = Path(directory, "cover.png")
            file.write_bytes(png)
            self.assertIsNone(dashboard._image(b"<svg></svg>"))
            self.assertIsNone(dashboard._image(png + b"\0" * dashboard.MAX_ART))
            self.assertIsNone(dashboard._linux_artwork("https://example.invalid/cover.png"))
            if dashboard.os.name != "nt":
                self.assertEqual(dashboard._linux_artwork(file.as_uri()), "data:image/png;base64," + base64.b64encode(png).decode())

    def test_windows_seek_uses_media_time_offset_and_rejects_old_track(self):
        class Player:
            async def try_change_playback_position_async(self, ticks):
                calls.append(ticks)
                return True

        calls = []
        item = {"source": "app.exe", "key": "a" * 24,
                "timeline": dashboard._timeline(2, 150, True)}
        command = dict(action="seek", source=item["source"], key=item["key"], value=30)
        state = SimpleNamespace(start_time=timedelta(seconds=5))
        with patch.object(dashboard.os, "name", "nt"), patch.object(dashboard, "_windows_item", return_value=(item, Player(), None, state), autospec=True):
            self.assertEqual(dashboard.api({**command, "key": "x" * 24}), {"ok": False})
            self.assertEqual(dashboard.api({**command, "value": 151}), {"ok": False})
            self.assertEqual(dashboard.api(command), {"ok": True})
        self.assertEqual(calls, [350_000_000])

    def test_volume_cannot_change_a_different_player_or_scope(self):
        item = {"source": "vlc.instance42", "key": "k" * 24}
        request = dict(action="volume", key=item["key"], source=item["source"], scope="player", value=42)
        with patch.object(dashboard.os, "name", "posix"), patch.object(dashboard, "_linux_item", return_value=(item, None)), \
                patch.object(dashboard.media, "_playerctl", side_effect=["", "0.42"]) as command:
            self.assertEqual(dashboard.api({**request, "source": "other"}), {"ok": False})
            self.assertEqual(dashboard.api({**request, "scope": "system"}), {"ok": False})
            self.assertEqual(dashboard.api(request), {"ok": True})
            command.assert_any_call("--player", "vlc.instance42", "volume", "0.42")
