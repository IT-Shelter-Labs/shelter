import unittest
from unittest.mock import Mock, patch

from shelter_core import implicit_intent, main
from shelter_core.policy import CONFIRMATIONS

PHRASE = "Мне нечем добыть алмазы"
SESSION = (object(), 9)


class ImplicitIntentTest(unittest.TestCase):
    def test_fixed_anime_destination_and_disabled_permission(self):
        suggestion = implicit_intent.suggest("Я хочу посмотреть аниме!", {})
        self.assertEqual(suggestion.action, {"type": "tool", "name": "app", "arg": "кинопоиск"})
        self.assertIsNone(implicit_intent.suggest("Хочу посмотреть аниме", {"llm": {"tools": []}}))
        self.assertIsNone(implicit_intent.suggest("Не хочу посмотреть аниме", {}))

    def test_confirm_current_session_verified_stock_and_permissions(self):
        config = {"_minecraft_state": {"items": [["stone_pickaxe", 4], ["iron_pickaxe", 0], ["diamond_pickaxe", 1]]}}
        action = implicit_intent.suggest(PHRASE, config, game_session=SESSION).action
        self.assertEqual(action["arg"], "9:give_stock:diamond_pickaxe")
        bot = Mock()
        bot.reply_session.return_value = SESSION
        bot.execute.return_value = "иду"
        with patch("shelter_core.minecraft_companion.MINECRAFT", bot):
            self.assertEqual(main._run_tool(config, action["name"], action["arg"])[0], "fail")
            self.assertEqual(main._run_tool({"llm": {"tools": []}}, action["name"], action["arg"], True)[0], "fail")
            bot.execute.assert_not_called()
            self.assertEqual(main._run_tool(config, action["name"], action["arg"], True), ("say", "иду"))
            bot.execute.assert_called_once_with({"op": "give_stock", "item": "diamond_pickaxe", "count": 1}, SESSION[0], epoch=9)
            bot.reply_session.return_value = (object(), 10)
            self.assertEqual(main._run_tool(config, action["name"], action["arg"], True)[0], "fail")
            self.assertEqual(bot.execute.call_count, 1)

    def test_no_status_never_conflated_with_empty_inventory(self):
        self.assertIsNone(implicit_intent.suggest(PHRASE, {}).action)
        self.assertIsNone(implicit_intent.suggest(PHRASE, {}, game_session=SESSION).action)
        config = {"_minecraft_state": {"items": [["golden_pickaxe", 1]]}}
        action = implicit_intent.suggest(PHRASE, config, game_session=SESSION).action
        self.assertEqual(action["arg"], "9:give:iron_pickaxe")

    def test_answer_queues_fixed_site_only_after_yes(self):
        try:
            with patch("shelter_core.voice.speak_stream"), patch("shelter_core.main._resume_dialogue"), patch("shelter_core.main._events", None):
                self.assertEqual(main.answer({}, "Хочу посмотреть аниме"), [])
            self.assertTrue(CONFIRMATIONS.active())
            kind, payload = CONFIRMATIONS.resolve("да", {})
            self.assertEqual(main.actions_for({}, kind, payload), [{"type": "tool", "name": "app", "arg": "кинопоиск"}])
            with patch("shelter_core.tools.open_app") as open_app:
                self.assertEqual(main._run_tool({"llm": {"tools": []}}, "app", "кинопоиск")[0], "fail")
                open_app.assert_not_called()
        finally:
            CONFIRMATIONS.clear()

    def test_minecraft_answer_offers_then_dispatches_confirmed_job(self):
        from queue import Queue

        bot = Mock()
        bot.phase = "ready"
        bot.info = {"version": "1.21.5"}
        bot.reply_session.return_value = SESSION
        bot.game_context.return_value = {"items": [["iron_pickaxe", 1]]}
        bot.execute.return_value = "иду"
        events = Queue()
        config = {"llm": {"enabled": False}}
        try:
            with patch("shelter_core.minecraft_companion.MINECRAFT", bot), patch("shelter_core.voice.speak_stream"), patch("shelter_core.main._resume_dialogue"), patch("shelter_core.main._events", events):
                main.answer(config, PHRASE)
                self.assertTrue(CONFIRMATIONS.active())
                bot.execute.assert_not_called()
                main.answer(config, "да")
                kind, payload = events.get_nowait()
                action, = main.actions_for(config, kind, payload)
                self.assertEqual(main._run_tool(config, action["name"], action["arg"], action["confirmed"]), ("say", "иду"))
                bot.execute.assert_called_once_with({"op": "give_stock", "item": "iron_pickaxe", "count": 1}, SESSION[0], epoch=9)
        finally:
            CONFIRMATIONS.clear()

