<script lang="ts">
  import { onMount } from "svelte";
  import { getCurrentWindow } from "@tauri-apps/api/window";
  import { app, init, stopPolling, toast, toastError, onThemeChange } from "./lib/store.svelte";
  import { on, type UpdateStatus } from "./lib/api";
  import { applyTheme, watchSystemTheme } from "./lib/theme";
  import Dialog from "./components/Dialog.svelte";
  import GlassAtmosphere from "./components/GlassAtmosphere.svelte";
  import Onboarding from "./views/Onboarding.svelte";
  import Shell from "./views/Shell.svelte";
  import Toasts from "./components/Toasts.svelte";
  import TelegramDraft from "./components/TelegramDraft.svelte";

  let ready = $state(false);

  onMount(() => {
    let closed = false;
    let disposeUpdate: (() => void) | undefined;
    let disposeUpdateError: (() => void) | undefined;
    let notifiedVersion: string | null = null;
    const stopWatching = watchSystemTheme();
    onThemeChange(applyTheme);
    void (async () => {
      try { await init(); }
      catch (e) { app.connectionError = String(e); toastError(e); }
      if (closed) { stopPolling(); return; }
      const [offUpdate, offError] = await Promise.all([
        on<UpdateStatus>("updates:status", (status) => {
          if (status.automatic && status.phase === "ready" && status.version !== notifiedVersion) {
            notifiedVersion = status.version;
            toast("Обновление готово. Оно установится при выходе из Shelter через меню в трее.", "info");
          }
        }),
        on<string>("updates:error", toastError),
      ]);
      if (closed) { offUpdate(); offError(); return; }
      disposeUpdate = offUpdate;
      disposeUpdateError = offError;
      applyTheme();
      ready = true;
      if (!app.info?.minimized || !app.user.onboarded) await getCurrentWindow().show();
    })().catch(toastError);
    return () => { closed = true; stopPolling(); disposeUpdate?.(); disposeUpdateError?.(); stopWatching(); onThemeChange(undefined); };
  });
</script>

<GlassAtmosphere />
{#if ready}
  {#if app.setupWizard || (!app.user.onboarded && !app.setupDeferred)}
    <Onboarding />
  {:else}
    <Shell />
    <TelegramDraft />
  {/if}
{/if}
<Toasts />
<Dialog />
