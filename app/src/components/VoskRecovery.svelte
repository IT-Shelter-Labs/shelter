<script lang="ts">
  import { openUrl } from "@tauri-apps/plugin-opener";
  import { api } from "../lib/api";
  import { open } from "../lib/fileDialogs";
  import { t as uiText } from "../lib/i18n.svelte";
  import { toastError } from "../lib/store.svelte";

  let { disabled = false, onArchive }: { disabled?: boolean; onArchive: (path: string) => void } = $props();
  const archive = "https://huggingface.co/rhasspy/vosk-models/resolve/e7ac2109d134b5f2404ba95389b2fb51916d4cab/ru/vosk-model-small-ru-0.22.zip";

  async function chooseArchive() {
    try {
      const path = await open({ title: "Выберите архив Vosk", filters: [{ name: "ZIP-архив", extensions: ["zip"] }] });
      if (typeof path === "string" && !disabled) onArchive(path);
    } catch (error) { toastError(error); }
  }
</script>

<p class="muted">{uiText("Скачайте ZIP-архив Vosk и выберите его здесь. Распаковывать архив не нужно.")}</p>
<div class="buttons">
  <button class="btn sm" onclick={() => openUrl(archive).catch(toastError)}>{uiText("Скачать архив Vosk")}</button>
  <button class="btn sm" {disabled} onclick={chooseArchive}>{uiText("Выбрать скачанный архив")}</button>
  <button class="btn sm" onclick={() => api.open("downloads").catch(toastError)}>{uiText("Открыть папку загрузок")}</button>
</div>

<style>
  p { margin: 0 0 7px; font-size: 12px; }
  .buttons { display: flex; flex-wrap: wrap; gap: 6px; }
</style>
