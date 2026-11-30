<script lang="ts">
  import { onMount } from "svelte";
  import { Headphones, LoaderCircle, PhoneOff, Square } from "@lucide/svelte";
  import { openUrl } from "@tauri-apps/plugin-opener";
  import { t as uiText } from "../lib/i18n.svelte";
  import { api } from "../lib/api";
  import { app, toastError } from "../lib/store.svelte";

  let { save }: { save: () => Promise<void> } = $props();
  type Status = { phase: string; installed: boolean; node: boolean; nodeVersion: string; error: string; channel: string; bot: string;
    managedNodeAvailable?: boolean; installStep?: {stage: string; done?: number; total?: number};
    modelDestination?: string; turn?: string | null; connectStep?: string | null; audioIssue?: string;
    timings?: { recognition: number; model: number; speech: number; firstAudio?: number } };
  let status = $state<Status>();
  let busy = $state(false);
  let error = $state("");
  let statusVersion = 0;
  const active = $derived(!!status && ["connecting", "reconnecting", "listening", "thinking", "speaking"].includes(status.phase));
  const phases = $derived({
    idle: uiText("Отключён"), installing: uiText("Устанавливаю голосовой компонент…"),
    connecting: uiText("Подключаюсь к голосовому каналу…"), listening: uiText("Слушаю в Discord"),
    reconnecting: uiText("Восстанавливаю голосовое соединение…"),
    thinking: uiText("Готовлю ответ в Discord…"), speaking: uiText("Отвечаю в Discord"), error: uiText("Сеанс завершён"),
  });
  const connecting = $derived<Record<string, string>>({
    "sign-in": uiText("Бот входит в Discord…"),
    "check-channel": uiText("Проверяю голосовой канал и права бота…"),
    "voice-server": uiText("Бот подключается к голосовому серверу…"),
  });

  async function refresh() {
    if (!app.core?.running || busy) return;
    const version = ++statusVersion;
    try {
      const next = await api.discordVoice<Status>({op: "status"});
      if (version === statusVersion) status = next;
    } catch {
      if (version === statusVersion) status = undefined;
    }
  }

  onMount(() => {
    void refresh();
    const timer = setInterval(refresh, 850);
    return () => clearInterval(timer);
  });

  async function action(op: "install" | "join" | "leave" | "interrupt") {
    if (busy) return;
    const turn = status?.turn;
    ++statusVersion;
    busy = true;
    error = "";
    try {
      if (op === "join") await save();
      status = await api.discordVoice<Status>(op === "interrupt" ? {op, turn} : {op});
    } catch (e) { error = String(e); }
    finally { busy = false; }
  }
</script>

<section class="card voice">
  <h3><Headphones size={18} />{uiText("Голосовой разговор в Discord")}</h3>
  <p class="muted">{uiText("Войдите в голосовой канал своего сервера и подключите бота. Он слушает только ваш Discord-аккаунт и отвечает голосом выбранного персонажа.")}</p>
  <p class="muted">{uiText("Ответ слышен всему каналу. Для распознавания используются настройки Shelter, а текст разговора получает выбранная модель.")}</p>
  {#if !app.core?.running}
    <p class="muted">{uiText("Включите ядро Shelter, чтобы подключить бота.")}</p>
  {:else if status}
    {#if status.modelDestination === "network"}
      <p class="muted">{uiText("Текст разговора будет отправлен модели по сети.")}</p>
    {:else if status.modelDestination === "local"}
      <p class="muted">{uiText("Модель разговора работает на этом компьютере.")}</p>
    {:else if status.modelDestination === "disabled" || status.modelDestination === "unavailable"}
      <p class="muted">{uiText("Выберите рабочую модель разговора в настройках Shelter.")}</p>
    {/if}
    <div class="state" aria-live="polite">
      <strong>{(status.phase === "listening" && status.audioIssue ? uiText("Подключён, но звук недоступен")
        : status.phase === "connecting" && status.connectStep ? connecting[status.connectStep] : undefined)
        ?? phases[status.phase as keyof typeof phases] ?? phases.idle}</strong>
      {#if status.channel}<span data-i18n="off">{status.bot} · {status.channel}</span>{/if}
    </div>
    {#if active}
      <p class="muted">{uiText("Чтобы перебить ответ, начните говорить. Скажите «стоп», чтобы остановить ответ без новой просьбы.")}</p>
    {/if}
    <div class="buttons">
      {#if active}
        {#if status.turn}
          <button class="btn" disabled={busy} onclick={() => action("interrupt")}><Square size={15} />{uiText("Прервать ответ")}</button>
        {/if}
        <button class="btn" disabled={busy} onclick={() => action("leave")}><PhoneOff size={16} />{uiText("Отключить бота")}</button>
      {:else if !status.node && !status.managedNodeAvailable}
        <button class="btn" onclick={() => openUrl("https://nodejs.org/en/download").catch(toastError)}>{uiText("Установить Node.js 24.17 или новее")}</button>
        {#if status.nodeVersion}<span class="muted">Node.js {status.nodeVersion}</span>{/if}
      {:else if !status.node || !status.installed || status.phase === "installing"}
        <button class="btn primary" disabled={busy || status.phase === "installing"} onclick={() => action("install")}>
          {#if status.phase === "installing"}<LoaderCircle size={16} class="spin" />{/if}{uiText("Установить голосовой компонент")}
        </button>
      {:else}
        <button class="btn primary" disabled={busy || status.modelDestination === "disabled" || status.modelDestination === "unavailable"} onclick={() => action("join")}><Headphones size={16} />{uiText("Подключить к моему каналу")}</button>
      {/if}
    </div>
    {#if status.phase === "installing" && status.installStep}
      {#if status.installStep.stage === "download"}
        <p class="muted">{uiText("Скачиваю Node.js для Shelter…")}</p>
        {#if status.installStep.total}
          <progress value={status.installStep.done ?? 0} max={status.installStep.total} aria-label={uiText("Загрузка Node.js")}></progress>
        {/if}
      {:else if status.installStep.stage === "extract"}
        <p class="muted">{uiText("Распаковываю Node.js…")}</p>
      {:else}
        <p class="muted">{uiText("Устанавливаю библиотеки Discord…")}</p>
      {/if}
    {:else if !status.node && status.managedNodeAvailable}
      <p class="muted">{uiText("Shelter скачает Node.js в свою папку. Перезапуск системы не нужен.")}</p>
    {/if}
    {#if error || status.error}<p class="notice bad" role="alert">{uiText(error || status.error)}</p>{/if}
    {#if status.audioIssue}<p class="notice warn" role="status">{uiText(status.audioIssue)}</p>{/if}
    {#if status.timings && active}
      <details>
        <summary>{uiText("Время подготовки последнего ответа")}</summary>
        <dl>
          {#if status.timings.firstAudio != null}
            <div><dt>{uiText("Первый фрагмент готов")}</dt><dd>{status.timings.firstAudio} {uiText("мс")}</dd></div>
          {/if}
          <div><dt>{uiText("Распознавание")}</dt><dd>{status.timings.recognition} {uiText("мс")}</dd></div>
          <div><dt>{uiText("Модель")}</dt><dd>{status.timings.model} {uiText("мс")}</dd></div>
          <div><dt>{uiText("Озвучка")}</dt><dd>{status.timings.speech} {uiText("мс")}</dd></div>
        </dl>
      </details>
    {/if}
  {:else}
    <p class="muted" role="status">{uiText("Проверяю голосовой компонент…")}</p>
  {/if}
</section>

<style>
  .voice { margin-top: 16px; }
  h3 { display: flex; gap: 8px; align-items: center; }
  p { margin: 9px 0; }
  .state, .buttons { display: flex; gap: 10px; flex-wrap: wrap; margin-top: 12px; }
  .state span { color: var(--text-2); }
  details { margin-top: 12px; }
  summary { cursor: pointer; color: var(--text-2); }
  dl { display: flex; gap: 18px; flex-wrap: wrap; margin: 8px 0 0; }
  dd { margin: 2px 0 0; font-variant-numeric: tabular-nums; }
  progress { width: min(340px, 100%); accent-color: var(--accent); }
</style>
