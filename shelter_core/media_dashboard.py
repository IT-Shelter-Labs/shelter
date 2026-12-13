"""Desktop media card. Cover images travel separately from the status poll."""

import asyncio
import base64
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import hashlib
import json
import math
import ntpath
import os
import re
import stat
import subprocess
import threading
import time
from urllib.parse import unquote, urlsplit

from shelter_core import media

MAX_ART = 1024 * 1024
CONTROLS = {"pause", "play", "previous", "next"}
# Around two dashboard polls. Older samples during a known switch may predate it.
SWITCH_SAMPLE_MAX_AGE = 6


def _key(item, identity=""):
    fields = [item.get(name, "") for name in ("source", "title", "artist", "album")]
    return hashlib.sha256(json.dumps([*fields, identity]).encode()).hexdigest()[:24]


def _number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (ValueError, TypeError, OverflowError):
        return None


def _timeline(position, duration, seekable, rate=1):
    if position is None or duration is None or not 0 < duration <= 7 * 86400:
        return None
    return {"position": min(duration, max(0, position)), "duration": duration,
            "seekable": seekable, "rate": rate if rate is not None and 0 <= rate <= 8 else 1}


def _windows_timeline(session, info):
    try:
        timeline = session.get_timeline_properties()
        position = (timeline.position - timeline.start_time).total_seconds()
        duration = (timeline.end_time - timeline.start_time).total_seconds()
        rate = _number(info.playback_rate)
        return _timeline(position, duration, bool(info.controls.is_playback_position_enabled), rate), timeline
    except (AttributeError, OSError, RuntimeError, TypeError, ValueError):
        return None, None


@dataclass(frozen=True)
class _PlaybackSample:
    source: str
    key: str
    signature: tuple
    position: float | None
    rate: float
    playing: bool
    observed_at: float


class _WindowsPlaybackClock:
    def __init__(self):
        self._lock = threading.Lock()
        self._previous = None

    @staticmethod
    def _signature(timeline, state):
        return (timeline["position"], timeline["duration"], state.start_time,
                getattr(state, "last_updated_time", None))

    @staticmethod
    def _from_other_item(previous, item, signature):
        return (previous is not None and previous.source == item["source"]
                and previous.key != item["key"] and previous.signature == signature)

    @staticmethod
    def _advance(position, duration, elapsed, rate):
        if position >= duration:
            return duration
        estimated = position + elapsed * rate
        # An outdated snapshot cannot establish that a playing item reached its end.
        return estimated if estimated < duration else None

    @staticmethod
    def _sample_age(updated):
        if not isinstance(updated, datetime) or updated.year <= 1601:
            return 0.0
        updated = updated.replace(tzinfo=updated.tzinfo or timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - updated).total_seconds())

    def update(self, item, state):
        with self._lock:
            if item is None:
                self._previous = None
                return None
            timeline = item["timeline"]
            previous = self._previous
            observed_at = time.monotonic()
            if timeline is None:
                if previous is not None:
                    self._previous = replace(previous, playing=False)
                return None
            signature = self._signature(timeline, state)
            position, duration, rate = (timeline[name] for name in ("position", "duration", "rate"))
            playing = item["playing"]
            if self._from_other_item(previous, item, signature):
                # Browser tabs can share one Windows session. Its title may update before its timeline.
                self._previous = replace(previous, playing=False)
                return None
            if previous is not None and previous.key == item["key"] and previous.signature == signature:
                if playing or previous.position is not None:
                    position = previous.position
                if playing and previous.playing and rate == previous.rate and position is not None:
                    position = self._advance(position, duration, observed_at - previous.observed_at, rate)
            elif playing:
                # Position describes LastUpdatedTime. On cold start a playing track may already be well underway.
                age = self._sample_age(signature[-1])
                if previous is None or previous.source != item["source"] or age <= SWITCH_SAMPLE_MAX_AGE:
                    position = self._advance(position, duration, age, rate)
            self._previous = _PlaybackSample(item["source"], item["key"], signature, position, rate,
                                             playing, observed_at)
            return {**timeline, "position": position} if position is not None else None

    def can_seek(self, item, state):
        signature = self._signature(item["timeline"], state)
        with self._lock:
            return not self._from_other_item(self._previous, item, signature)


_windows_clock = _WindowsPlaybackClock()


async def _windows_item():
    for session in await media._sessions():
        try:
            props = await asyncio.wait_for(session.try_get_media_properties_async(), 2)
            info = session.get_playback_info()
            controls = info.controls
            try:
                kind = props.playback_type
            except (ImportError, OSError):
                kind = None
            playing = int(info.playback_status) == media.PLAYING
            item = media._classify({"source": session.source_app_user_model_id, "title": props.title or "",
                "artist": props.artist or "", "album": props.album_title or "", "playing": playing,
                "kind": {1: "music", 2: "video"}.get(getattr(kind, "value", kind), "unknown"),
                "previous_enabled": bool(controls.is_previous_enabled), "next_enabled": bool(controls.is_next_enabled),
                "play_enabled": bool(controls.is_play_enabled), "pause_enabled": bool(controls.is_pause_enabled)})
            if not item["source"]:
                continue
            item["timeline"], timeline_state = _windows_timeline(session, info)
            item["key"] = _key(item)
            try:
                thumbnail = props.thumbnail
            except OSError:
                thumbnail = None
            item["has_artwork"] = thumbnail is not None
            return item, session, thumbnail, timeline_state
        except (AttributeError, OSError, RuntimeError, TimeoutError, TypeError, ValueError):
            continue
    return None, None, None, None


def _player(source, *arguments):
    return media._playerctl("--player", source, *arguments)


def _linux_item():
    states = media._playerctl("--all-players", "status", "--format", "{{playerInstance}}\x1f{{status}}") or ""
    players = [line.split("\x1f", 1) for line in states.split("\n")]
    for source, status in sorted((entry for entry in players if len(entry) == 2), key=lambda entry: entry[1] != "Playing"):
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,200}", source):
            continue
        keys = ("title", "artist", "album", "mpris:length", "mpris:trackid", "mpris:artUrl")
        template = "\x1f".join("{{" + key + "}}" for key in keys) + "\x1f."
        fields = (_player(source, "metadata", "--format", template) or "").split("\x1f")
        if len(fields) != len(keys) + 1:
            continue
        title, artist, album, length, track_id, artwork = fields[:-1]
        info = media._classify({"source": source, "title": title, "artist": artist, "album": album,
                                "playing": status == "Playing", "kind": "unknown"})
        position = _number(_player(source, "position"))
        microseconds = _number(length)
        info["timeline"] = _timeline(position, microseconds / 1e6 if microseconds is not None else None,
                                     _linux_can_seek(source))
        info["key"] = _key(info, track_id)
        info["has_artwork"] = artwork.startswith("file://")
        return info, artwork
    return None, None


def _linux_can_seek(source):
    try:
        result = subprocess.run(["gdbus", "call", "--session", "--dest", f"org.mpris.MediaPlayer2.{source}",
            "--object-path", "/org/mpris/MediaPlayer2", "--method", "org.freedesktop.DBus.Properties.Get",
            "org.mpris.MediaPlayer2.Player", "CanSeek"], capture_output=True, text=True, timeout=1)
        return result.returncode == 0 and "<true>" in result.stdout
    except (OSError, subprocess.TimeoutExpired):
        return False


def _windows_volume(source, scope=None, value=None):
    if scope not in (None, "application", "system"):
        return None
    from shelter_core import pc
    import comtypes
    import psutil
    from pycaw.pycaw import AudioUtilities

    app = ntpath.basename(source.lower())
    if "308046b0af4a39cb" in app:
        app = "firefox.exe"
    comtypes.CoInitialize()
    try:
        if scope != "system" and app.endswith(".exe"):
            matches = []
            try:
                for session in AudioUtilities.GetAllSessions():
                    try:
                        process = session.Process
                        if process and process.name().lower() == app:
                            matches.append(session.SimpleAudioVolume)
                    except (psutil.Error, OSError):
                        continue
            except (OSError, RuntimeError):
                matches = []
            if len(matches) == 1:
                control = matches[0]
                if value is not None:
                    control.SetMasterVolume(value / 100, None)
                return {"scope": "application", "level": round(control.GetMasterVolume() * 100)}
        if scope == "application":
            return None
        if value is not None:
            pc.set_volume(value)
        return {"scope": "system", "level": pc.get_volume()}
    finally:
        comtypes.CoUninitialize()


def _volume(source, scope=None, value=None):
    try:
        if os.name == "nt":
            return _windows_volume(source, scope, value)
        if scope not in (None, "player") or value is not None and _player(source, "volume", f"{value / 100:.2f}") is None:
            return None
        level = _number(_player(source, "volume"))
        return {"scope": "player", "level": round(max(0, min(1, level)) * 100)} if level is not None else None
    except (ImportError, OSError, RuntimeError, ValueError):
        return None


def _image(data):
    if not data or len(data) > MAX_ART:
        return None
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        kind = "png"
    elif data.startswith(b"\xff\xd8\xff"):
        kind = "jpeg"
    elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        kind = "webp"
    else:
        return None
    return f"data:image/{kind};base64," + base64.b64encode(data).decode("ascii")


async def _windows_artwork(thumbnail):
    from winrt.windows.storage.streams import DataReader

    with await asyncio.wait_for(thumbnail.open_read_async(), 2) as stream:
        if not 0 < stream.size <= MAX_ART:
            return None
        with DataReader(stream.get_input_stream_at(0)) as reader:
            size = await asyncio.wait_for(reader.load_async(stream.size), 2)
            data = bytearray(size)
            reader.read_bytes(data)
            return _image(data)


def _linux_artwork(uri):
    url = urlsplit(uri)
    if url.scheme != "file" or url.netloc not in ("", "localhost") or not url.path.startswith("/"):
        return None
    fd = os.open(unquote(url.path), os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_ART:
            return None
        return _image(file.read(MAX_ART + 1))


async def _windows_request(action, key, source, value):
    item, session, thumbnail, timeline_state = await _windows_item()
    if action == "status":
        timeline = _windows_clock.update(item, timeline_state)
        if item is not None:
            item = {**item, "timeline": timeline}
        return {"playing": item}
    if not item or item["key"] != key or item["source"] != source:
        return {"artwork": None} if action == "artwork" else {"ok": False}
    if action == "artwork":
        return {"artwork": await _windows_artwork(thumbnail) if thumbnail else None}
    timeline = item["timeline"]
    if action == "seek":
        if not timeline or not timeline["seekable"] or not 0 <= value <= timeline["duration"] \
                or not _windows_clock.can_seek(item, timeline_state):
            return {"ok": False}
        ticks = round((timeline_state.start_time.total_seconds() + value) * 10_000_000)
        return {"ok": bool(await asyncio.wait_for(session.try_change_playback_position_async(ticks), 2))}
    method = {"pause": session.try_pause_async, "play": session.try_play_async,
              "previous": session.try_skip_previous_async, "next": session.try_skip_next_async}[action]
    return {"ok": bool(await asyncio.wait_for(method(), 2))}


def api(request):
    action = request.get("action", "status")
    key, source = request.get("key"), request.get("source")
    if action not in (*CONTROLS, "status", "artwork", "seek", "volume"):
        raise ValueError("Неизвестная команда плеера")
    if action != "status" and (not isinstance(key, str) or len(key) != 24 or not isinstance(source, str)
                                or not 0 < len(source) <= 4096):
        raise ValueError("Не выбран элемент воспроизведения")
    value = _number(request.get("value")) if type(request.get("value")) in (int, float) else None
    if action in ("seek", "volume") and (value is None or value < 0):
        raise ValueError("Недопустимое значение для плеера")
    scope = request.get("scope")
    if action == "volume" and (value > 100 or scope not in ("player", "application", "system")):
        raise ValueError("Недопустимая громкость")
    try:
        if os.name == "nt" and action != "volume":
            response = asyncio.run(_windows_request(action, key, source, value))
            if action == "status" and response["playing"]:
                item = response["playing"]
                item["volume"] = _volume(item["source"])
            return response
        item, artwork = (asyncio.run(_windows_item())[0], None) if os.name == "nt" else _linux_item()
        if action == "status":
            if item:
                item["volume"] = _volume(item["source"])
            return {"playing": item}
        if item and item["key"] == key and item["source"] == source:
            if action == "artwork":
                return {"artwork": _linux_artwork(artwork) if item["has_artwork"] else None}
            if action == "volume":
                return {"ok": _volume(source, scope, value) is not None}
            if action == "seek":
                timeline = item["timeline"]
                return {"ok": bool(timeline and timeline["seekable"] and value <= timeline["duration"]
                                   and _player(source, "position", f"{value:.3f}") is not None)}
            return {"ok": media.control(action, source)}
    except (AttributeError, ImportError, OSError, RuntimeError, TimeoutError, TypeError, ValueError):
        if action == "status":
            return {"playing": media.now_playing()}
    return {"artwork": None} if action == "artwork" else {"ok": False}
