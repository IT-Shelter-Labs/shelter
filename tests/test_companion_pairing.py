import ipaddress
import queue
import socket
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from shelter_core import companion, companion_devices as devices, companion_pairing as qr


class CompanionPairingTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(devices, "STORE", str(Path(folder) / "devices.json")))
        self.enterContext(patch.object(devices, "_codes", {}))

    def test_https_endpoint_must_be_a_clean_base(self):
        self.assertEqual(qr.https_base("https://jarvis.example.test:8443/"), "https://jarvis.example.test:8443")
        for value in ("http://192.168.1.3", "https://localhost", "https://host.test:0", "https://127.0.0.1",
                      "https://host.test/a", "https://secret@host.test", "https://host.test?", "https://host.test#x",
                      "https://host.test\\@elsewhere.test", "https://host.test\n"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                qr.https_base(value)

    def test_lan_candidates_are_live_private_ipv4_bound_to_actual_listener(self):
        def row(addr, netmask="255.255.255.0"):
            return SimpleNamespace(family=socket.AF_INET, address=addr, netmask=netmask)
        addrs = {"Ethernet": [row("192.168.1.9"), row("169.254.2.9"), row("8.8.8.8")],
                 "down": [row("10.0.0.21")], "Virtual": [row("172.29.2.1")],
                 "tun0": [row("172.19.0.1")], "VPN": [row("10.0.0.2", "255.255.255.255")], "Loopback": [row("127.0.0.1")]}
        stats = {name: SimpleNamespace(isup=name != "down") for name in addrs}
        listener = SimpleNamespace(server_address=("0.0.0.0", 8712), socket=object())
        with patch("psutil.net_if_addrs", return_value=addrs), patch("psutil.net_if_stats", return_value=stats):
            addresses = qr.lan_endpoints(listener)
            self.assertEqual(addresses[0], {"endpoint": "http://192.168.1.9:8712", "adapter": "Ethernet"})
            self.assertEqual(len(addresses), 3)
            listener.server_address = ("127.0.0.1", 8712)
            self.assertFalse(qr.lan_endpoints(listener))
            listener.server_address = ("192.168.1.9", 8712)
            self.assertEqual(len(qr.lan_endpoints(listener)), 1)

    def test_no_code_when_listener_cannot_be_reached_by_phone(self):
        with patch.object(qr, "lan_endpoints", return_value=[]):
            for host, reason in [("127.0.0.1", "loopback"), ("0.0.0.0", "no-lan")]:
                service = SimpleNamespace(server=SimpleNamespace(server_address=(host, 8765)), enabled=True)
                self.assertEqual(qr.offer(service), {"endpoints": [], "reason": reason})
                self.assertEqual(devices._codes, {})

    def test_qr_contract_expiry_and_manual_code_share_one_redemption(self):
        listener = SimpleNamespace(server=object(), enabled=True)
        choices = [{"endpoint": "http://192.168.1.9:8765", "adapter": "Wi-Fi"}]
        with patch.object(qr, "lan_endpoints", return_value=choices), patch.object(qr.telegram_qr, "available", return_value=True), patch.object(qr.telegram_qr, "image", side_effect=lambda uri: uri):
            offer = qr.offer(listener, "https://jarvis.example.test")
        result = offer["endpoints"][0]
        uri = urlsplit(result["qrImage"])
        self.assertEqual((uri.scheme, uri.netloc, uri.path), ("shelter", "pair", ""))
        self.assertEqual(parse_qs(uri.query), {"v": ["1"], "endpoint": [result["endpoint"]], "code": [offer["code"]]})
        self.assertRegex(offer["code"], r"^\d{6}$")
        with self.assertRaises(ValueError):
            devices.pair_chat(offer["code"], 10, "Telegram")
        _, key = devices.pair(offer["code"], "Synthetic Android")
        self.assertTrue(devices.verify(key))
        with self.assertRaises(ValueError):
            devices.pair(offer["code"], "Used")

        with patch.object(devices.time, "time", return_value=12345):
            expired = devices.pairing_code(kind="phone")["code"]
        with patch.object(devices.time, "time", return_value=12345 + devices.CODE_TTL), self.assertRaises(ValueError):
            devices.pair(expired, "Expired")

    def test_missing_generator_keeps_manual_pairing_and_local_qr_is_png(self):
        with patch.object(qr, "lan_endpoints", return_value=[{"endpoint": "http://192.168.1.9:8765", "adapter": "Wi-Fi"}]):
            service = SimpleNamespace(server=object(), enabled=True)
            with patch.object(qr.telegram_qr, "available", return_value=False):
                self.assertEqual(qr.offer(service)["endpoints"][0]["qrImage"], "")
            offer = qr.offer(service)
        self.assertTrue(offer["endpoints"][0]["qrImage"].startswith("data:image/png;base64,iVBOR"))

    def test_disabled_listener_reports_error_without_issuing_code(self):
        for enabled in (False, True):
            with self.assertRaises(ValueError):
                qr.offer(SimpleNamespace(server=None, enabled=enabled))
        self.assertEqual(devices._codes, {})

    def test_refresh_invalidates_previous_display_even_if_random_draw_repeats(self):
        with patch.object(devices.secrets, "randbelow", side_effect=[123456, 123456, 654321]):
            old = devices.pairing_code(kind="phone")["code"]
            new = devices.pairing_code(kind="phone")["code"]
        self.assertNotEqual(old, new)
        with self.assertRaises(ValueError):
            devices.pair(old, "Old QR")
        self.assertTrue(devices.pair(new, "New QR")[1])

