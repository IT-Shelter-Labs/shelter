"""On-demand media viewer. Only public Wikimedia files enter the webview."""
import base64
import json
import re
import threading
import time
import urllib.parse
import urllib.request
import uuid
from functools import lru_cache

from shelter_core import bus, tasks

_TYPES = {"image": "bitmap", "video": "video", "audio": "audio"}
_MIME = {"image": {"image/jpeg", "image/png", "image/webp"},
         "video": {"video/webm", "video/mp4"},
         "audio": {"audio/ogg", "application/ogg", "audio/mpeg", "audio/wav", "audio/webm"}}
_MACRO = re.compile(r"\b(?:вблизи|крупным планом|под микроскопом|макро|макросъемка)\b", re.I)
_START = re.compile(r"^(?:пожалуйста )?(?:покажи|выведи|выведи на экран|найди|отобрази|включи|проиграй)"
                    r"(?: мне)?(?: на экран(?:е)?)?[\s,]+"
                    r"(как выгляд(?:ит|ят)|фото(?:графи[юи])?|картинк[уи]|изображени[ея]|видео(?:ролик)?|"
                    r"ролик|аудио(?:запись)?|звук|как звучит|как поет)[\s,:]+(.+)", re.I)


_PLAIN = re.compile(r"^(?:покажи|покажите|выведи на экран|отобрази)(?: мне)?(?: на экран(?:е)?)? (.+)")
# A bare «покажи» can also refer to the desktop or personal data. Never submit those to a search site.
_LOCAL = re.compile(
    r"\b(?:(?:мо|сво|тво)(?:й|я|е|и|ю|их|его|ей|им|ими|ем)|мне|меня|себя|наш\w*|ваш\w*|у нас|из галереи|из папки|с диска|"
    r"последн\w*|парол\w*|токен\w*|секрет\w*|буфер\w*|переписк\w*|сообщени\w*|контакт\w*|"
    r"файл\w*|папк\w*|загрузк\w*|документ\w*|скриншот\w*|рабоч\w* стол\w*|на компьютере|на телефоне)\b")
_RESERVED = re.compile(
    r"\b(?:окн\w*|интерфейс\w*|экран\w*|настройк\w*|памят\w*|почт\w*|письм\w*|писем|календар\w*|"
    r"напоминани\w*|таймер\w*|задач\w*|план\w* на|событи\w*|погод\w*|прогноз\w*|курс\w*|новост\w*|"
    r"время|дату|заряд\w*|журнал\w*|истори\w*|инвентар\w*|координат\w*|статус\w*|список|команд\w*|"
    r"сцен\w*|источник\w*|браузер\w*|приложени\w*|программ\w*|вкладк\w*|телеграм\w*|дискорд\w*|"
    r"obs|discord|telegram|почем\w*|что|где|когда|как|како\w*|кто|сколько|это|все|еще|целиком|"
    r"сальто|жест\w*|сердечко|танец|следующ\w*|предыдущ\w*|друг\w*|фото\w*|картинк\w*|изображени\w*|видео|ролик|аудио|звук|трек|песню|плейлист|сайт|ссылк\w*|диск\w*|адрес\w*|данные|баланс|уведомлени\w*|расписание|телефон\w*|таблицу|коды|ip|логин\w*)\b")


def _clean(text):
    q = " ".join(text.lower().replace("ё", "е").split()).strip(" .!?,")
    return re.sub(r"\s+", " ", re.sub(r"\bпожалуйста\b|[,!]", " ", q)).strip()


def request(text, *, explicit_only=False):
    q = _clean(text)
    match = _START.fullmatch(q)
    if match:
        word, topic = match.groups()
        if _LOCAL.search(topic):
            return None
        kind = ("video" if word.startswith(("видео", "ролик")) else
                "audio" if word.startswith(("звук", "аудио", "как звучит", "как поет")) else "image")
        if re.fullmatch(r"(?:на (?:весь экран|паузу|ютубе|youtube)|в полноэкранном режиме|дальше|сначала|заново)", topic):
            return None
        if word == "звук" and q.startswith("включи"):
            return None
        topic = re.sub(r"^(?:из интернета |про |о |с изображением |как выглядит |с |где )", "", topic)
    elif not explicit_only and (plain := _PLAIN.fullmatch(q)):
        kind, topic = "image", plain[1]
        if _RESERVED.search(topic) or len(topic.split()) > 8:
            return None
    else:
        return None
    topic = re.sub(r"(?: на экран(?:е)?| в интернете)$", "", topic).strip(" ,")
    if _LOCAL.search(topic) or re.search(r"\b(?:потом|затем|после этого|и открой|и запусти)\b", topic):
        return None
    if 1 < len(topic) <= 160 and not re.search(r"[:/\\@<>]|[.]\w{2,}\b|\d{7,}", topic):
        return kind, topic
    return None


def _pages(host, **params):
    params.update(action="query", format="json", formatversion=2, generator="search")
    url = f"https://{host}/w/api.php?" + urllib.parse.urlencode(params)
    return _fetch(url, int(time.monotonic() // 300))


@lru_cache(maxsize=32)
def _fetch(url, _period):
    req = urllib.request.Request(url, headers={
        "User-Agent": "ShelterDesktop/0.1 (https://github.com/IT-Shelter-Labs/shelter)"})
    with urllib.request.urlopen(req, timeout=4) as response:
        payload = response.read(750001)
    if len(payload) > 750000:
        raise ValueError("response too large")
    data = json.loads(payload)
    if "error" in data:
        raise ValueError("search unavailable")
    return sorted(data.get("query", {}).get("pages", []), key=lambda p: p.get("index", 100))


def _file(url):
    if not isinstance(url, str) or not url.startswith(("https://upload.wikimedia.org/wikipedia/", "https://thumb.wikimedia.org/wikipedia/")):
        return ""
    return url.split("?")[0]


def _source(host, title):
    return f"https://{host}/wiki/" + urllib.parse.quote(title.replace(" ", "_"), safe=":()")


@lru_cache(maxsize=600)
def _noun(word):
    from shelter_core.speech_text import morph
    analyzer = morph()
    if analyzer and re.fullmatch("[а-яё-]+", word):
        for parsed in analyzer.parse(word):
            if parsed.tag.POS == "NOUN":
                return parsed.normal_form.replace("ё", "е")
    return word


def _subject(text):
    words = text.lower().replace("ё", "е").split()
    if len(words) == 1:
        return _noun(words[0])
    # Keep dependent words intact, e.g. «статуя свободы». Inflect only adjective + noun groups.
    from shelter_core.speech_text import morph
    analyzer = morph()
    if analyzer and words and len(words) <= 5 and re.fullmatch("[а-яё -]+", text):
        adjectives = [analyzer.parse(w)[0] for w in words[:-1]]
        noun = analyzer.parse(words[-1])[0]
        if all(p.tag.POS == "ADJF" for p in adjectives) and noun.tag.POS == "NOUN" and noun.tag.gender:
            forms = [p.inflect({"nomn", "sing", noun.tag.gender}) for p in adjectives]
            if all(forms):
                return " ".join([p.word for p in forms] + [noun.normal_form]).replace("ё", "е")
    return " ".join(words)


def _articles(query):
    pages = _pages("ru.wikipedia.org", gsrsearch=query, gsrlimit=10,
                   prop="pageimages|langlinks|pageprops", ppprop="disambiguation|wikibase_item",
                   piprop="thumbnail|original", pithumbsize=960, pilimit=10, lllang="en", lllimit=10)
    matched, variants = [], []
    for page in pages:
        title = page["title"].lower().replace("ё", "е")
        if "disambiguation" in (page.get("pageprops") or {}) or "(значения)" in title:
            continue
        if title == query or _subject(title) == query:
            matched.append(page)
        elif title.endswith(" " + query) and "(" not in title:
            # For a generic animal name, allow a species («зелёный дятел»), not a
            # person's surname, a film title or an article mentioning the word.
            from shelter_core.speech_text import morph
            analyzer = morph()
            modifiers = title[:-len(query)].split()
            if analyzer and len(modifiers) <= 3 and all(analyzer.parse(w)[0].tag.POS == "ADJF" for w in modifiers):
                variants.append(page)
    return matched or variants


def _illustrations(pages):
    results = []
    for page in pages:
        url = _file(page.get("thumbnail", {}).get("source"))
        if not url.lower().endswith((".png", ".jpeg", ".jpg", ".webp")):
            continue
        if any(item["url"] == url for item in results):
            continue
        entry = dict(title=page["title"], url=url, source=_source("ru.wikipedia.org", page["title"]))
        original = page.get("original") or {}
        full = _file(original.get("source"))
        if full and full != url and full.lower().endswith((".jpeg", ".jpg", ".webp", ".png")) and 0 < max(
                original.get("width", 0), original.get("height", 0)) <= 4096:
            entry["full"] = full
        results.append(entry)
    return results


def _relevant(title, terms):
    # Full-text search also matches authors, locations and categories. Require the
    # subject itself in the filename before adding results to the photo gallery.
    name = " ".join(re.findall(r"[^\W_]+", title.casefold().replace("ё", "е")))
    secondary = re.search(r"\b(?:logos?|pinata|graph|map|stamp|poster|flag|coin|diagram|coat of arms|"
                          r"логотип|схема|карта|график|герб|монета|марка)\b", name)
    if secondary and not any(secondary[0] in term.casefold() for term in terms):
        return False
    for term in terms:
        tokens = re.findall(r"[^\W_]+", term.casefold().replace("ё", "е"))
        if tokens and re.search(r"\b" + " ".join(map(re.escape, tokens)) + r"s?\b", name):
            return True
    return False


def search(kind, topic, *, preview=None):
    macro = kind == "image" and bool(_MACRO.search(topic))
    query = _MACRO.sub("", topic).strip() if macro else topic
    query = " ".join(re.sub(r'[^\w \-]', ' ', query).split())
    if not query:
        return []
    russian = bool(re.search("[а-яё]", query, re.I))
    articles = []
    if russian:
        query = _subject(query)
        try:
            articles = _articles(query)
        except (OSError, ValueError, KeyError):
            # A raw filename hit for an unverified Russian noun can be an unrelated
            # place or a surname. Do not silently downgrade after a timeout.
            if kind == "image":
                raise
        if not articles and kind == "image" and " " not in query:
            return []
    tasks.check()
    photos = _illustrations(articles) if kind == "image" else []
    if photos and not macro:
        if len(photos) >= 2:
            return photos
        if preview:
            preview(photos)
    links = articles[0].get("langlinks") if articles else None
    alias = links[0]["title"] if links else query
    if "disambiguation" in alias.lower():
        alias = query
    phrase = f'"{alias}"' if " " in alias else alias
    terms = ([phrase + " macro"] if macro else []) + [phrase]
    # A known subject has a unique Wikidata id. Supplement the lead photo only
    # with files explicitly tagged as depicting that entity.
    entity = (articles[0].get("pageprops") or {}).get("wikibase_item", "") if articles else ""
    depicted = kind == "image" and not macro and re.fullmatch(r"Q[1-9][0-9]*", entity)
    if depicted:
        terms = ["haswbstatement:P180=" + entity]
    if kind != "image" and query != alias:
        terms.append(query)
    items = []
    failed = False
    for term in terms:
        tasks.check()
        try:
            pages = _pages("commons.wikimedia.org", gsrnamespace=6, gsrlimit=16,
                           gsrsearch=f"{term} filetype:{_TYPES[kind]}",
                           prop="imageinfo", iiprop="url|mime|size",
                           **({"iiurlwidth": 960} if kind == "image" else {}))
        except (OSError, ValueError, KeyError):
            failed = True
            break
        for page in pages:
            info = (page.get("imageinfo") or [{}])[0]
            if info.get("mime") not in _MIME[kind]:
                continue
            if kind == "audio" and re.match(r"File:[A-Za-z]{2,3}-", page["title"]):
                continue
            title = page["title"]
            name = title.removeprefix("File:").rsplit(".", 1)[0]
            original = _file(info.get("url"))
            url = original
            if kind == "image":
                if info.get("width", 0) < 400 or not _relevant(name, (alias, query)):
                    continue
                thumb = _file(info.get("thumburl"))
                if not thumb and info.get("size", 0) > 5_000_000:
                    continue
                url = thumb or original
            if not url or any(i["url"] == url for i in photos + items):
                continue
            entry = dict(title=name[:180], url=url, source=_source("commons.wikimedia.org", title))
            if kind == "image" and original and original != url and info.get("size", 0) <= 8_000_000 and info.get("width", 0) <= 4800:
                entry["full"] = original
            items.append(entry)
        if items:
            break
    if macro:
        items.sort(key=lambda item: not re.search(r"macro|close[ -]?up|detail", item["title"], re.I))
    if failed and not items and not photos:
        raise OSError("search unavailable")
    return ((items + photos) if macro else (photos + items))[:10]


_MEDIA = r"(?:фото|фотографи[юияй]|фотк[иуа]|фоток|картинк[иуа]|картинок|изображени[еяй]|сним(?:ок|ки|ков)|галерею|видео|ролик|аудио|запись|просмотр|медиапросмотр|просмотрщик)"
_CLOSE = re.compile(r"(?:закрой(?:те)?|закрыть|убери(?:те)?|убрать|скрой|спрячь|выключи|перестань показывать|хватит показывать)"
                    r"(?: (.+?))?(?: с экрана)?$")


def _close_target(target, topic):
    if not target or target in ("это", "ее", "его", "их", "все это"):
        return True
    target = re.sub(r"^(?:мне |все |эту |этот |эти |это |открытые |открытую )+", "", target)
    if re.fullmatch(rf"(?:окно(?: (?:с )?(?:фотографиями|картинками|просмотра|фотографий|изображений|снимками|фото))?|{_MEDIA})", target):
        return True
    if not topic:
        return False
    target = re.sub(rf"^{_MEDIA} (?:с )?", "", target)
    subject = _MACRO.sub("", topic).strip()
    return bool(subject and _subject(target) == _subject(subject))


def followup(text, kind, topic=""):
    q = re.sub(r"^(?:а |ну |давай |теперь |ладно |все )+", "", _clean(text))
    for number, word in enumerate(("два", "три", "четыре"), 2):
        q = q.replace("в " + word + " раза", f"в {number} раза")
    closing = _CLOSE.fullmatch(q.removeprefix("можешь "))
    if closing and _close_target(closing[1], topic):
        return "close"
    if re.fullmatch(r"(?:выйди|выйти) из (?:просмотра|галереи)|больше не показывай", q):
        return "close"
    if re.fullmatch(r"(?:листай |перелистни )?(?:вперед|дальше)|перелистни|еще (?:одну|одно|один)(?: фото| картинку)?", q):
        return "next"
    if re.fullmatch(r"(?:вернись |листай |перелистни )?назад", q):
        return "previous"
    if re.fullmatch(rf"(?:(?:покажи|верни|открой|давай)(?: мне)? )?(?:следующ|друг|предыдущ|прошл|перв|последн)(?:ее|ую|ий|ое|ой|ый|юю|яя|ая|ие|ые)(?: {_MEDIA}| вариант)?", q):
        for stem, op in (("предыдущ", "previous"), ("прошл", "previous"), ("перв", "first"), ("последн", "last")):
            if stem in q:
                return op
        return "next"
    if kind != "image":
        if re.fullmatch(r"(?:пауза|(?:поставь|поставь видео|поставь ролик) на паузу|останови видео)", q):
            return "pause"
        if re.fullmatch(r"(?:продолжи|возобнови)(?: видео| ролик| воспроизведение)?", q):
            return "play"
    if kind == "audio":
        return None
    if re.fullmatch(r"(?:сбрось масштаб|покажи целиком|верни исходный масштаб|покажи все фото)", q):
        return "reset"
    if re.fullmatch(r"(?:отдали|уменьши)(?: фото| картинку| фотографию| изображение)?", q):
        return "out"
    if re.fullmatch(r"(?:приблизь|увеличь|приблизи)(?: (?:мне|фото|фотографию|изображение|картинку|в|этом|этот|лев\w*|прав\w*|нижн\w*|верхн\w*|уг\w*|сюда|тут|здесь|слева|справа|сверху|снизу|центр|часть|еще))*(?: в [234] раза)?", q):
        return "zoom"
    if re.search(r"\b(?:слева|справа|сверху|снизу|на фото|на снимке|на картинке|на изображении|в кадре|на видео|в углу|в центре|глаз\w*|крыл\w*|на этом фото|на этой фотографии)\b", q) and re.match(
            r"(?:что|кто|зачем|где|как|сколько|почему|какой|какая|какие|объясни|расскажи|опиши)\b", q):
        return "describe"
    if re.match(r"(?:почему|сколько|зачем|какие|какой|что) у (?:нее|него|них)\b", q):
        return "describe"
    if re.fullmatch(r"(?:что (?:это|там|здесь|тут)|опиши (?:фото|картинку|изображение|кадр)|расскажи про (?:нее|него)|объясни (?:эту )?картинку)", q):
        return "describe"
    return None


class Viewer:
    def __init__(self):
        self.lock = threading.Lock()
        self.current = None
        self.pending = {}

    def snapshot(self):
        with self.lock:
            return dict(self.current or {})

    def control(self, data):
        with self.lock:
            cur = self.current
            if not cur or data.get("id") != cur["id"] or (not cur["items"] and data.get("op") != "close"):
                return {}
            op = data.get("op")
            if op == "frame":
                request_id = data.get("request")
                if not isinstance(request_id, str) or request_id not in self.pending:
                    return {}
                ready, result = self.pending[request_id]
                frame = data.get("frame")
                if isinstance(frame, str) and data.get("index") == cur["index"]:
                    result.append(frame)
                ready.set()
            elif op == "close":
                self.current = None
                bus.publish("showcase", op="close", id=cur["id"])
            elif op in ("next", "previous", "first", "last"):
                count = len(cur["items"])
                if op in ("first", "last"):
                    cur["index"] = 0 if op == "first" else count - 1
                else:
                    cur["index"] = (cur["index"] + (1 if op == "next" else -1)) % count
                bus.publish("showcase", op="update", view=dict(cur))
            else:
                raise ValueError("Неизвестная команда просмотра")
            return dict(self.current or {})

    def describe(self, cur, question, config):
        from shelter_core import llm
        cfg = config.get("llm") or {}
        if not cfg.get("enabled", True) or not cfg.get("vision", True):
            return "Для разбора снимков включите модель со зрением в настройках."
        request_id = uuid.uuid4().hex
        ready, result = threading.Event(), []
        with self.lock:
            self.pending[request_id] = ready, result
        try:
            bus.publish("showcase", op="capture", id=cur["id"], request=request_id, index=cur["index"])
            for _ in range(50):
                tasks.check()
                if ready.wait(.1):
                    break
        finally:
            with self.lock:
                del self.pending[request_id]
        if not result or not result[0]:
            return "Не удалось получить кадр. Дождитесь загрузки или выберите другой результат."
        try:
            image = base64.b64decode(result[0], validate=True)
            if not image.startswith(b"\xff\xd8\xff") or self.snapshot() != cur:
                return "Кадр изменился. Повторите вопрос."
            tasks.check()
            reply = llm.describe_image(question, {
                "image": image, "media": True, "text": "Видимый фрагмент по запросу пользователя «" + cur["topic"] +
                "». Проверь предположение в вопросе по изображению. Различай наблюдение и объяснение."}, cfg)
        except (OSError, RuntimeError, ValueError, KeyError, TypeError):
            return "Не удалось разобрать кадр. Проверьте подключение модели со зрением."
        if self.snapshot() != cur:
            return "Изображение сменилось. Спросите о новом кадре."
        bus.publish("showcase", op="answer", id=cur["id"], index=cur["index"], text=reply[:1400])
        return reply

    def answer(self, question, config, *, explicit_only=False):
        cur = self.snapshot()
        op = followup(question, cur["kind"], cur["topic"]) if cur else None
        if op:
            if not cur["items"] and op != "close":
                return None
            if op == "describe":
                return self.describe(cur, question, config)
            if op in ("close", "next", "previous", "first", "last"):
                if op != "close" and len(cur["items"]) == 1:
                    return "По этому запросу найден только один результат."
                self.control({"id": cur["id"], "op": op})
            else:
                bus.publish("showcase", op=op, id=cur["id"], text=question)
            return "Готово."
        parsed = request(question, explicit_only=explicit_only)
        if not parsed:
            return None
        kind, topic = parsed
        if not (config.get("search") or {}).get("wikipedia", True):
            return "Поиск в Википедии отключён в настройках."
        if kind == "image" and " " not in topic:
            topic = _subject(topic)
        view_id = uuid.uuid4().hex
        opened = False

        def show_preview(photos):
            nonlocal opened
            tasks.check()
            with self.lock:
                self.current = dict(id=view_id, kind=kind, topic=topic, items=photos, index=0)
                bus.publish("showcase", op="open", view=dict(self.current))
                opened = True

        try:
            items = tasks.run(lambda: search(kind, topic, preview=show_preview))
        except (OSError, ValueError, KeyError):
            return "Не удалось подключиться к Wikimedia. Повторите запрос позже."
        tasks.check()
        if not items and kind != "video":
            return "Не нашёл подходящий материал. Попробуйте уточнить запрос."
        with self.lock:
            if opened and (not self.current or self.current["id"] != view_id):
                return "Просмотр завершён."
            self.current = dict(id=view_id, kind=kind, topic=topic, items=items, index=0)
            bus.publish("showcase", op="update" if opened else "open", view=dict(self.current))
        if not items:
            return "Подходящего ролика нет в открытой коллекции. В окне доступен поиск на YouTube."
        return {"image": "Показываю. Можно приблизить снимок или спросить о деталях.",
                "video": "Открываю видео.", "audio": "Открываю аудиозапись."}[kind]


VIEWER = Viewer()
