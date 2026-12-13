<script lang="ts">
  import { ClipboardCopy, Search } from "@lucide/svelte";
  import { locale, t as uiText } from "../../lib/i18n.svelte";
  import { app, toast, toastError } from "../../lib/store.svelte";

  const sections = [
    { id: "assistant", label: "Помощник" },
    { id: "desktop", label: "Компьютер" },
    { id: "daily", label: "Повседневное" },
    { id: "connections", label: "Подключения" },
    { id: "games", label: "Игры" },
    { id: "scenarios", label: "Мои сценарии" },
  ] as const;
  type Category = typeof sections[number]["id"];
  type Group = { category: Category; title: string; detail?: string; phrases: string[] };
  let query = $state("");
  let category = $state<Category | "">("");
  const wake = $derived(app.status?.wake_word?.trim() || "");
  const groups = $derived<Group[]>([
    { category: "assistant", title: uiText("Окно помощника"), detail: uiText("«Работай без окна» сохраняет фоновый режим. «Покажи окно» вернёт обычный режим."), phrases: [
      "Работай без окна", "Сверни Джарвиса", "Покажи окно", "Исчезни", "Появись",
    ] },
    { category: "assistant", title: uiText("Размер и положение"), detail: uiText("Масштаб 3D-персонажа — от 20 до 400%, реактора — от 25 до 200%. Чтобы уменьшить или увеличить текущий размер, укажите число раз или процентов. Компактный режим уменьшает окно реактора."),
      phrases: ["Уменьши себя в два раза", "Сделай персонажа чуть меньше", "Увеличь персонажа", "Уменьши реактор на 20 процентов",
        "Верни обычный размер", "Размер 100 процентов", "Режим кругляша", "Показывайся в углу", "Покажи большое окно",
        "Автоматический режим", "Встань в левый верхний угол", "Перейди на второй монитор", "Вернись на своё место"] },
    { category: "assistant", title: uiText("Персонажи и анимации"), detail: uiText("Подставьте имя из раздела «Персонаж». Для жестов нужна 3D-модель."),
      phrases: ["Переключись на Пиппу", "Стань аниме-тянкой", "Стань Джарвисом", "Помаши рукой", "Кивни", "Поклонись",
        "Повернись ко мне спиной", "Повернись ко мне лицом", "Повернись левым боком", "Повернись правым боком",
        "Сядь на окно", "Сядь на панель задач", "Встань", "Танцуй под музыку", "Танцуй в темпе 120", "Хватит танцевать"] },
    { category: "assistant", title: uiText("Разговор и остановка"), phrases: ["Что ты умеешь", "Как ты", "Стоп", "Замолчи", "Да", "Нет"],
      detail: uiText("«Стоп» прерывает речь или действие. «Да» и «нет» отвечают на запрос подтверждения.") },
    { category: "desktop", title: uiText("Программы и окна"), detail: uiText("Подставьте название своей программы, сайта или окна. Доступность зависит от ОС."),
      phrases: ["Открой браузер", "Открой YouTube", "Сверни окно", "Разверни браузер", "Закрой блокнот",
        "Сверни все окна", "Покажи рабочий стол", "Включи полноэкранный режим", "Выйди из полноэкранного режима",
        "Выключи компьютер через пять минут", "Перезагрузи компьютер", "Отмени выключение"] },
    { category: "desktop", title: uiText("Клавиатура, мышь и диктовка"), phrases: [
      "Кликни", "Нажми правую кнопку мыши", "Двойной клик", "Прокрути вниз на три шага", "Нажми Enter",
      "Выдели всё", "Скопируй выделенное", "Вырежи выделенное", "Вставь из буфера", "Отмени последнее действие",
      "Напиши сообщение, буду через десять минут", "Замени текст на, буду через пять минут",
      "Добавь к сообщению, подожди меня", "Отправь сообщение", "Отмени ввод",
    ] },
    { category: "desktop", title: uiText("Редактирование текста, экран и изображения"),
      detail: uiText("Для обработки текста и экрана нужна подходящая модель. Для рисования подключите модель изображений."),
      phrases: ["Прочитай выделенное вслух", "Переведи выделенное", "Исправь выделенный текст", "Сократи выделенное",
        "Объясни выделенное", "Подготовь ответ на выделенное", "Вставь результат", "Что на экране", "Нарисуй кота в космосе"] },
    { category: "desktop", title: uiText("Фото, видео и звуки на экране"),
      detail: uiText("Для вопросов о снимке нужна модель со зрением. Она получит видимую часть снимка или кадр видео."),
      phrases: ["Покажи мне дятла", "Покажи мне, как выглядит мошка вблизи", "Приблизь левый верхний угол", "Что это слева?",
        "Покажи целиком", "Следующее фото", "Покажи видео водопада", "Покажи, как поёт соловей", "Закрой картинки", "Закрой просмотр"] },
    { category: "desktop", title: uiText("Звук, музыка и видео"), phrases: ["Поставь на паузу", "Продолжи видео", "Следующий трек",
      "Предыдущий трек", "Следующая серия", "Сделай громче", "Сделай тише", "Громкость 30 процентов"] },
    { category: "daily", title: uiText("Таймеры, напоминания и память"), phrases: ["Который час", "Какое сегодня число",
      "Таймер на пять минут", "Напомни через тридцать минут позвонить", "Какие у меня таймеры", "Отмени таймер",
      "Запомни, что я пью чай без сахара", "Запомни для проекта, что сдача в пятницу", "Что ты обо мне знаешь",
      "Забудь про чай без сахара"] },
    { category: "daily", title: uiText("Погода, поиск и цены"), detail: uiText("Для живых данных нужен доступ к сети."),
      phrases: ["Погода в Амстердаме", "Погода завтра в Москве", "Курс Ethereum в рублях", "Сколько стоит биткоин в долларах",
        "Найди в интернете, как настроить микрофон", "Открой источник"] },
    { category: "connections", title: uiText("Умный дом и цепочки действий"), detail: uiText("Используйте имена подключённых устройств. Голосовые фразы своих сценариев можно менять в соседней вкладке."),
      phrases: ["Включи свет", "Выключи розетку", "Открой браузер и поставь таймер на пять минут", "Сохрани сценарий как Работа"] },
    { category: "connections", title: "OBS Studio", detail: uiText("Подключите OBS в разделе «Подключения». Подставьте свои имена сцен и источников."),
      phrases: ["Статус OBS", "Начни запись в OBS", "Поставь запись на паузу в OBS", "Продолжи запись в OBS",
        "Останови запись в OBS", "Сохрани повтор в OBS", "Покажи сцены в OBS", "Переключи на сцену Игра в OBS",
        "Покажи источники в OBS", "Скрой источник Камера в OBS", "Покажи источник Камера в OBS",
        "Выключи микрофон в OBS", "Включи микрофон в OBS"] },
    { category: "connections", title: "Discord", detail: uiText("Чтобы говорить с помощником в Discord, войдите в голосовой канал и нажмите «Подключить к моему каналу» в настройках Discord в Shelter."),
      phrases: ["Статус звука в Discord", "Выключи микрофон в Discord", "Включи микрофон в Discord",
        "Выключи звук в Discord", "Включи звук в Discord", "Отправь в Discord, начинаем через десять минут"] },
    { category: "connections", title: "Telegram", detail: uiText("Подключите личный аккаунт Telegram. Получатель и текст появятся в окне подтверждения."),
      phrases: ["Напиши в Телеграме Саше, что буду через десять минут", "Поприветствуй Сашу в Телеграме",
        "Поздравь в Телеграме Сашу с днём рождения", "Попроси Сашу прислать ссылку в Телеграме",
        "Напиши в Телеграме контакту Саше сообщение: Буду позже"] },
    { category: "games", title: "Minecraft", detail: uiText("Подключите игровой клиент. Доступные действия зависят от адаптера и прав на сервере."),
      phrases: ["В Майнкрафте, скажи свои координаты", "В Майнкрафте, какой у тебя игровой режим", "В Майнкрафте, покажи свой инвентарь",
        "В Майнкрафте, следуй за мной", "В Майнкрафте, подойди ко мне", "В Майнкрафте, телепортируйся ко мне",
        "В Майнкрафте, переключись в выживание", "В Майнкрафте, защищай меня", "В Майнкрафте, какие мобы рядом",
        "В Майнкрафте, поешь", "В Майнкрафте, порыбачь", "В Майнкрафте, добудь камень", "В Майнкрафте, скрафти палки",
        "В Майнкрафте, дай мне четыре доски", "В Майнкрафте, подготовь и принеси камень",
        "В Майнкрафте, возьми в руку топор", "В Майнкрафте, построй стену из досок", "В Майнкрафте, остановись"] },
    { category: "games", title: "Factorio", detail: uiText("Подключите игровой мод. Для крафта подставьте нужный рецепт."),
      phrases: ["Координаты в Factorio", "Покажи инвентарь в Factorio", "Прогресс производства в Factorio",
        "Скрафти 5 iron-gear-wheel в Factorio", "Исследуй automation в Factorio", "Останови задачу в Factorio"] },
    { category: "games", title: "Hearts of Iron IV",
      detail: uiText("Для сводки кампании подключите мод. Для анализа экрана настройте модель зрения."),
      phrases: ["Статус кампании в HOI4", "Сводка кампании в HOI4", "Прогресс кампании в HOI4", "Останови кампанию в HOI4",
        "Разбери экран Hearts of Iron IV"] },
  ]);
  const configured = $derived<Group[]>((app.scenarios?.items ?? [])
    .filter((scenario) => scenario.enabled && scenario.phrases.length
      && scenario.triggers.some((trigger) => trigger.type === "voice")
      && (!scenario.platforms.length || scenario.platforms.includes(app.scenarios!.platform)))
    .map((scenario) => ({
      category: "scenarios",
      title: scenario.origin === "config" || scenario.origin?.startsWith("pack:") ? uiText(scenario.name) : scenario.name,
      detail: scenario.category,
      phrases: scenario.phrases,
    })));

  function normalized(value: string) {
    return value.toLowerCase().replaceAll("ё", "е").replace(/[^\p{L}\p{N}]+/gu, " ").trim();
  }
  const visible = $derived.by(() => {
    const terms = normalized(query).split(" ").filter(Boolean);
    const collator = new Intl.Collator(locale.language, { numeric: true });
    const entries = [...groups, ...configured];
    return sections.filter((section) => !category || section.id === category).flatMap((section) => {
      const label = uiText(section.label);
      const matching = entries.filter((group) => group.category === section.id).flatMap((group) => {
        const sectionText = normalized(`${section.label} ${label} ${group.title} ${group.detail ?? ""}`);
        const seen = new Set<string>();
        const phrases = group.phrases.filter((phrase) => {
          const key = normalized(phrase);
          if (!key || seen.has(key)) return false;
          seen.add(key);
          return terms.every((term) => sectionText.includes(term) || key.includes(term));
        });
        return phrases.length ? [{ ...group, phrases }] : [];
      }).sort((left, right) => collator.compare(left.title, right.title));
      return matching.length ? [{ id: section.id, label, groups: matching }] : [];
    });
  });

  async function copy(phrase: string) {
    try {
      await navigator.clipboard.writeText(phrase);
      toast("Фраза скопирована", "success");
    } catch (error) { toastError(error); }
  }
</script>

<section class="guide">
  <p class="muted">{uiText("Произнесите имя активного персонажа, затем команду. Можно также нажать «Говорить». Фразы в списке предназначены для русского распознавания.")}</p>
  {#if wake}<p class="dim">{uiText("Текущая фраза вызова")} <b class="accent" data-i18n="off">«{wake}»</b></p>{/if}
  <div class="filters">
    <label class="search"><Search size={16} /><input type="search" bind:value={query} placeholder={uiText("Найти голосовую команду")} aria-label={uiText("Найти голосовую команду")} /></label>
    <select bind:value={category} aria-label={uiText("Раздел")}>
      <option value="">{uiText("Все разделы")}</option>
      {#each sections as section (section.id)}<option value={section.id}>{uiText(section.label)}</option>{/each}
    </select>
  </div>
  {#each visible as section (section.id)}
    <section class="section">
      <h2 class="caps">{section.label}</h2>
      {#each section.groups as group}
        <section class="card command-group">
          <h3>{group.title}</h3>
          {#if group.detail}<p class="muted">{group.detail}</p>{/if}
          <div class="phrases">
            {#each group.phrases as phrase}
              <button class="btn ghost phrase" title={uiText("Скопировать фразу")} onclick={() => copy(phrase)}>
                <ClipboardCopy size={13} /><span data-i18n="off">{phrase}</span>
              </button>
            {/each}
          </div>
        </section>
      {/each}
    </section>
  {:else}
    <p class="empty">{uiText("Подходящих команд не найдено.")}</p>
  {/each}
</section>

<style>
  .guide { display: grid; gap: 12px; }
  p { margin: 0; }
  .filters { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  .filters select { max-width: 100%; }
  .search { display: flex; align-items: center; gap: 8px; }
  .search { flex: 1 1 235px; min-width: 0; }
  .search input { flex: 1; min-width: 0; }
  .section { display: grid; gap: 8px; }
  .section > h2 { margin: 4px 0 0; }
  .section > .command-group { margin: 0; }
  .command-group h3 { margin: 0 0 6px; font-size: 16px; }
  .command-group p { font-size: 13px; }
  .phrases { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; }
  .phrase { font-weight: 500; white-space: normal; text-align: left; justify-content: flex-start; }
  .phrase :global(svg) { flex: none; }
</style>
