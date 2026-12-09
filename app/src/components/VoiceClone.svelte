<script lang="ts">
  import { t as uiText } from "../lib/i18n.svelte";

  import { onMount, onDestroy } from "svelte";
  import { open as openFile } from "../lib/fileDialogs";
  import { Download, Mic, FolderOpen, Volume2, LoaderCircle, Check, ShieldAlert } from "@lucide/svelte";
  import { app, get, set, saveNow, toast, toastError, navigate } from "../lib/store.svelte";
  import { api, on, type SetupEvent } from "../lib/api";
  import { previewClone } from "../lib/voicePreview";

  // Фирменный голос: установка (~5 ГБ) -> образец голоса -> прослушать.
  let { compact = false }: { compact?: boolean } = $props();

  let installed = $state<boolean | null>(null);
  let installing = $state(false);
  let progress = $state({ pct: 0, text: "" });
  let recording = $state(0); // секунд до конца записи
  let importing = $state(false);
  let applying = $state(false);
  let phase = $state("");
  let previewError = $state("");
  let unlisten: (() => void) | undefined;

  const PHRASE = "Добрый вечер. Все системы работают в штатном режиме, погода сегодня отличная, а задачи на день уже готовы. Чем могу быть полезен?";
  const sample = $derived(get<string>("tts.clone.reference", ""));
  const sampleText = $derived(get<string>("tts.clone.reference_text", ""));
  const characterSample = $derived(!!app.status?.persona?.id && app.status.persona.id !== "jarvis");
  const cloneSelected = $derived(get("tts.engine") === "clone" || get("tts.engine", "auto") === "auto" && app.status?.voice === "clone");
  const phaseText: Record<string, string> = {
    checking: "Проверяю голос…", repairing: "Восстанавливаю компонент голоса…",
    downloading: "Скачиваю модель голоса…", loading: "Загружаю голос…",
  };

  onMount(async () => {
    installed = !!(await api.setupCheck().catch(() => ({}) as any)).clone?.ok;
    unlisten = await on<SetupEvent>("setup:event", (e) => {
      if (!installing || (e.component !== "clone" && e.component !== "jarvis-voice" && e.status !== "finished")) return;
      if (e.stage === "download" && e.total) progress = { pct: Math.min(100, Math.round(((e.done ?? 0) / e.total) * 100)), text: `модель голоса: ${((e.done ?? 0) / 1073741824).toFixed(1)} из ${(e.total / 1073741824).toFixed(1)} ГБ` };
      else if (e.text) progress = { ...progress, text: e.text };
      else if (e.stage) progress = { ...progress, text: e.stage === "extract" ? "распаковка…" : e.stage };
      if (e.status === "error") toastError(e.message);
      if (e.status === "finished") {
        installing = false;
        api.setupCheck().then((c: any) => (installed = !!c.clone?.ok));
        if (e.ok) {
          toast("Фирменный голос установлен", "success");
        }
      }
    });
  });
  onDestroy(() => unlisten?.());

  function install() {
    installing = true;
    progress = { pct: 0, text: "готовлю…" };
    const adapter = get<string>("tts.clone.jarvis_adapter", "");
    const components = adapter === "models/voices/jarvis/shelter-v4" ? ["clone", "jarvis-voice"] : ["clone"];
    api.setupInstall(components).catch((e) => {
      installing = false;
      toastError(e);
    });
  }

  async function useSample(r: { path: string; text: string; seconds: number }) {
    set("tts.clone.reference", r.path, cloneSelected);
    set("tts.clone.reference_text", r.text, cloneSelected);
    await saveNow();
    toast(`Образец готов: ${r.seconds} с`, "success");
  }

  async function record() {
    recording = 10;
    const timer = setInterval(() => (recording = Math.max(0, recording - 1)), 1000);
    try {
      await useSample(await api.voiceRecord(10));
    } catch (e) {
      toastError(e);
    } finally {
      clearInterval(timer);
      recording = 0;
    }
  }

  async function pick() {
    const path = await openFile({ multiple: false, filters: [{ name: "Аудио", extensions: ["wav", "mp3", "flac", "ogg"] }] });
    if (!path) return;
    importing = true;
    try {
      await useSample(await api.voiceImport(path as string));
    } catch (e) {
      toastError(e);
    } finally {
      importing = false;
    }
  }

  async function listen() {
    applying = true;
    phase = "checking";
    previewError = "";
    try {
      const changed = !cloneSelected;
      if (changed) set("tts.engine", "clone");
      await previewClone("Добрый день, сэр. Все системы в норме. Чем могу помочь?", changed, (value) => phase = value);
    } catch (e) {
      previewError = String(e);
    } finally {
      applying = false;
    }
  }
</script>

<div class="clone" class:compact>
  {#if installed === null}
    <LoaderCircle class="spin" size={18} />
  {:else if !installed}
    <p class="muted">{uiText("Голос персонажа читает новые ответы, сохраняя тембр записи. Для установки нужны видеокарта NVIDIA от 8 ГБ и около 5 ГБ загрузки.")}</p>
    {#if installing}
      <div class="bar"><div style="width:{progress.pct}%"></div></div>
      <div class="mono note">{uiText(progress.text)}</div>
    {:else}
      <button class="btn" onclick={install}><Download size={15} />{uiText(" Установить фирменный голос")}</button>
    {/if}
  {:else}
    {#if characterSample}
      <p class="dim note">{uiText("Qwen использует образец активного персонажа. Его можно изменить в разделе «Персонаж».")}</p>
    {/if}
    <div class="row-btns">
      {#if characterSample}
        <button class="btn" onclick={() => navigate("persona")}>{uiText("Открыть персонажей")}</button>
      {:else}
      <button class="btn" disabled={!!recording || importing || applying || !app.status} onclick={record}>
        {#if recording}<span class="rec"></span>{uiText(" Читайте… ")}{uiText(recording)}{:else}<Mic size={15} />{uiText(" Записать свой голос")}{/if}
      </button>
      <button class="btn" disabled={!!recording || importing || applying || !app.status} onclick={pick}>
        {#if importing}<LoaderCircle class="spin" size={15} />{:else}<FolderOpen size={15} />{/if}{uiText(" Выбрать запись\n      ")}</button>
      {/if}
      <button class="btn primary" disabled={((characterSample || !sample) && !app.status?.persona_sample && !get("tts.clone.speaker")) || applying || !!recording || importing || !app.core?.running} onclick={listen}>
        {#if applying}<LoaderCircle class="spin" size={15} />{uiText(phaseText[phase] ?? phaseText.checking)}{:else}<Volume2 size={15} />{uiText(cloneSelected ? "Прослушать Qwen" : "Включить Qwen и прослушать")}{/if}
      </button>
    </div>
    {#if recording}
      <div class="phrase">«{uiText(PHRASE)}»</div>
    {/if}
    {#if sample && !characterSample}
      <label class="field">
        <span><Check size={13} />{uiText(" Образец: ")}{uiText(sample)}{uiText(". Текст образца (поправьте, если распознан с ошибкой):")}</span>
        <textarea rows="2" value={sampleText} onchange={(e) => set("tts.clone.reference_text", (e.target as HTMLTextAreaElement).value.trim())}></textarea>
      </label>
    {:else if app.status?.persona_sample}
      <p class="dim note">{uiText("У активного персонажа есть готовый образец голоса.")}</p>
    {:else if !characterSample}
      <p class="dim note">{uiText("Запишите 10 секунд своей речи или выберите запись 5–15 секунд чистого голоса без музыки.")}</p>
    {/if}
    {#if previewError}
      <p class="note" role="alert">{uiText(previewError)}</p>
      <div><button class="btn sm" onclick={() => api.open("voice-log").catch(toastError)}>{uiText("Открыть журнал голоса")}</button></div>
    {/if}
    <p class="rights"><ShieldAlert size={13} />{uiText(" Используйте только свой голос или голос, на который у вас есть разрешение.")}</p>
  {/if}
</div>

<style>
  .clone {
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding: 8px 0 4px;
  }
  .row-btns {
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
  }
  .bar {
    height: 8px;
    border-radius: 4px;
    background: #061219;
    overflow: hidden;
  }
  .bar div {
    height: 100%;
    background: linear-gradient(90deg, #1b7fa3, #7fe6ff);
    transition: width 400ms;
  }
  .note {
    font-size: 12px;
    color: var(--text-2);
  }
  .phrase {
    padding: 12px 14px;
    border-radius: 12px;
    border: 1px solid rgba(255, 182, 72, 0.4);
    background: rgba(255, 182, 72, 0.06);
    color: #ffd8a0;
    font-size: 15px;
  }
  .rec {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: var(--bad);
    animation: blink 1s infinite;
  }
  @keyframes blink {
    50% {
      opacity: 0.25;
    }
  }
  .field {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .field span {
    display: flex;
    align-items: center;
    gap: 6px;
    color: var(--ok);
    font-size: 12.5px;
  }
  textarea {
    width: 100%;
  }
  .rights {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 12px;
    color: var(--text-3);
  }
</style>
