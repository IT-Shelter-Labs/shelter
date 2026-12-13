import base64
import unittest
from unittest.mock import patch

from shelter_core import showcase as s
from shelter_core import voice


class ViewerTests(unittest.TestCase):
    def setUp(self):
        self.viewer = s.Viewer()
        self.items = [{"title": str(n), "url": "photo", "source": "wiki"} for n in range(2)]

    def test_topics(self):
        for text, kind, topic in (
            ("Покажи мне, как выглядит мошка вблизи.", "image", "мошка вблизи"),
            ("Выведи на экран фотографию Марса", "image", "марса"),
            ("Покажи мне видео про водопад", "video", "водопад"),
            ("Покажи, как поёт соловей", "audio", "соловей"),
        ):
            self.assertEqual(s.request(text), (kind, topic))

    def test_unrelated_commands(self):
        for text in ("Как выглядит мошка", "не показывай картинку", "Покажи рабочий стол",
                     "Включи звук на компьютере", "включи видео на весь экран",
                     "покажи фото из папки загрузки", "покажи фото моей семьи",
                     "приблизь", "кто слева", "закрой просмотр"):
            self.assertIsNone(self.viewer.answer(text, {}))
        for text in ("увеличь громкость", "пауза", "следующий трек", "повернись налево", "закрой браузер"):
            self.assertIsNone(s.followup(text, "image"))

    def test_followups(self):
        for text in ("приблизь", "увеличь фотографию в два раза", "приблизь левый верхний угол",
                     "приблизь фотографию в этом углу"):
            self.assertEqual(s.followup(text, "image"), "zoom")
        for text in ("А что это там слева?", "Почему у неё там четыре глаза?", "опиши кадр"):
            self.assertEqual(s.followup(text, "image"), "describe")
        self.assertEqual(s.followup("Продолжи", "video"), "play")
        self.assertIsNone(s.followup("Что слева", "audio"))

    def test_voice_routes_whole_query_after_wake_only(self):
        commands = [{"keywords": ["видео"]}]
        self.assertEqual(voice.match("покажи видео водопада", ["джарвис"], commands), (False, None, ""))
        self.assertEqual(voice.match("Джарвис, покажи видео водопада", ["джарвис"], commands),
                         (True, None, "покажи видео водопада"))

    def test_search_prefers_macro_and_rejects_untrusted_urls(self):
        def item(title, host):
            return {"title":"File:" + title, "imageinfo":[dict(mime="image/jpeg", width=2000,
                    size=450000, url="https://" + host + "/wikipedia/" + title)]}
        with patch.object(s, "_pages", side_effect=[
            [{"title":"Мошки", "langlinks":[{"title":"Black fly"}]}],
            [item("black fly.jpg", "upload.wikimedia.org"), item("black fly macro.jpg", "thumb.wikimedia.org"),
             item("black fly third.jpg", "upload.wikimedia.org.example.com")],
        ]) as fetch:
            found = s.search("image", "мошка вблизи")
            self.assertEqual([i["title"] for i in found], ["black fly macro", "black fly"])
            self.assertIn('"Black fly" macro', fetch.call_args.kwargs["gsrsearch"])

    def test_session_next_close_and_late_events(self):
        with patch.object(s,"search",return_value=self.items), patch.object(s.bus,"publish"):
            self.viewer.answer("Покажи фото луны", {})
            old = self.viewer.snapshot()
            self.viewer.answer("Следующее фото", {})
            self.assertEqual(self.viewer.snapshot()["index"], 1)
            self.viewer.answer("Покажи фото земли", {})
            self.viewer.control({"op":"close", "id":old["id"]})
            self.assertEqual(self.viewer.snapshot()["topic"], "земля")
            self.viewer.answer("Закрой просмотр", {})
            self.assertEqual(self.viewer.snapshot(), {})

    def test_frame_must_match_selected_result(self):
        jpeg = b"\xff\xd8\xffsample"
        def receive(kind, **data):
            if data["op"] == "capture":
                self.viewer.control({**data, "op":"frame", "frame":base64.b64encode(jpeg).decode()})
        with patch.object(s,"search",return_value=self.items), patch.object(s.bus,"publish",side_effect=receive), \
                patch("shelter_core.llm.describe_image",return_value="Два глаза") as vision:
            self.viewer.answer("Покажи фото мошки", {})
            self.viewer.answer("Что слева?", {"llm":{"vision":False}})
            vision.assert_not_called()
            self.assertEqual(self.viewer.answer("Что слева?", {}), "Два глаза")
            self.assertEqual(vision.call_args.args[1]["image"], jpeg)
            self.assertFalse(self.viewer.pending)

    def test_empty_result_allows_close_not_playback(self):
        with patch.object(s,"search",return_value=[]), patch.object(s.bus,"publish"):
            self.viewer.answer("Покажи видео гор", {})
            self.assertIsNone(self.viewer.answer("продолжи", {}))
            self.assertEqual(self.viewer.control({"op":"next", "id":self.viewer.snapshot()["id"]}), {})
            self.viewer.answer("Закрой просмотр", {})
            self.assertFalse(self.viewer.snapshot())

    def test_plain_request_avoids_private_or_desktop_commands(self):
        for text, topic in (("Покажи мне дятла", "дятла"), ("Покажи динозавра", "динозавра"),
                            ("Покажи мне, пожалуйста, инопланетянина", "инопланетянина"),
                            ("Выведи на экран Сатурн", "сатурн")):
            self.assertEqual(s.request(text), ("image", topic))
        for text in ("покажи окно", "покажи мне почту", "покажи календарь", "покажи прогноз погоды",
                     "покажи мне пароль", "покажи мне буфер обмена", "покажи сердечко", "покажи свои координаты",
                     "покажи рабочий стол", "покажи папку проекта", "покажи как создать файл", "покажи user@test.com",
                     "покажи фотографию с диска", "покажи мне мой проект", "покажи мне вкладки браузера"):
            self.assertIsNone(s.request(text), text)
        with patch.object(s, "search") as search:
            self.assertIn("отключён", self.viewer.answer("покажи мне дятла", {"search": {"wikipedia": False}}))
            search.assert_not_called()

    def test_real_local_dispatch(self):
        from shelter_core import main
        with patch.object(s, "VIEWER", self.viewer), patch.object(s, "search", return_value=self.items) as search, \
                patch.object(s.bus, "publish"), patch.object(main, "close_hud"), patch.object(main, "_resume_dialogue"), \
                patch.object(voice, "speak_stream"), patch.object(main, "run_tool", side_effect=AssertionError("unexpected tool")), \
                patch.object(main, "run_action", side_effect=AssertionError("unexpected action")):
            for topic, noun in (("динозавра", "динозавр"), ("инопланетянина", "инопланетянин"), ("дятла", "дятел")):
                main._answer({}, "покажи мне " + topic)
                self.assertEqual(search.call_args.args, ("image", noun))
                self.assertTrue(self.viewer.snapshot())
                main._answer({}, "закрой фотографии")
                self.assertFalse(self.viewer.snapshot())
            main._answer({}, "покажи мне как выглядит дятел")
            main._answer({}, "убери дятла")
            self.assertFalse(self.viewer.snapshot())

    def test_close_phrases_and_topic_are_scoped(self):
        for text in ("закрой картинки", "закрой фотографии", "Закрой это окно, пожалуйста!",
                     "закрой все изображения", "закрой окно с картинками", "убери дятла",
                     "убери его с экрана", "убери фото дятла", "скрой снимки", "закрой", "закрой их"):
            self.assertEqual(s.followup(text, "image", "дятел"), "close", text)
        for text in ("закрой браузер", "закрой окно браузера", "убери динозавра", "не закрывай фото",
                     "закрой все окна", "закрой Telegram"):
            self.assertIsNone(s.followup(text, "image", "дятел"), text)
        self.assertIsNone(self.viewer.answer("закрой фотографии", {}))

    def test_navigation(self):
        with patch.object(s, "search", return_value=self.items), patch.object(s.bus, "publish"):
            self.viewer.answer("покажи дятла", {})
            for text, index in (("покажи другую картинку", 1), ("покажи первую", 0), ("последнее фото", 1),
                                ("назад", 0), ("дальше", 1), ("ещё одну", 0), ("предыдущее фото", 1)):
                self.viewer.answer(text, {})
                self.assertEqual(self.viewer.snapshot()["index"], index, text)

    def test_disambiguation_does_not_supply_translation(self):
        def page(title):
            return {"title": title, "thumbnail": {"source": "https://thumb.wikimedia.org/wikipedia/" + title + ".jpg"}}
        pages = [dict(page("Дятел"), pageprops={"disambiguation": ""}, langlinks=[{"title": "Dzięcioł"}]),
                 page("Дятел (город)"), page("Ян Дятел"), page("Вуди Вудпекер"),
                 page("Большой пёстрый дятел"), page("Седой дятел")]
        with patch.object(s, "_pages", return_value=pages) as fetch:
            items = s.search("image", "дятла")
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(fetch.call_args.kwargs["gsrsearch"], "дятел")
            self.assertEqual([item["title"] for item in items], ["Большой пёстрый дятел", "Седой дятел"])
        for title in ("Iwona Dzięcioł-Marcinkiewicz", "Janusz Dzieciol 2007", "Dinosaur logo", "Dinosaurland"):
            self.assertFalse(s._relevant(title, ("дятел", "dinosaur")))

    def test_late_results_cannot_reopen_closed_preview(self):
        def delayed(kind, topic, preview):
            preview(self.items[:1])
            self.viewer.control({"op": "close", "id": self.viewer.snapshot()["id"]})
            return self.items
        with patch.object(s, "search", side_effect=delayed), patch.object(s.bus, "publish"):
            self.viewer.answer("Покажи мне динозавра", {})
            self.assertFalse(self.viewer.snapshot())

    def test_no_fallback_to_ambiguous_file_on_network_failure(self):
        with patch.object(s, "_pages", side_effect=TimeoutError()) as fetch:
            self.assertIn("подключиться", self.viewer.answer("покажи мне слона", {}))
            self.assertEqual(fetch.call_count, 1)
        page = {"title": "Дятел", "pageprops": {"disambiguation": ""}, "langlinks": [{"title": "Dzięcioł"}]}
        with patch.object(s, "_pages", return_value=[page]) as fetch:
            self.assertEqual(s.search("image", "дятла"), [])
            self.assertEqual(fetch.call_count, 1)

    def test_repeat_search_reuses_only_successful_responses(self):
        s._fetch.cache_clear()
        self.addCleanup(s._fetch.cache_clear)
        with patch.object(s.urllib.request, "urlopen") as fetch:
            response = fetch.return_value.__enter__.return_value
            response.read.side_effect = [TimeoutError(), b'{"query":{"pages":[{"title":"Demo"}]}}']
            with self.assertRaises(TimeoutError):
                s._pages("ru.wikipedia.org", gsrsearch="Demo")
            for _ in range(2):
                self.assertEqual(s._pages("ru.wikipedia.org", gsrsearch="Demo")[0]["title"], "Demo")
            self.assertEqual(fetch.call_count, 2)

    def test_offline_and_partial_response(self):
        page = {"title": "Динозавры", "pageprops": {"wikibase_item": "Q123"},
                "thumbnail": {"source": "https://thumb.wikimedia.org/wikipedia/dino.jpg"}}
        with patch.object(s, "_pages", side_effect=[[page], TimeoutError()]) as fetch:
            self.assertEqual(s.search("image", "динозавра")[0]["title"], "Динозавры")
            self.assertIn("haswbstatement:P180=Q123", fetch.call_args.kwargs["gsrsearch"])
        with patch.object(s, "_pages", side_effect=TimeoutError()):
            self.assertIn("подключиться", self.viewer.answer("покажи мне динозавра", {}))
            self.assertFalse(self.viewer.snapshot())
