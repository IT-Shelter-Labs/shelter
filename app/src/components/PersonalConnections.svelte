<script lang="ts">
  import { invoke } from "@tauri-apps/api/core";
  import { openUrl } from "@tauri-apps/plugin-opener";
  import { t as uiText } from "../lib/i18n.svelte";
  import { api } from "../lib/api";
  import { app, get, saveNow, set, toast, toastError } from "../lib/store.svelte";

  type Letter = { id: string; sender: string; subject: string; date: string; body?: string };
  type Event = { id: string; title: string; start: string; all_day: boolean; tip: string };
  type Result = { unread?: number; messages?: Letter[]; message?: Letter; events?: Event[]; text?: string };
  let mail = $state({ provider: get("personal.mail.provider", "gmail"), address: get("personal.mail.address", ""),
    password: get("personal.mail.password", ""), phone: get("personal.mail.phone", false),
    notify: get("personal.mail.notify", false), model_drafts: get("personal.mail.model_drafts", false) });
  let calendar = $state({ ical_secret: get("personal.calendar.ical_secret", ""), phone: get("personal.calendar.phone", false),
    notify: get("personal.calendar.notify", false) });
  let loadedMail = $state<Result>();
  let loadedCalendar = $state<Result>();
  let opened = $state<Letter>();
  let summary = $state("");
  let draft = $state("");
  let instruction = $state("");
  let pending = $state("");
  let error = $state("");

  async function save(kind: "mail" | "calendar") {
    error = "";
    pending = "save";
    try {
      for (const [key, value] of Object.entries(kind === "mail" ? mail : calendar)) {
        set(`personal.${kind}.${key}`, typeof value === "string" ? value.trim() : value, false);
      }
      await saveNow();
      if (app.core?.running) await api.reloadSettings();
      if (kind === "mail") { loadedMail = undefined; opened = undefined; summary = ""; draft = ""; instruction = ""; }
      else loadedCalendar = undefined;
      toast(uiText("Сохранено"), "success");
    } catch (reason) { error = String(reason); }
    finally { pending = ""; }
  }

  async function refresh(op: string, id = "") {
    if (!app.core?.running) { error = uiText("Сначала запустите ядро Shelter."); return; }
    error = "";
    pending = op;
    try {
      const result = await invoke<Result>("core_post", { path: "/api/personal", body: { op, id, instruction } });
      if (op === "mail") { loadedMail = result; opened = undefined; summary = ""; draft = ""; instruction = ""; }
      if (op === "calendar") loadedCalendar = result;
      if (op === "read") { opened = result.message; summary = ""; draft = ""; instruction = ""; }
      if (op === "summary") summary = result.text || "";
      if (op === "draft") draft = result.text || "";
    } catch (reason) { error = uiText(String(reason)); }
    finally { pending = ""; }
  }

  function dateLabel(event: Event) {
    if (event.all_day) return event.start.slice(0, 10);
    return new Date(event.start).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  }
</script>

{#if error}<p class="notice bad" role="alert">{error}</p>{/if}
<p class="dim">{uiText("Для доступа с телефона настройте HTTPS. По обычному HTTP почта и календарь не передаются.")}</p>
<section class="card personal" aria-label={uiText("Почта")}>
  <h3>{uiText("Почта")}</h3>
  <p class="dim">{uiText("Подключите Gmail или Почту Mail по IMAP. Введите пароль приложения из настроек почты.")}</p>
  <div class="fields">
    <label>{uiText("Провайдер")}<select bind:value={mail.provider}><option value="gmail">Gmail</option><option value="mailru">Mail</option></select></label>
    <label>{uiText("Адрес почты")}<input type="email" autocomplete="off" bind:value={mail.address} /></label>
    <label>{uiText("Пароль приложения")}<input type="password" autocomplete="off" bind:value={mail.password} /></label>
  </div>
  <div class="checks">
    <label><input type="checkbox" bind:checked={mail.notify} />{uiText("Оповещать о новых письмах")}</label>
    <label><input type="checkbox" bind:checked={mail.phone} />{uiText("Доступ с сопряжённого телефона")}</label>
    <label><input type="checkbox" bind:checked={mail.model_drafts} />{uiText("Использовать выбранную модель для черновиков. При облачной модели текст письма передаётся её провайдеру.")}</label>
  </div>
  <div class="actions">
    <button class="btn primary" disabled={!!pending} onclick={() => save("mail")}>{uiText("Сохранить")}</button>
    <button class="btn" disabled={!!pending} onclick={() => refresh("mail")}>{uiText("Проверить почту")}</button>
    <button class="btn" disabled={!!pending} onclick={() => refresh("read")}>{uiText("Последнее письмо")}</button>
    <button class="btn ghost" onclick={() => openUrl(mail.provider === "gmail" ? "https://mail.google.com/mail/u/0/#inbox" : "https://e.mail.ru/inbox/").catch(toastError)}>{uiText("Открыть почту в браузере")}</button>
  </div>
  {#if loadedMail}
    <p>{uiText("Непрочитанных писем")} · {loadedMail.unread ?? 0}</p>
    <div class="results">
      {#each loadedMail.messages ?? [] as msg (msg.id)}
        <button class="btn letter" disabled={!!pending} onclick={() => refresh("read", msg.id)}>
          <strong>{msg.subject}</strong><span class="dim">{msg.sender}</span>
        </button>
      {/each}
    </div>
  {/if}
  {#if opened}
    <div class="message">
      <h4>{opened.subject}</h4>
      <p class="dim">{opened.sender} · {opened.date}</p>
      <p class="body">{opened.body || uiText("Текст письма недоступен.")}</p>
      <button class="btn" disabled={!!pending} onclick={() => refresh("summary", opened?.id)}>{uiText("Кратко пересказать")}</button>
      {#if summary}<p>{summary}</p>{/if}
      <label>{uiText("Что написать в ответе")}<textarea rows="2" maxlength="800" bind:value={instruction}></textarea></label>
      <button class="btn" disabled={!!pending} onclick={() => refresh("draft", opened?.id)}>{uiText("Подготовить черновик")}</button>
      {#if draft}
        <label>{uiText("Черновик ответа")}<textarea rows="6" bind:value={draft}></textarea></label>
        <button class="btn" onclick={() => navigator.clipboard.writeText(draft).then(() => toast(uiText("Скопировано"), "success"), toastError)}>{uiText("Скопировать")}</button>
      {/if}
    </div>
  {/if}
</section>

<section class="card personal" aria-label="Google Calendar">
  <h3>Google Calendar</h3>
  <p class="dim">{uiText("В Google Calendar откройте настройки нужного календаря → Интеграция календаря → Закрытый адрес в формате iCal.")}</p>
  <label>{uiText("Закрытый адрес iCal")}<input type="password" autocomplete="off" bind:value={calendar.ical_secret} /></label>
  <div class="checks">
    <label><input type="checkbox" bind:checked={calendar.notify} />{uiText("Напоминать за сутки")}</label>
    <label><input type="checkbox" bind:checked={calendar.phone} />{uiText("Доступ с сопряжённого телефона")}</label>
  </div>
  <div class="actions">
    <button class="btn primary" disabled={!!pending} onclick={() => save("calendar")}>{uiText("Сохранить")}</button>
    <button class="btn" disabled={!!pending} onclick={() => refresh("calendar")}>{uiText("События на неделю")}</button>
    <button class="btn ghost" onclick={() => openUrl("https://calendar.google.com/").catch(toastError)}>{uiText("Открыть календарь")}</button>
  </div>
  {#if loadedCalendar}
    {#each loadedCalendar.events ?? [] as event (event.id)}
      <div class="message"><strong>{event.title}</strong><p class="dim">{dateLabel(event)}</p>{#if event.tip}<p>{event.tip}</p>{/if}</div>
    {:else}<p>{uiText("На ближайшую неделю событий нет.")}</p>{/each}
  {/if}
</section>
{#if pending}<p class="dim" role="status">{uiText("Загрузка…")}</p>{/if}

<style>
  .personal { padding: 18px; margin-block: 12px; min-width: 0; }
  .fields, .actions, .checks { display: flex; flex-wrap: wrap; gap: 10px 14px; margin-block: 12px; }
  .fields > label { flex: 1 1 180px; }
  label { display: grid; gap: 6px; min-width: 0; }
  input:not([type="checkbox"]), select, textarea { min-width: 0; width: 100%; }
  .checks label { display: flex; align-items: flex-start; gap: 8px; }
  .results { display: grid; gap: 6px; }
  .letter { display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; text-align: left; overflow-wrap: anywhere; }
  .message { border-top: 1px solid var(--line); margin-top: 12px; padding-top: 12px; overflow-wrap: anywhere; }
  .message label { margin-block: 12px; }
  .body { white-space: pre-wrap; max-height: 260px; overflow: auto; }
</style>
