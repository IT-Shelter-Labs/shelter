import io
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from tools import apply_linux_update as update
from shelter_core import main


class InstallUpdateTests(unittest.TestCase):
    def test_legacy_yaml_and_json_layer_over_release_defaults(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            public = root / "config.public.yaml"
            config = root / "config.yaml"
            settings = root / "settings.json"
            public.write_text(
                "audio:\n  sample_rate: 16000\nwake:\n  words: [jarvis]\n"
                "tts:\n  engine: clone\n  piper:\n    speed: 1.0\nui:\n  language: ru\n",
                encoding="utf8",
            )
            config.write_text("tts:\n  engine: files\nui:\n  language: en\n", encoding="utf8")
            settings.write_text('{"onboarded":true,"tts":{"piper":{"voice":"irina"}}}', encoding="utf8")
            with patch.multiple(main, ROOT_DIR=str(root), CONFIG_PATH=str(config), SETTINGS_PATH=str(settings)):
                result = main.load_config(str(config))
            self.assertTrue(result["onboarded"])
            self.assertEqual(result["tts"]["engine"], "files")
            self.assertEqual(result["tts"]["piper"], {"speed": 1.0, "voice": "irina"})
            self.assertEqual(result["ui"]["language"], "en")

    def archive(self, path, files):
        with tarfile.open(path, "w:gz") as package:
            for filename, content in files.items():
                payload = content.encode()
                item = tarfile.TarInfo("Shelter-0.1.1/" + filename)
                item.size = len(payload)
                package.addfile(item, io.BytesIO(payload))

    def installation(self, directory):
        root = directory / "installed"
        root.mkdir()
        existing = {
            "shelter": "launcher", "shelter-desktop": "old binary",
            "config.yaml": "custom config", "data/settings.json": "private settings",
            "data/personas/user/voice.wav": "custom voice", "data/assistant.db": "memory and conversations",
            "models/voice": "downloaded voices", ".venv/bin/python": "python",
            "config.public.yaml": "old defaults", "update-policy": "on",
        }
        for name, content in existing.items():
            file = root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(content, encoding="utf8")
        return root, existing

    def test_applies_package_without_overwriting_profile_or_components(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            root, existing = self.installation(directory)
            archive = directory / "shelter.tar.gz"
            files = {name: "new:" + name for name in update.REQUIRED}
            files["config.yaml"] = "unexpected config"
            files["data/settings.json"] = "unexpected data"
            files["models/voice"] = "unexpected model"
            self.archive(archive, files)
            update.apply_archive(root, archive, "0.1.1")
            for name, content in existing.items():
                expected = files[name] if name in update.REQUIRED else content
                self.assertEqual((root / name).read_text(encoding="utf8"), expected, name)
            self.assertFalse(list(root.glob(".shelter-install-*")))

    def test_bad_archive_and_interrupted_replace_leave_the_installed_version(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            root, existing = self.installation(directory)
            archive = directory / "shelter.tar.gz"
            files = {name: "new:" + name for name in update.REQUIRED}
            self.archive(archive, {**files, "../../outside": "unexpected"})
            with self.assertRaises(ValueError):
                update.apply_archive(root, archive, "0.1.1")
            self.assertFalse((directory / "outside").exists())
            self.archive(archive, files)
            real_replace = os.replace

            def fail_on_executable(source, destination):
                if "files" in Path(source).parts and Path(destination).name == "shelter-desktop":
                    raise OSError("injected write failure")
                real_replace(source, destination)

            with patch.object(update.os, "replace", side_effect=fail_on_executable):
                with self.assertRaisesRegex(OSError, "injected"):
                    update.apply_archive(root, archive, "0.1.1")
            for name, content in existing.items():
                self.assertEqual((root / name).read_text(encoding="utf8"), content, name)
            self.assertFalse((root / "shelter_core/main.py").exists())
