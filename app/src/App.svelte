<script lang="ts">
  import { onMount } from "svelte";
  import { getCurrentWindow } from "@tauri-apps/api/window";
  import { app, init, stopPolling, toast, toastError, onThemeChange } from "./lib/store.svelte";
  import { errorText, on, type UpdateStatus } from "./lib/api";
  import { t as uiText } from "./lib/i18n.svelte";
  import TitleBar from "./components/TitleBar.svelte";
  import { applyTheme, watchSystemTheme } from "./lib/theme";
  import Dialog from "./components/Dialog.svelte";
  import GlassAtmosphere from "./components/GlassAtmosphere.svelte";
  import Onboarding from "./views/Onboarding.svelte";
  import Shell from "./views/Shell.svelte";
  import Toasts from "./components/Toasts.svelte";
  import TelegramDraft from "./components/TelegramDraft.svelte";

  let ready = $state(false);
  let startupError = $state("");

  onMount(() => {
    let closed = false;
    let disposeUpdate: (() => void) | undefined;
    let disposeUpdateError: (() => void) | undefined;
    let notifiedVersion: string | null = null;
    const stopWatching = watchSystemTheme();
    onThemeChange(applyTheme);
    void (async () => {
      try {
        await init();
        applyTheme();
      } catch (e) {
        if (!closed) {
          startupError = errorText(e) || uiText("Не удалось открыть профиль Shelter.");
          await getCurrentWindow().show();
        }
        return;
      }
      if (closed) { stopPolling(); return; }
      ready = true;
      if (!app.info?.minimized || !app.user.onboarded) void getCurrentWindow().show().catch(toastError);
      // Optional update events must not delay or block the main window.
      const [update, failure] = await Promise.allSettled([
        on<UpdateStatus>("updates:status", (status) => {
          if (status.automatic && status.phase === "ready" && status.version !== notifiedVersion) {
            notifiedVersion = status.version;
            toast("Обновление готово. Оно установится при выходе из Shelter через меню в трее.", "info");
          }
        }),
        on<string>("updates:error", toastError),
      ]);
      if (update.status === "fulfilled") disposeUpdate = update.value;
      if (failure.status === "fulfilled") disposeUpdateError = failure.value;
      if (closed) { disposeUpdate?.(); disposeUpdateError?.(); }
    })().catch(toastError);
    return () => { closed = true; stopPolling(); disposeUpdate?.(); disposeUpdateError?.(); stopWatching(); onThemeChange(undefined); };
  });
</script>

<GlassAtmosphere />
{#if startupError}
  <TitleBar>Shelter</TitleBar>
  <main class="startup-error card" role="alert">
    <h2>{uiText("Не удалось открыть профиль Shelter.")}</h2>
    <p>{startupError}</p>
    <button class="btn primary" onclick={() => window.location.reload()}>{uiText("Попробовать снова")}</button>
  </main>
{:else if ready}
  {#if app.setupWizard || (!app.user.onboarded && !app.setupDeferred)}
    <Onboarding />
  {:else}
    <Shell />
    <TelegramDraft />
  {/if}
{/if}
<Toasts />
<Dialog />

<style>
  .startup-error { max-width: 560px; margin: 12vh auto 0; padding: 24px; overflow-wrap: anywhere; }
  .startup-error p { margin: 12px 0 20px; color: var(--text-2); }
</style>
