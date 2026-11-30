"""External conversations use scoped context and require consent for personal sends."""
import asyncio
import base64
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from shelter_core import channel_conversation, discord_node, discord_voice, telegram_account, telegram_drafts, telegram_qr, tasks


class TelegramDraftTests(unittest.TestCase):
    def setUp(self):
        inventory = [
            {"id": "1", "name": "Саша Котов", "username": "kotov", "access": 41},
            {"id": "2", "name": "Саша Петров", "username": "petrov", "access": 42},
        ]
        for mocked in (patch.object(telegram_drafts, "_draft", None),
                       patch.object(telegram_drafts, "_inflight", False),
                       patch.object(telegram_drafts.telegram_account, "contacts", return_value=(21, inventory))):
            mocked.start()
            self.addCleanup(mocked.stop)

    def test_ambiguous_name_is_reviewed_and_only_approved_contact_is_sent(self):
        request = telegram_drafts.intent("Напиши в Телеграме Саше, что я скоро буду")
        with (patch.object(channel_conversation, "text", return_value="Привет! Скоро буду.") as compose,
              patch.object(telegram_drafts.telegram_account, "send") as send):
            telegram_drafts.prepare({}, request)
            compose.assert_called_once()
            self.assertEqual(compose.call_args.args[2], "я скоро буду")
            draft = telegram_drafts.snapshot()["draft"]
            self.assertEqual([contact["id"] for contact in draft["contacts"]], ["1", "2"])
            self.assertNotIn("access", draft["contacts"][0])
            send.assert_not_called()
            with self.assertRaises(ValueError):
                telegram_drafts.confirm({"op": "send", "id": draft["id"], "recipient": "3", "text": "Чужой контакт"})
            result = telegram_drafts.confirm({"op": "send", "id": draft["id"], "recipient": "2", "text": "Буду позже."})
            self.assertTrue(result["ok"])
            self.assertEqual(send.call_args.args[:3], (21, {"id": "2", "name": "Саша Петров",
                                                         "username": "petrov", "access": 42}, "Буду позже."))
            with self.assertRaises(ValueError):
                telegram_drafts.confirm({"op": "send", "id": draft["id"], "recipient": "2", "text": "Ещё раз."})
            send.assert_called_once()

    def test_retry_reuses_the_same_nonce_and_signed_preview(self):
        request = telegram_drafts.intent("Отправь в Телеграме @petrov сообщение: Telegram уже открыт")
        with (patch.object(channel_conversation, "text") as compose,
              patch.object(telegram_drafts.telegram_account, "send", side_effect=[TimeoutError(), None]) as send):
            telegram_drafts.prepare({}, request)
            compose.assert_not_called()
            draft = telegram_drafts.snapshot()["draft"]
            self.assertEqual(draft["text"], "Telegram уже открыт")
            payload = {"op": "send", "id": draft["id"], "recipient": "2", "text": draft["text"]}
            with self.assertRaises(TimeoutError):
                telegram_drafts.confirm(payload)
            self.assertTrue(telegram_drafts.snapshot()["draft"]["locked"])
            with self.assertRaises(ValueError):
                telegram_drafts.confirm({**payload, "text": "Изменённый текст"})
            telegram_drafts.confirm(payload)
            self.assertEqual(send.call_args_list[0], send.call_args_list[1])

    def test_first_definite_rejection_leaves_the_preview_editable(self):
        request = telegram_drafts.intent("Напиши в Телеграме @petrov сообщение: Проверка")
        telegram_drafts.prepare({}, request)
        draft = telegram_drafts.snapshot()["draft"]
        payload = {"op": "send", "id": draft["id"], "recipient": "2", "text": "Согласованный текст"}
        refused = telegram_account.SendRejected("Telegram отклонил отправку.")
        with patch.object(telegram_account, "send", side_effect=[refused, None]) as send:
            with self.assertRaises(telegram_account.SendRejected):
                telegram_drafts.confirm(payload)
            draft = telegram_drafts.snapshot()["draft"]
            self.assertFalse(draft["locked"])
            self.assertEqual(draft["text"], "Согласованный текст")
            telegram_drafts.confirm({**payload, "text": "Исправленный текст"})
            self.assertEqual(send.call_args.args[2], "Исправленный текст")
            self.assertNotEqual(send.call_args_list[0].args[-1], send.call_args_list[1].args[-1])

    def test_refusal_on_retry_does_not_unlock_an_uncertain_first_send(self):
        request = telegram_drafts.intent("Напиши в Телеграме @petrov сообщение: Проверка")
        telegram_drafts.prepare({}, request)
        draft = telegram_drafts.snapshot()["draft"]
        payload = {"op": "send", "id": draft["id"], "recipient": "2", "text": draft["text"]}
        refused = telegram_account.SendRejected("Telegram отклонил отправку.")
        with patch.object(telegram_account, "send", side_effect=[TimeoutError(), refused, None]) as send:
            with self.assertRaises(TimeoutError):
                telegram_drafts.confirm(payload)
            with self.assertRaises(telegram_account.SendRejected):
                telegram_drafts.confirm(payload)
            self.assertTrue(telegram_drafts.snapshot()["draft"]["locked"])
            telegram_drafts.confirm(payload)
            self.assertTrue(all(call == send.call_args_list[0] for call in send.call_args_list))

    def test_telegram_as_destination_and_as_part_of_the_message(self):
        self.assertIsNone(telegram_drafts.intent("Напиши сообщение: Я уже в Телеграме"))
        self.assertIsNone(telegram_drafts.intent("Напиши текст про Telegram"))
        self.assertIsNone(telegram_drafts.intent("Попроси Сашу прислать ссылку"))
        self.assertEqual(telegram_drafts.intent("Напиши Саше «Привет, я уже в Telegram» через Telegram"),
                         telegram_drafts.Request("Саше", "Привет, я уже в Telegram", True))
        self.assertEqual(telegram_drafts.intent("Напиши в Телеграме Саше сообщение: Я уже в Телеграме"),
                         telegram_drafts.Request("Саше", "Я уже в Телеграме", True))
        self.assertEqual(telegram_drafts.intent("Напиши контакту Саше сообщение буду позже в телеграмме"),
                         telegram_drafts.Request("Саше", "буду позже"))

    def test_natural_telegram_requests_keep_the_intent_and_find_the_full_contact(self):
        for phrase, instruction in (
            ("поздравь сашу петрова с днем рождения в телеграме", "Поздравь собеседника с днем рождения"),
            ("попроси сашу петрова в личку в телеграме прислать ссылку", "Попроси собеседника прислать ссылку"),
            ("поблагодари сашу петрова за помощь в телеграме", "Поблагодари собеседника за помощь"),
            ("пожелай саше петрову удачи в телеграме", "Пожелай собеседнику удачи"),
            ("поприветствуй сашу петрова в телеграме", "Поприветствуй собеседника"),
        ):
            with (
                self.subTest(phrase=phrase),
                patch.object(channel_conversation, "text", return_value="Черновик.") as compose,
                patch.object(telegram_drafts.telegram_account, "send") as send,
            ):
                telegram_drafts.prepare({}, telegram_drafts.intent(phrase))
                compose.assert_called_once()
                self.assertEqual(compose.call_args.args[2], instruction)
                draft = telegram_drafts.snapshot()["draft"]
                self.assertEqual([item["id"] for item in draft["contacts"]], ["2"])
                send.assert_not_called()
                telegram_drafts.confirm({"op": "discard", "id": draft["id"]})

    def test_unmatched_quoted_contact_never_falls_back_to_a_different_person(self):
        request = telegram_drafts.intent("Поздравь «Сашу Иванова» в Telegram")
        with patch.object(channel_conversation, "text") as compose:
            with self.assertRaisesRegex(ValueError, "Контакт не найден"):
                telegram_drafts.prepare({}, request)
            compose.assert_not_called()

    def test_unpunctuated_voice_uses_longest_contact_name(self):
        request = telegram_drafts.intent("напиши саше петрову привет буду через десять минут в телеграме")
        with patch.object(channel_conversation, "text", return_value="Привет! Буду через десять минут.") as compose:
            telegram_drafts.prepare({}, request)
            self.assertEqual(compose.call_args.args[2], "привет буду через десять минут")
            self.assertEqual([c["id"] for c in telegram_drafts.snapshot()["draft"]["contacts"]], ["2"])

        with patch.object(channel_conversation, "text") as compose:
            draft = telegram_drafts.snapshot()["draft"]
            telegram_drafts.confirm({"op": "discard", "id": draft["id"]})
            request = telegram_drafts.intent("напиши в телеграме саше петрову")
            with self.assertRaisesRegex(ValueError, "Назовите контакт и сообщение"):
                telegram_drafts.prepare({}, request)
            compose.assert_not_called()

    def test_new_voice_request_does_not_replace_a_draft_under_review(self):
        request = telegram_drafts.intent("Напиши в Телеграме @petrov сообщение: Действующий черновик")
        telegram_drafts.prepare({}, request)
        current = telegram_drafts.snapshot()
        with self.assertRaisesRegex(ValueError, "Уже открыт черновик"):
            telegram_drafts.prepare({}, telegram_drafts.intent("Поприветствуй Сашу в Телеграме"))
        self.assertEqual(telegram_drafts.snapshot(), current)

    def test_voice_confirmation_sends_only_the_armed_preview_once(self):
        request = telegram_drafts.intent("Напиши в Телеграме @petrov сообщение: Первый вариант")
        telegram_drafts.prepare({}, request)
        draft_id = telegram_drafts.snapshot()["draft"]["id"]
        payload = {"op": "arm-voice", "id": draft_id, "recipient": "2", "text": "Проверенный вариант"}
        armed = telegram_drafts.voice_review(payload)["draft"]
        ticket = telegram_drafts.voice_ticket()
        self.assertTrue(armed["voiceArmed"])
        self.assertTrue(telegram_drafts.matches_voice("Отправь черновик!"))
        self.assertFalse(telegram_drafts.matches_voice("Не отправь черновик"))
        self.assertFalse(telegram_drafts.matches_voice("Отправь черновик 123"))
        self.assertFalse(telegram_drafts.matches_voice("Отправь черновик", "нет отправь черновик"))
        with patch.object(telegram_drafts.telegram_account, "send") as send:
            telegram_drafts.confirm({"recipient": "1", "text": "Другой текст"}, ticket=ticket)
            self.assertEqual(send.call_args.args[1]["id"], "2")
            self.assertEqual(send.call_args.args[2], "Проверенный вариант")
            with self.assertRaises(ValueError):
                telegram_drafts.confirm({}, ticket=ticket)
            send.assert_called_once()

    def test_disarming_or_expiring_prevents_a_queued_voice_send(self):
        request = telegram_drafts.intent("Напиши в Телеграме @petrov сообщение: Проверка")
        telegram_drafts.prepare({}, request)
        draft_id = telegram_drafts.snapshot()["draft"]["id"]
        payload = {"op": "arm-voice", "id": draft_id, "recipient": "2", "text": "Проверка"}
        with patch.object(telegram_drafts.telegram_account, "send") as send:
            telegram_drafts.voice_review(payload)
            first_ticket = telegram_drafts.voice_ticket()
            telegram_drafts.stop_voice_review()
            telegram_drafts.voice_review(payload)
            telegram_drafts.stop_voice_review(first_ticket)
            self.assertTrue(telegram_drafts.snapshot()["draft"]["voiceArmed"])
            with self.assertRaisesRegex(ValueError, "истекло"):
                telegram_drafts.confirm({}, ticket=first_ticket)
            last_ticket = telegram_drafts.voice_ticket()
            from time import monotonic
            with patch.object(telegram_drafts.time, "monotonic", return_value=monotonic() + telegram_drafts.VOICE_TTL + 1):
                with self.assertRaisesRegex(ValueError, "истекло"):
                    telegram_drafts.confirm({}, ticket=last_ticket)
                self.assertFalse(telegram_drafts.snapshot()["draft"]["voiceArmed"])
            send.assert_not_called()


class ChannelSetupTests(unittest.TestCase):
    def test_telegram_qr_waits_before_display_and_recovers_when_the_token_expires(self):
        clock = SimpleNamespace(time=lambda: 0)
        shown = []
        listening = []

        class Code:
            def __init__(self, url):
                self.url = url
                self.expires = SimpleNamespace(timestamp=lambda: 10)

            async def wait(self):
                listening.append(self.url)
                await asyncio.sleep(0)
                if self.url == "expired":
                    clock.time = lambda: 11
                    raise TimeoutError()
                return "authorized"

        class Client:
            async def connect(self):
                pass

            async def qr_login(self):
                if listening:
                    clock.time = lambda: 0
                return Code("replacement" if listening else "expired")

        def publish(image, expires):
            if image:
                self.assertEqual(listening[-1], image)
            shown.append((image, expires))

        with patch.object(telegram_qr, "time", clock), patch.object(telegram_qr, "image", side_effect=lambda url: url):
            self.assertEqual(asyncio.run(telegram_qr.wait_for_approval(Client(), publish)), "authorized")
        self.assertEqual(shown, [("expired", 10), ("", 0), ("replacement", 10)])

    def test_discord_child_uses_system_proxy_without_overwriting_explicit_settings(self):
        with (patch.dict(os.environ, {"HTTPS_PROXY": "http://127.0.0.1:7877", "UNRELATED_PRIVATE_SETTING": "private"}, clear=True),
              patch.object(discord_voice.urllib.request, "getproxies", return_value={
                  "http": "http://127.0.0.1:7890", "https": "http://127.0.0.1:7890", "no": "localhost",
              }), patch.object(discord_voice.subprocess, "Popen") as spawn):
            discord_voice.Bridge()._start(["node", "bridge.mjs"], protocol=True)
        env = spawn.call_args.kwargs["env"]
        self.assertEqual(env, {"HTTPS_PROXY": "http://127.0.0.1:7877", "HTTP_PROXY": "http://127.0.0.1:7890", "NO_PROXY": "localhost"})

    def test_only_an_unreadable_telegram_session_can_be_reset_locally(self):
        with tempfile.TemporaryDirectory() as directory:
            session = Path(directory) / "session.json"
            with patch.object(telegram_account, "SESSION", session):
                session.write_text('""', encoding="utf-8")
                self.assertEqual(telegram_account.status()["phase"], "unreadable")
                self.assertEqual(telegram_account.reset_unreadable()["phase"], "disconnected")
                self.assertFalse(session.exists())
                known = {"api_id": 1, "api_hash": "test", "id": 22, "account": "test", "session": "A"}
                with patch.object(telegram_account, "_read", return_value=known):
                    with self.assertRaises(ValueError):
                        telegram_account.reset_unreadable()
                self.assertNotEqual(telegram_account._session_reference(known),
                                    telegram_account._session_reference({**known, "session": "B"}))

    def test_incorrect_node_archive_never_reaches_extraction(self):
        from shelter_core import setup_tool

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(discord_node, "RUNTIMES", Path(directory)),
            patch.object(discord_node, "node_info", return_value=(None, "22")),
            patch.object(discord_node, "distribution", return_value=("win-x64.zip", "0" * 64)),
            patch.object(discord_node, "_unpack") as extract,
        ):
            def download(component, url, path, attempts):
                Path(path).write_bytes(b"incomplete")
            with patch.object(setup_tool, "download", side_effect=download):
                with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                    discord_node.ensure_npm()
            extract.assert_not_called()


class DiscordConversationTests(unittest.TestCase):
    def test_same_channel_retains_short_context_until_persona_changes(self):
        session = channel_conversation.Conversation()
        with patch.object(channel_conversation, "_pieces", side_effect=lambda *a: iter(["Привет."])) as generate:
            config = {"persona": {"id": "jarvis", "name": "Джарвис"}}
            profile, answer = session.reply(config, "Алло?")
            session.remember(profile, "Алло?", next(answer)[1])
            answer.close()
            session.reply(config, "Ты здесь?")
            self.assertEqual(generate.call_args.args[3][0]["content"], "Алло?")
            session.reply(config, "Слышно?")
            self.assertEqual(len(generate.call_args.args[3]), 2)
            session.reply({"persona": {"id": "pippa", "name": "Пиппа"}}, "Привет!")
            self.assertEqual(generate.call_args.args[3], [])
            self.assertIn("Пиппа", generate.call_args.args[1])

    def test_voice_turn_decodes_to_recognizer_and_returns_stereo_pcm(self):
        from shelter_core import asr, voice

        adapter = discord_voice.Bridge()
        child = SimpleNamespace()
        token = adapter.turn = tasks.Token()
        adapter.process = child
        utterance = base64.b64encode(np.zeros(48000 * 2, dtype="<i2")).decode()
        with (patch.object(asr, "transcribe_recording", return_value="Привет.") as transcribe,
              patch.object(voice, "synthesize_chunks", return_value=(chunk for chunk in [(22050, np.ones(22050, dtype=np.int16))])) as synthesize,
              patch.object(adapter, "_write") as write):
            conversation = SimpleNamespace(reply=lambda config, text: ("profile", (("text", "Слушаю.") for _ in range(1))))
            adapter._reply(child, {}, conversation, token, 2, utterance)
            self.assertEqual(len(transcribe.call_args.args[0]), 16000)
            synthesize.assert_called_once_with("Слушаю.", cache=False)
            packet = write.call_args_list[0].args[1]
            self.assertEqual(packet["op"], "play-chunk")
            self.assertEqual(write.call_args.args[1], {"op": "play-end", "turn": 2})
            self.assertEqual(packet["turn"], 2)
            self.assertEqual(len(base64.b64decode(packet["pcm"])), 48000 * 4)
            self.assertEqual(adapter.pending_reply[:3], ("profile", "Привет.", "Слушаю."))
        self.assertIsNone(adapter.turn)
        self.assertEqual(set(adapter.pending_reply[3]), {"recognition", "model", "speech", "firstAudio"})
        self.assertIsNone(adapter.status()["timings"])

    def test_interrupt_cancels_only_the_reply_shown_to_the_user(self):
        adapter = discord_voice.Bridge()
        adapter.process = SimpleNamespace()
        adapter.phase = "thinking"
        adapter.current_turn = "new"
        pending = adapter.turn = tasks.Token()
        with patch.object(adapter, "_write") as write:
            adapter.interrupt("previous")
            self.assertFalse(pending.is_set())
            write.assert_not_called()
            adapter.interrupt("new")
            write.assert_called_once_with(adapter.process, {"op": "interrupt", "turn": "new"})
        self.assertTrue(pending.is_set())
        self.assertEqual(adapter.phase, "listening")
        self.assertIsNone(adapter.current_turn)

    def test_persona_change_drops_unsent_audio_and_resets_channel_history(self):
        adapter = discord_voice.Bridge()
        adapter.process = child = SimpleNamespace()
        adapter.current_turn = "old"
        adapter.phase = "speaking"
        adapter.conversation.remember("old-profile", "Привет", "Первый ответ.")
        adapter.pending_reply = ("old-profile", "Ещё вопрос", "Старый голос.", {})
        token = adapter.turn = tasks.Token()

        with patch.object(adapter, "_write") as write:
            with adapter.persona_change():
                write.assert_called_once_with(child, {"op": "interrupt", "turn": "old"})
                self.assertTrue(token.is_set())
                self.assertIsNone(adapter.pending_reply)

        self.assertEqual(adapter.phase, "listening")
        self.assertIs(adapter.process, child)
        self.assertIsNone(adapter.current_turn)
        self.assertFalse(adapter.conversation.history)

    def test_overlong_discord_turn_plays_notice_without_recognition_or_model(self):
        adapter = discord_voice.Bridge()
        adapter.process = child = SimpleNamespace()
        adapter.turn = token = tasks.Token()
        adapter.current_turn = "long"
        with (patch.object(discord_voice, "_recognize") as recognize,
              patch.object(adapter.conversation, "reply") as reply,
              patch.object(discord_voice, "_pcm_chunks", return_value=(audio for audio in [b"\0" * 400])) as synthesize,
              patch.object(adapter, "_write") as write):
            adapter._reply(child, {}, adapter.conversation, token, "long", None)
            recognize.assert_not_called()
            reply.assert_not_called()
            synthesize.assert_called_once_with(discord_voice.LONG_UTTERANCE_REPLY, discord_voice.MAX_REPLY_FRAMES)
            self.assertEqual(write.call_args.args[1], {"op": "play-end", "turn": "long"})
            self.assertIsNone(adapter.pending_reply[0])

    def test_spoken_stop_releases_the_turn_without_sending_it_to_the_model(self):
        from shelter_core import asr

        adapter = discord_voice.Bridge()
        adapter.process = child = SimpleNamespace()
        adapter.turn = token = tasks.Token()
        adapter.current_turn = "stop"
        adapter.phase = "thinking"
        conversation = channel_conversation.Conversation()
        utterance = base64.b64encode(np.zeros(48000 * 2, dtype="<i2")).decode()
        with (patch.object(asr, "transcribe_recording", return_value="стоп"),
              patch.object(conversation, "reply") as reply, patch.object(adapter, "_write") as write):
            adapter._reply(child, {}, conversation, token, "stop", utterance)
            reply.assert_not_called()
            write.assert_called_once_with(child, {"op": "release", "turn": "stop"})
        self.assertEqual(adapter.phase, "listening")
        self.assertIsNone(adapter.current_turn)

    def test_channel_assistant_does_not_receive_desktop_settings_or_tools(self):
        from shelter_core import llm
        config = {"llm": {"enabled": True, "provider": "ollama", "model": "test", "tools": ["pc"]},
                  "desktop": {"private": "private value"}}
        captured = []

        def model(messages, settings, timeout):
            captured.append(json.dumps(messages))
            yield "Обычный ответ."
        with patch.object(llm, "_provider", return_value=model):
            self.assertEqual(channel_conversation.text(config, "Кратко ответь.", "Привет."), "Обычный ответ.")
        self.assertNotIn("private value", captured[0])
        self.assertEqual(len(json.loads(captured[0])), 2)
