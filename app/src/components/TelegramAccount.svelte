<script lang="ts">
  import { onMount } from "svelte";
  import { openUrl } from "@tauri-apps/plugin-opener";
  import { t as uiText } from "../lib/i18n.svelte";
  import { api, on, type SetupEvent } from "../lib/api";
  import { app, toastError } from "../lib/store.svelte";

  type State = {
    installed: boolean; needsProxySupport?: boolean; qrAvailable?: boolean;
    phase: "connected" | "code" | "password" | "qr" | "disconnected" | "unreadable"; account: string;
    qrImage?: string; qrExpiresAt?: number; qrError?: string;
  };
  let accountState = $state<State>();
  let busy = $state(false);
  let installing = $state(false);
  let error = $state("");
  let apiId = $state("");
  let apiHash = $state("");
  let phone = $state("");
  let code = $state("");
  let password = $state("");
  let method = $state<"qr" | "code">("qr");
  let now = $state(0);
  let polling = false;
  const useQr = $derived(accountState?.qrAvailable && method === "qr");

  onMount(() => {
    const subscription = on<SetupEvent>("setup:event", (event) => {
      if (!installing) return;
      if (event.component === "telegram-account" && event.status === "error") error = event.message || "";
      if (event.status === "finished") {
        installing = false;
        if (event.ok) void call("status");
      }
    });
    if (app.status) void call("status");
    return () => { void subscription.then((stop) => stop()); };
  });

  async function refreshQr() {
    const before = accountState;
    if (busy || polling || before?.phase !== "qr" || before.qrError) return;
    now = Date.now() / 1000;
    polling = true;
    try {
      const next = await api.telegramAccount<State>({op: "status"});
      if (!busy && accountState === before) accountState = next;
    } catch (e) {
      if (!busy && accountState === before) error = String(e);
    } finally {
      polling = false;
    }
  }

  $effect(() => {
    if (accountState?.phase !== "qr" || accountState.qrError) return;
    const timer = setInterval(() => void refreshQr(), 850);
    return () => clearInterval(timer);
  });

  async function call(op: string, input = {}) {
    error = "";
    busy = true;
    try {
      accountState = await api.telegramAccount<State>({ op, ...input });
      if (op === "start" || op === "start-qr") { apiHash = ""; phone = ""; }
    } catch (e) {
      error = String(e);
      if (op === "verify" || op === "disconnect") {
        try { accountState = await api.telegramAccount<State>({op:"status"}); } catch { /* Keep the original error. */ }
      }
    }
    finally { busy = false; code = ""; password = ""; }
  }

  async function install() {
    error = "";
    installing = true;
    try { await api.setupInstall(["telegram-account"]); }
    catch (e) { error = String(e); installing = false; }
  }
</script>

<section class="card account">
  <h3>{uiText("Личные сообщения Telegram")}</h3>
  <p class="muted">{uiText("Подключите свой аккаунт, чтобы Shelter мог подготовить сообщение контакту. Перед отправкой вы увидите имя и текст.")}</p>
  {#if !app.status}
    <p class="muted">{uiText("Включите ядро Shelter, чтобы подключить аккаунт.")}</p>
  {:else if !accountState}
    <button class="btn" disabled={busy} onclick={() => call("status")}>{uiText("Проверить подключение")}</button>
  {:else if accountState.phase === "unreadable"}
    <p class="notice bad">{uiText("Shelter не смог прочитать сохранённый сеанс Telegram.")}</p>
    <p class="muted">{uiText("Можно сбросить локальный сеанс и войти заново. Проверьте старый сеанс в разделе «Устройства» Telegram.")}</p>
    <button class="btn" disabled={busy} onclick={() => call("reset-unreadable")}>{uiText("Сбросить локальный сеанс")}</button>
  {:else if !accountState.installed}
    <button class="btn primary" disabled={installing} onclick={install}>{uiText(installing ? "Устанавливаю…" : "Установить компонент Telegram")}</button>
  {:else if accountState.needsProxySupport}
    <p class="muted">{uiText("Обновите компонент «Личные сообщения Telegram» для подключения через системный прокси.")}</p>
    <button class="btn primary" disabled={installing} onclick={install}>{uiText(installing ? "Устанавливаю…" : "Обновить компонент Telegram")}</button>
  {:else if accountState.phase === "connected"}
    <p aria-live="polite">{uiText("Подключён аккаунт")} <b data-i18n="off">{accountState.account}</b></p>
    <p class="muted">{uiText("Попробуйте сказать «Напиши в Телеграме Саше, что буду через десять минут».")}</p>
    <button class="btn" disabled={busy} onclick={() => call("disconnect")}>{uiText("Отключить аккаунт")}</button>
    <button class="btn ghost" disabled={busy} onclick={() => call("status")}>{uiText("Обновить состояние")}</button>
  {:else if accountState.phase === "qr"}
    {#if accountState.qrError}
      <p class="notice bad" role="alert">{uiText(accountState.qrError)}</p>
    {:else}
      <div class="qr">
        {#if accountState.qrImage && (accountState.qrExpiresAt ?? 0) > now}
          <img src={accountState.qrImage} alt={uiText("QR-код входа в Telegram")} />
        {:else}
          <p role="status">{uiText("Получаю QR-код…")}</p>
        {/if}
        <div>
          <p>{uiText("В Telegram на телефоне откройте «Настройки → Устройства → Подключить устройство» и отсканируйте код.")}</p>
          <p class="muted">{uiText("Код обновляется автоматически. Если Telegram попросит пароль, Shelter покажет поле ввода.")}</p>
        </div>
      </div>
    {/if}
    <button class="btn" disabled={busy} onclick={() => call("cancel-login")}>{uiText("Отмена")}</button>
  {:else if accountState.phase === "code" || accountState.phase === "password"}
    <form onsubmit={(e) => { e.preventDefault(); void call("verify", {code, password}); }}>
      {#if accountState.phase === "code"}
        <label class="field">{uiText("Код входа из Telegram")}<input required autocomplete="one-time-code" inputmode="numeric" bind:value={code} /></label>
      {:else}
        <label class="field">{uiText("Пароль двухэтапной аутентификации")}<input required type="password" autocomplete="off" bind:value={password} /></label>
      {/if}
      <div class="buttons">
        <button class="btn" type="button" disabled={busy} onclick={() => call("cancel-login")}>{uiText("Отмена")}</button>
        <button class="btn primary" disabled={busy}>{uiText("Войти")}</button>
      </div>
    </form>
  {:else}
    <p class="muted">{uiText("В разделе API development tools создайте приложение и скопируйте его API ID и API Hash.")}</p>
    <button class="btn" onclick={() => openUrl("https://my.telegram.org/apps").catch(toastError)}>{uiText("Получить данные приложения Telegram")}</button>
    {#if accountState.qrAvailable}
      <div class="buttons methods">
        <button class="btn" class:primary={method === "qr"} aria-pressed={method === "qr"} disabled={busy} onclick={() => method = "qr"}>{uiText("QR-код")}</button>
        <button class="btn" class:primary={method === "code"} aria-pressed={method === "code"} disabled={busy} onclick={() => method = "code"}>{uiText("Код входа")}</button>
      </div>
    {:else}
      <p class="muted">{uiText("Обновите компонент Telegram, чтобы войти по QR-коду.")}</p>
      <button class="btn" disabled={busy || installing} onclick={install}>{uiText(installing ? "Устанавливаю…" : "Обновить компонент Telegram")}</button>
    {/if}
    <form onsubmit={(e) => {
      e.preventDefault();
      void call(useQr ? "start-qr" : "start", {api_id:apiId, api_hash:apiHash, ...(useQr ? {} : {phone})});
    }}>
      <div class="fields">
        <label class="field">API ID<input required inputmode="numeric" bind:value={apiId} /></label>
        <label class="field">API Hash<input required type="password" autocomplete="off" bind:value={apiHash} /></label>
        {#if !useQr}<label class="field">{uiText("Номер телефона")}<input required type="tel" placeholder="+7…" bind:value={phone} /></label>{/if}
      </div>
      <button class="btn primary" disabled={busy || installing}>{uiText(useQr ? "Показать QR-код" : "Запросить код")}</button>
    </form>
  {/if}
  {#if busy}<p class="muted" role="status">{uiText("Подключаюсь к Telegram…")}</p>{/if}
  {#if error}<p class="notice bad" role="alert">{uiText(error)}</p>{/if}
</section>

<style>
  .account { margin-top: 16px; }
  .account p { margin: 8px 0 12px; }
  form, .fields { display: grid; gap: 10px; margin-top: 12px; }
  .fields { grid-template-columns: repeat(auto-fit, minmax(155px, 1fr)); }
  .field { display: grid; gap: 6px; min-width: 0; }
  form > .btn { justify-self: start; }
  .buttons { display: flex; gap: 8px; }
  .methods { margin-top: 12px; }
  .qr { display: flex; flex-wrap: wrap; align-items: center; gap: 16px; margin: 14px 0; }
  .qr img { display: block; width: min(220px, 100%); height: auto; image-rendering: pixelated; }
  .qr div { flex: 1 1 230px; }
</style>
