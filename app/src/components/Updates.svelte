<script lang="ts">
  import { onMount } from "svelte";
  import { openUrl } from "@tauri-apps/plugin-opener";
  import { Download, RefreshCw } from "@lucide/svelte";
  import { api, on, type UpdateStatus } from "../lib/api";
  import { t as uiText } from "../lib/i18n.svelte";
  import { ask } from "../lib/dialog.svelte";
  import { app, saveNow, toastError } from "../lib/store.svelte";
  import Setting from "./Setting.svelte";
  import Toggle from "./Toggle.svelte";

  let status = $state<UpdateStatus | null>(null);
  let busy = $state(false);
  let changing = $state(false);
  const working = $derived(busy || status?.phase === "checking" || status?.phase === "downloading" || status?.phase === "installing");
  const percent = $derived(status?.total ? Math.floor(status.downloaded * 100 / status.total) : 0);
  const phases: Record<UpdateStatus["phase"], string> = {
    idle: "", checking: "Проверяю GitHub…", current: "У вас актуальная версия.",
    available: "Доступна новая версия", downloading: "Скачиваю обновление…",
    ready: "Обновление скачано и проверено.", installing: "Устанавливаю обновление…", error: "",
  };

  onMount(() => {
    let closed = false;
    let dispose: (() => void) | undefined;
    void (async () => {
      const remove = await on<UpdateStatus>("updates:status", (value) => { status = value; });
      if (closed) { remove(); return; }
      dispose = remove;
      const value = await api.updateStatus();
      if (!closed) status ??= value;
    })().catch(toastError);
    return () => { closed = true; dispose?.(); };
  });

  async function action(run: () => Promise<unknown>) {
    busy = true;
    try { await run(); }
    catch (error) { toastError(error); }
    finally { busy = false; }
  }

  async function setAutomatic(value: boolean) {
    changing = true;
    try { status = await api.updateAutomatic(value); }
    catch (error) { toastError(error); }
    finally { changing = false; }
  }

  async function install() {
    if (await ask({
      title: "Перезапустить Shelter для обновления?",
      text: "Активная работа будет остановлена. Настройки и данные сохранятся.",
      ok: "Установить и перезапустить",
    }) !== "ok") return;
    await action(async () => {
      await saveNow();
      await api.updateInstall();
    });
  }

  async function reset() {
    if (await ask({
      title: "Начать с чистого профиля?",
      text: "Shelter перезапустится и откроет мастер настройки. Текущая конфигурация, память, разговоры и персонажи будут перенесены в резервную папку.",
      ok: "Сбросить профиль", danger: true,
    }) !== "ok") return;
    await action(async () => {
      await saveNow();
      await api.resetProfile();
    });
  }
</script>

<section class="card">
  <div class="caps">{uiText("Обновления Shelter")}</div>
  <Setting title={uiText("Версия приложения")} hint={app.info?.version ?? ""}>
    {#if status?.supported}
      <button class="btn" disabled={working || status.phase === "ready"} onclick={() => action(async () => { status = await api.updateCheck(); })}>
        <RefreshCw size={15} />{uiText("Проверить обновления")}
      </button>
    {:else if status}
      <button class="btn" onclick={() => openUrl("https://github.com/IT-Shelter-Labs/shelter/releases").catch(toastError)}>
        {uiText("Открыть выпуски GitHub")}
      </button>
    {/if}
  </Setting>
  {#if status?.supported}
    <Setting title={uiText("Автообновления")} hint={uiText("Shelter скачивает обновления в фоне и устанавливает их при выходе через меню в трее.")}>
      <Toggle label={uiText("Автообновления")} checked={status.automatic} disabled={changing || status.phase === "installing"} onchange={setAutomatic} />
    </Setting>
    {#if status.phase !== "idle"}
      <div class="update-state" aria-live="polite">
        {#if status.phase === "error"}<p>{uiText(status.error)}</p>
        {:else}<p>{uiText(phases[status.phase])} {status.version ?? ""}</p>{/if}
        {#if status.phase === "downloading"}<progress aria-label={uiText("Скачиваю обновление…")} value={percent} max="100"></progress> {percent}%{/if}
        {#if status.phase === "available"}
          <button class="btn primary" disabled={working} onclick={() => action(async () => { status = await api.updateDownload(); })}><Download size={15} />{uiText("Скачать обновление")}</button>
        {:else if status.phase === "ready"}
          <button class="btn primary" disabled={working} onclick={install}>{uiText("Установить и перезапустить")}</button>
        {/if}
      </div>
    {/if}
    <Setting title={uiText("Сброс профиля")} hint={uiText("Запустите настройку с чистого профиля. Предыдущие данные сохранятся в резервной папке.")}>
      <button class="btn" disabled={working} onclick={reset}>{uiText("Сбросить профиль")}</button>
    </Setting>
  {:else if status}
    <p class="dim">{uiText("Обновление из приложения доступно в установленном Shelter.")}</p>
  {/if}
</section>

<style>
  .update-state { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 8px 0 14px; }
  .update-state p { margin: 0; color: var(--text-2); }
  progress { accent-color: var(--accent); }
</style>
