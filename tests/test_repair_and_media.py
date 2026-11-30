import hashlib
import http.client
import os
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
import zipfile
from unittest.mock import patch

from shelter_core import browser_episode
from shelter_core import llm
from shelter_core import media
from shelter_core import neural
from shelter_core import setup_tool
from shelter_core import startup_assets
from shelter_core import tts_server
from shelter_core import voice_assets


class RecoveryTests(unittest.TestCase):
    def test_partial_hub_snapshot_repairs_only_missing_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in voice_assets.REQUIRED:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"{}")
            victim = voice_assets.REQUIRED[-1]
            (root / victim).unlink()
            self.assertEqual(voice_assets.missing(root), [victim])

            def download(model, name, **kwargs):
                self.assertEqual(model, voice_assets.BASE)
                self.assertEqual(kwargs["endpoint"], "https://huggingface.co")
                (root / name).write_bytes(b"{}")

            with patch.object(voice_assets, "cached", return_value=None), patch.dict("sys.modules", {"huggingface_hub": SimpleNamespace(
                snapshot_download=lambda *args, **kwargs: str(root), hf_hub_download=download
            )}):
                self.assertEqual(tts_server.resolve(voice_assets.BASE), str(root))
            self.assertFalse(voice_assets.missing(root))

    def test_ollama_retries_handshake_and_skips_an_installed_latest_tag(self):
        timeout = RuntimeError("pull model manifest: net/http: TLS handshake timeout")
        with (
            patch.object(setup_tool, "_ollama_alive", return_value=True),
            patch.object(setup_tool, "ollama_models", side_effect=[[], ["embeddinggemma:latest"]]),
            patch.object(setup_tool, "_pull_model_once", side_effect=[timeout, None]) as pull,
            patch.object(setup_tool.time, "sleep"),
            patch.object(setup_tool, "emit") as emit,
        ):
            setup_tool.pull_model("embeddinggemma")
            setup_tool.pull_model("embeddinggemma")
        self.assertEqual(pull.call_count, 2)
        self.assertEqual(emit.call_args.kwargs["stage"], "retry")

    def test_ollama_reports_incompatible_daemon_without_network_retry(self):
        with (patch.object(setup_tool, "_ollama_alive", return_value="0.1"),
              patch.object(setup_tool, "ollama_models", return_value=[]),
              patch.object(setup_tool, "_pull_model_once",
                           side_effect=RuntimeError("pull model manifest: 412")) as pull):
            with self.assertRaisesRegex(RuntimeError, "Обновите Ollama"):
                setup_tool.pull_model("gemma4:e4b")
            pull.assert_called_once()

    @unittest.skipUnless(os.name == "nt", "Windows job restriction")
    def test_ollama_retries_access_denied_with_inherited_job(self):
        denied = PermissionError(13, "Access denied", None, 5)
        with (patch.object(setup_tool, "_ollama_alive", side_effect=[None, "0.40"]),
              patch.object(setup_tool, "ollama_executable", return_value="ollama.exe"),
              patch.object(setup_tool, "ollama_models", return_value=["gemma4:e4b"]),
              patch.object(setup_tool.subprocess, "Popen", side_effect=[denied, None]) as popen):
            setup_tool.pull_model("gemma4:e4b")
        self.assertEqual(popen.call_count, 2)
        self.assertNotEqual(popen.call_args_list[0].kwargs["creationflags"], popen.call_args.kwargs["creationflags"])

    @unittest.skipUnless(os.name == "nt", "Windows job restriction")
    def test_core_ollama_start_uses_same_access_denied_recovery(self):
        denied = PermissionError(13, "Access denied", None, 5)
        with (tempfile.TemporaryDirectory() as temp,
              patch.object(llm, "ROOT_DIR", temp),
              patch.object(llm, "_ollama_process", None),
              patch.object(llm, "_ollama_alive", side_effect=[False, True]),
              patch.object(setup_tool, "ollama_executable", return_value="ollama.exe"),
              patch.object(setup_tool.subprocess, "Popen", side_effect=[denied, SimpleNamespace()]) as popen):
            self.assertTrue(llm.ensure_ollama({"url": "http://127.0.0.1:12345/api/chat"}))
        self.assertEqual(popen.call_count, 2)
        self.assertEqual(popen.call_args.kwargs["env"]["OLLAMA_HOST"], "127.0.0.1:12345")
        self.assertNotEqual(popen.call_args_list[0].kwargs["creationflags"], popen.call_args.kwargs["creationflags"])

    def test_vosk_falls_back_and_reuses_only_verified_manual_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "vosk.zip"
            archive.write_bytes(b"partial")

            def download(component, url, destination, attempts):
                if url == "primary":
                    raise RuntimeError("offline")
                Path(destination).write_bytes(b"verified")

            with (patch.object(setup_tool, "VOSK_SHA256", hashlib.sha256(b"verified").hexdigest()),
                  patch.object(setup_tool, "download", side_effect=download) as fetch):
                setup_tool._vosk_archive("primary", str(archive))
                setup_tool._vosk_archive("primary", str(archive))
            self.assertEqual([call.args[1] for call in fetch.call_args_list], ["primary", setup_tool.VOSK_MIRROR])

    def test_incomplete_http_body_retries_the_component_download(self):
        with (patch.object(setup_tool, "_download_once", side_effect=[http.client.IncompleteRead(b"part"), None]) as fetch,
              patch.object(setup_tool.time, "sleep"), patch.object(setup_tool, "emit")):
            setup_tool.download("vosk", "https://example.org/vosk.zip", "vosk.zip", attempts=2)
        self.assertEqual(fetch.call_count, 2)

    def test_import_vosk_verifies_the_selected_file_and_leaves_it_in_place(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            selected = root / "Downloaded speech (1).zip"
            selected.write_bytes(b"wrong archive")
            good = root / "original.zip"
            names = ("am/final.mdl", "conf/model.conf", "graph/HCLr.fst", "graph/Gr.fst")
            with zipfile.ZipFile(good, "w") as archive:
                for name in names:
                    archive.writestr("vosk-model/" + name, b"fixture")
            checksum = hashlib.sha256(good.read_bytes()).hexdigest()
            models = root / "models"
            with (patch.object(setup_tool, "MODELS", str(models)),
                  patch.object(setup_tool, "DOWNLOADS", str(models / "_download")),
                  patch.object(setup_tool, "VOSK_SHA256", checksum), patch.object(setup_tool, "download") as download):
                with self.assertRaisesRegex(RuntimeError, "оригинальным архивом Vosk"):
                    setup_tool.import_vosk(selected)
                self.assertFalse((models / "vosk-ru").exists())
                self.assertEqual(selected.read_bytes(), b"wrong archive")
                selected.write_bytes(good.read_bytes())
                setup_tool.import_vosk(selected)
                self.assertTrue(setup_tool.model_complete(models / "vosk-ru", "vosk"))
                self.assertEqual(good.read_bytes(), selected.read_bytes())
                download.assert_not_called()

    def test_failed_microphone_open_can_reconnect_without_restarting_core(self):
        from shelter_core import main

        error = main.sd.PortAudioError("no audio device")
        capture = SimpleNamespace(stream=None, last_block=0)
        stop = SimpleNamespace(wait=lambda *_: False)
        statuses = []

        def connect(cap, config):
            statuses.append(main.WORKERS.get("microphone", {}).get("state"))
            if len(statuses) == 1:
                raise error
            cap.stream = object()
            stop.wait = lambda *_: True

        with (patch.object(main, "WORKERS", {}), patch.object(main, "start_capture", side_effect=connect),
              patch.object(main.bus, "publish") as publish):
            main.watch_capture(capture, {}, None, stop)
            self.assertEqual(statuses, [None, "error"])
            self.assertEqual(main.WORKERS["microphone"]["state"], "running")
            publish.assert_called_once()

    def test_incomplete_piper_stops_before_native_init(self):
        from shelter_core import voice

        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "models/piper/ruslan"
            (folder / "espeak-ng-data").mkdir(parents=True)
            (folder / "voice.onnx").write_bytes(b"not used")
            (folder / "tokens.txt").write_text("test", encoding="utf-8")
            with (patch.object(voice, "ROOT_DIR", temp), patch.object(voice, "_piper", None),
                  patch.dict("sys.modules", {"sherpa_onnx": None})):
                self.assertEqual(voice._available_piper(), [])
                with self.assertRaisesRegex(FileNotFoundError, "Неполный комплект"):
                    voice._piper_model("ruslan")

    def test_missing_custom_recording_is_not_downloaded_or_overwritten(self):
        voice = SimpleNamespace(CLONE_URL="")
        with patch.object(neural, "_python") as runtime:
            neural.boot({"tts": {"clone": {"reference": "missing-sample.wav"}}}, voice, lambda: None)
            self.assertEqual(neural.status(), {"phase": "error", "reason": "reference"})
            runtime.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "embedded runtime is Windows only")
    def test_missing_windows_runtime_is_repaired_before_launch(self):
        voice = SimpleNamespace(CLONE_URL="", clone_health=lambda _: {"error": "test exit"})
        child = SimpleNamespace(returncode=0, poll=lambda: 0)
        with tempfile.TemporaryDirectory() as temp, patch.object(neural, "ROOT", temp), \
                patch.object(neural, "_installer", None), patch.object(neural, "_python", side_effect=[None, "python", "python"]), \
                patch.object(neural, "_healthy", return_value=True), patch.object(neural, "_nvidia", return_value=True), \
                patch.object(neural, "loading", return_value=True), patch.object(neural, "start", return_value="http://voice") as start, \
                patch.object(neural.subprocess, "Popen", return_value=child) as install:
            neural.boot({"tts": {"clone": {"speaker": "test"}}}, voice, lambda: None)
            self.assertEqual(install.call_args.args[0][-2:], ["install", "clone-runtime"])
            start.assert_called_once()
            self.assertEqual(neural.status(), {"phase": "error", "reason": "model"})

    def test_custom_model_paths_are_not_replaced(self):
        config = {"wake": {"model_path": "my-vosk", "vad": {"model": "my-vad"}},
                  "asr": {"engine": "gigaam", "model": "my-gigaam"}}
        self.assertEqual(startup_assets.needed(config), [])

    def test_recognition_starts_after_repair_and_optional_failures_do_not_prevent_it(self):
        calls = []

        def installer(component):
            calls.append(component)
            if component == "kws":
                raise OSError("offline")

        with patch.object(startup_assets, "needed", return_value=["vosk", "kws"]), \
                patch.object(startup_assets.setup_tool, "install", side_effect=installer):
            startup_assets.listen(lambda *_: calls.append("listening"), None, {}, None, threading.Event(), calls.append)
        self.assertEqual(calls, ["repairing", "vosk", "repairing", "kws", "running", "listening"])


class MediaTests(unittest.TestCase):
    def test_only_the_browser_session_gets_next_and_change_is_observed(self):
        previous = {"source": "Firefox", "title": "Серия 1", "next_enabled": True}
        after = {**previous, "title": "Серия 2"}
        with patch.object(media, "_browser_session", side_effect=[previous, after]), \
                patch.object(media, "control", return_value=True) as control:
            self.assertEqual(media.next_episode()[0], "done")
            control.assert_called_once_with("next", source="Firefox")

    def test_no_blind_next_on_absent_or_unsupported_player(self):
        with patch.object(media, "control") as control:
            for session in (None, {"source": "Firefox", "next_enabled": False}):
                with patch.object(media, "_browser_session", return_value=session):
                    self.assertEqual(media.next_episode()[0], "fail")
            control.assert_not_called()
        self.assertFalse(browser_episode.matches("следующий трек"))
        self.assertTrue(browser_episode.matches("перейди на следующий эпизод"))
