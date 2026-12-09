import base64
import http.client
import json
import queue
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from shelter_core import companion, companion_devices, companion_files, media


class PhoneDashboardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for obj, attr, value in ((companion, "ROOT", str(self.root)),
                                 (companion, "_token", lambda: "old-shared-key"),
                                 (companion_devices, "STORE", str(self.root / "devices.json"))):
            p = patch.object(obj, attr, value)
            p.start()
            self.addCleanup(p.stop)
        self.server = companion.CompanionServer(
            {"companion": {"enabled": True, "port": 0, "files_enabled": False}}, queue.Queue())
        self.server.start()
        self.addCleanup(self.server.stop)
        pair = companion_devices.pairing_code()
        code, result = self.request("POST", "/api/pair", {"code": pair["code"], "name": "QA phone"})
        self.assertEqual(code, 200)
        self.device, self.token = result["device"], result["token"]

    def request(self, method, path, body=None, token=None, raw=None, headers=None, binary=False):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server.server_address[1], timeout=5)
        try:
            request_headers = {"Authorization": "Bearer " + token} if token else {}
            request_headers.update(headers or {})
            if body is not None:
                request_headers["Content-Type"] = "application/json"
                raw = json.dumps(body).encode()
            connection.request(method, path, body=raw, headers=request_headers)
            response = connection.getresponse()
            data = response.read()
            return response.status, data if binary else json.loads(data)
        finally:
            connection.close()

    def test_explicit_pairing_and_files_toggle_are_enforced(self):
        self.assertEqual(self.request("GET", "/api/desk")[0], 401)
        self.assertEqual(self.request("GET", "/api/desk", token="old-shared-key")[0], 403)
        self.assertEqual(self.request("GET", "/api/files", token=self.token)[0], 403)
        self.server.config["companion"]["files_enabled"] = True
        self.assertIn("phone_files", self.request("GET", "/api/capabilities", token=self.token)[1]["features"])
        self.assertEqual(self.request("GET", "/api/files", token=self.token), (200, {"files": [], "max_bytes": companion_files.MAX_BYTES}))
        companion_devices.revoke(self.device)
        self.assertEqual(self.request("GET", "/api/files", token=self.token)[0], 401)

    def test_download_only_lists_outbox_and_invalidates_changed_files(self):
        self.server.config["companion"]["files_enabled"] = True
        shared = self.root / "data" / "phone-files"
        folder = companion_files.folder(shared, "outbox")
        test_file = folder / "test.bin"
        test_file.write_bytes(b"download fixture")
        (folder.parent / "private.txt").write_text("private")
        _, info = self.request("GET", "/api/files", token=self.token)
        self.assertEqual([x["name"] for x in info["files"]], ["test.bin"])
        path = "/api/files/download?id=" + info["files"][0]["id"]
        self.assertEqual(self.request("GET", path, token=self.token, binary=True), (200, b"download fixture"))
        test_file.write_bytes(b"changed")
        self.assertEqual(self.request("GET", path, token=self.token)[0], 404)

    def test_upload_preserves_original_and_uses_inbox(self):
        self.server.config["companion"]["files_enabled"] = True
        headers = {"X-Shelter-Filename": base64.urlsafe_b64encode("отчёт.txt".encode()).decode()}
        url = "/api/files/upload"
        self.assertEqual(self.request("POST", url, token=self.token, raw=b"one", headers=headers)[0], 201)
        self.assertEqual(self.request("POST", url, token=self.token, raw=b"two", headers=headers)[0], 400)
        inbox = self.root / "data" / "phone-files" / "inbox"
        self.assertEqual((inbox / "отчёт.txt").read_bytes(), b"one")
        self.assertEqual([f.name for f in inbox.iterdir()], ["отчёт.txt"])

    def test_media_targets_only_current_player_and_deduplicates(self):
        with patch.object(media, "now_playing", return_value={"source": "fixture"}), patch.object(media, "control", return_value=True) as call:
            def action(source, ident):
                return self.request("POST", "/api/desk", {"action": "pause", "source": source, "request_id": ident}, token=self.token)
            self.assertFalse(action("different", "1")[1]["ok"])
            self.assertTrue(action("fixture", "2")[1]["ok"])
            self.assertTrue(action("fixture", "2")[1]["repeated"])
            call.assert_called_once_with("pause", "fixture")

    def test_filename_validation_and_incomplete_upload(self):
        from io import BytesIO
        for name in (".", "..", "aux.txt", "a/b", "b\\c", "a:b", "name."):
            with self.subTest(name=name), self.assertRaises(ValueError):
                companion_files.filename(name)
        with self.assertRaises(ValueError):
            companion_files.receive(self.root, "partial.txt", 5, BytesIO(b"no"))
        self.assertEqual(list((self.root / "inbox").iterdir()), [])
