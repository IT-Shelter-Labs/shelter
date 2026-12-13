import io
import json
import os
import unittest
import urllib.error
from unittest.mock import patch

from shelter_core import agent_runtime, llm, llm_connections as connections, tasks


class ProviderStreams(unittest.TestCase):
    def request(self, provider, raw, **options):
        cfg = dict(provider=provider, model="test", api_key="fixture", **options)
        response = io.BytesIO(raw)
        with patch.object(llm, "_open", return_value=response):
            return list(llm._provider(cfg)([{"role": "user", "content": "test"}], cfg, 1))

    def test_openai_ignores_keepalive_usage_and_stops_at_done(self):
        raw = (b': ping\n\ndata: {"choices":[]}\n\n'
               b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n'
               b'data: [DONE]\n\ndata: {"error":"late"}\n')
        with tasks.scope(tasks.Token()) as token:
            self.assertEqual(self.request("openai", raw), ["ok"])
            self.assertFalse(token._closers)

    def test_wrong_format_or_empty_generation_cannot_succeed_silently(self):
        for provider, raw in [("ollama", b'{"done":true}\n'), ("openai", b"data: [DONE]\n"),
                              ("anthropic", b'data: {"type":"message_stop"}\n')]:
            with self.subTest(provider=provider), self.assertRaisesRegex(RuntimeError, "не вернула текст"):
                self.request(provider, raw)

    def test_stream_and_native_errors_never_echo_response_body(self):
        error = json.dumps({"error": {"code": "429", "message": "private"}}).encode()
        for provider in ("openai", "anthropic", "ollama"):
            with self.subTest(provider=provider), self.assertRaisesRegex(RuntimeError, "лимит") as caught:
                self.request(provider, error if provider == "ollama" else b"data: " + error)
            self.assertNotIn("private", str(caught.exception))
        with patch.object(llm, "_open", return_value=io.BytesIO(error)):
            with self.assertRaisesRegex(RuntimeError, "лимит") as caught:
                agent_runtime.turn([{"role":"user","content":"test"}], [], {"model":"test"}, 1)
            self.assertNotIn("private", str(caught.exception))

    def test_legacy_v1_on_ollama_port_uses_the_same_protocol_everywhere(self):
        cfg = {"provider": "local", "url": "http://localhost:11434/v1"}
        self.assertIs(llm._provider(cfg), llm._stream_openai)
        self.assertTrue(connections.endpoint(cfg).endswith("/v1/chat/completions"))
        self.assertEqual(connections.endpoint({"provider":"lmstudio"}), "http://127.0.0.1:1234/v1/chat/completions")

    def test_unrelated_anthropic_host_never_inherits_environment_key(self):
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "private"}), patch.object(llm, "_open") as http:
            cfg = {"provider": "anthropic", "url": "https://custom.example/v1"}
            with self.assertRaises(RuntimeError):
                list(llm._stream_anthropic([], cfg, 1))
            http.assert_not_called()

    def test_model_catalog_rejects_an_error_in_http_200(self):
        for body in (b'{"error":{"message":"private"}}', b'[]', b'{"data":null}'):
            with patch.object(connections, "open_request", return_value=io.BytesIO(body)):
                result = connections.probe({"provider":"openai","url":"https://example.test"})
                self.assertFalse(result["ok"])
                self.assertNotIn("private", str(result))

    def test_authentication_failure_gives_actionable_hint_without_private_text(self):
        error = urllib.error.HTTPError("https://example.test", 401, "private", {}, None)
        with patch.object(llm, "_open", side_effect=error):
            result = list(llm.respond("Привет", {"llm":{"provider":"openai","model":"test"}}))
        self.assertEqual(result[0][0], "error")
        self.assertIn("ключ API", result[0][1])
        self.assertNotIn("private", result[0][1])
