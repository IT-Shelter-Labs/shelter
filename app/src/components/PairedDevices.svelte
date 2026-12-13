<script lang="ts">
  import { t as uiText, locale } from "../lib/i18n.svelte";

  // Сопряжённые устройства: одноразовый код, список, отзыв доступа.
  import { onMount } from "svelte";
  import { KeyRound, QrCode, Smartphone, Send, Ban } from "@lucide/svelte";
  import { invoke } from "@tauri-apps/api/core";
  import { app, toast, toastError } from "../lib/store.svelte";
  import { ask } from "../lib/dialog.svelte";

  let { kind = "phone" }: { kind?: "phone" | "telegram" } = $props();
  type Device = { id: string; name: string; kind: string; revoked: boolean; created: number; last_seen: number };
  let list = $state<Device[]>([]);
  type Endpoint = { endpoint: string; adapter: string; qrImage: string };
  type PairCode = { code: string; expires: number; endpoints?: Endpoint[] };
  let code = $state<(PairCode & { until: number }) | null>(null);
  let picked = $state("");
  let secureEndpoint = $state("");
  let busy = $state(false);
  let pairError = $state("");
  let noEndpoint = $state<"" | "loopback" | "no-lan">("");
  const endpoint = $derived(code?.endpoints?.find((item) => item.endpoint === picked) ?? code?.endpoints?.[0]);
  let now = $state(Date.now());
  async function copyPairing() {
    if (!endpoint || !code || code.until <= Date.now()) return;
    try {
      const url = encodeURIComponent(endpoint.endpoint);
      await navigator.clipboard.writeText(`shelter://pair?v=1&endpoint=${url}&code=${code.code}`);
      toast(uiText("Ссылка скопирована. Вставьте её в Shelter на своём телефоне."), "success");
    } catch (error) { toastError(error); }
  }

  async function load() {
    if (!app.status) return;
    try { list = (await invoke<{ devices: Device[] }>("core_post", { path: "/api/companion", body: { op: "list" } })).devices; }
    catch (e) { toastError(e); }
  }
  onMount(() => {
    load();
    const t = setInterval(() => (now = Date.now()), 1000);
    return () => clearInterval(t);
  });
  async function newCode() {
    if (busy) return;
    busy = true;
    pairError = "";
    noEndpoint = "";
    code = null;
    try {
      const body = kind === "phone" ? { op: "phone-code", https: secureEndpoint.trim() } : { op: "code" };
      const r = await invoke<PairCode | { reason: "loopback" | "no-lan" }>("core_post", { path: "/api/companion", body });
      if ("reason" in r) noEndpoint = r.reason;
      else {
        code = { ...r, until: Date.now() + r.expires * 1000 };
        picked = r.endpoints?.[0]?.endpoint ?? "";
      }
      await load();
    } catch (e) { pairError = String(e); }
    finally { busy = false; }
  }
  async function revoke(d: Device) {
    if ((await ask({ title: "Отозвать доступ?", text: `«${d.name}» больше не сможет ничего выполнять. Вернуть — только новым сопряжением.`, ok: "Отозвать", danger: true })) !== "ok") return;
    try { await invoke("core_post", { path: "/api/companion", body: { op: "revoke", id: d.id } }); toast("Доступ отозван", "success"); load(); }
    catch (e) { toastError(e); }
  }
  const mine = $derived(list.filter((d) => (kind === "telegram" ? d.kind === "telegram" : d.kind !== "telegram")));
  const seen = (t: number) => (t ? new Date(t * 1000).toLocaleString((locale.language === "ru" ? "ru-RU" : "en-US"), { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—");
</script>

{#if !app.status}
  <p class="dim">{uiText("Включите Джарвиса, чтобы подключать устройства.")}</p>
{:else}
  {#if kind === "phone"}
    <p>{uiText("На телефоне откройте Shelter → ПК → Подключить по QR → Сканировать QR с ПК. Телефон и ПК должны быть в одной домашней сети. ПК можно подключить к роутеру кабелем.")}</p>
    <details class="advanced">
      <summary>{uiText("Использовать настроенный HTTPS-адрес")}</summary>
      <label>{uiText("HTTPS-адрес пульта")}<input type="url" autocomplete="off" placeholder="https://jarvis.example.com" bind:value={secureEndpoint} /></label>
      <p class="dim small">{uiText("Указывайте только HTTPS-адрес своего пульта. Код и ключ телефона будут переданы на этот адрес.")}</p>
    </details>
  {/if}
  {#if pairError}<p class="notice bad" role="alert">{uiText(pairError)}</p>{/if}
  {#if noEndpoint}
    <p class="notice warn" role="status">{uiText(noEndpoint === "loopback"
      ? "Пульт доступен только на ПК. Выберите «Из домашней сети» выше и примените настройки."
      : "У ПК нет доступного адреса домашней сети. Проверьте подключение к роутеру или укажите HTTPS-адрес.")}</p>
  {/if}
  <div class="pair">
    <button class="btn" class:primary={kind === "phone"} disabled={busy} onclick={newCode}>
      {#if kind === "phone"}<QrCode size={16} />{uiText("Показать QR и код")}{:else}<KeyRound size={14} />{uiText(" Получить код")}{/if}
    </button>
    {#if code && code.until > now}
      <span class="code mono" aria-label={uiText("Код сопряжения")}>{uiText(code.code.slice(0, 3))} {uiText(code.code.slice(3))}</span>
      <span class="dim small">{uiText("ещё ")}{uiText(Math.ceil((code.until - now) / 1000))}{uiText(" с · ")}{uiText(kind === "telegram" ? "отправьте боту «/start " + code.code + "»" : "введите на телефоне")}</span>
    {/if}
  </div>
  {#if kind === "phone" && code && code.until > now}
    {#if endpoint}
      {#if (code.endpoints?.length ?? 0) > 1}
        <label class="endpoint">{uiText("Адрес для подключения")}
          <select bind:value={picked}>
            {#each code.endpoints ?? [] as option (option.endpoint)}
              <option value={option.endpoint}>{option.adapter} · {option.endpoint}</option>
            {/each}
          </select>
        </label>
      {/if}
      {#if endpoint.qrImage}
        <img class="pair-qr" src={endpoint.qrImage} alt={uiText("QR-код для сопряжения Android с этим компьютером")} />
      {:else}
        <p class="notice warn">{uiText("Генератор QR недоступен. Используйте адрес и ручной код.")}</p>
      {/if}
      <p class="dim small">{uiText("Для ручного подключения:")} <span class="mono">{endpoint.endpoint}</span></p>
      <button class="btn" onclick={copyPairing}>{uiText("Скопировать ссылку для телефона")}</button>
      <p class="dim small">{uiText("В ссылке есть одноразовый код. Не передавайте её другим людям.")}</p>
      <p class="dim small">{uiText("Не подключается? Проверьте общую сеть, гостевой режим Wi-Fi и разрешение для пульта в брандмауэре Windows.")}</p>
    {/if}
  {/if}
  <ul>
    {#each mine as d (d.id)}
      <li class:revoked={d.revoked}>
        {#if d.kind === "telegram"}<Send size={14} />{:else}<Smartphone size={14} />{/if}
        <span class="name">{d.name}</span>
        <span class="dim small">{uiText(d.revoked ? "отозван" : `был на связи: ${seen(d.last_seen)}`)}</span>
        {#if !d.revoked}<button class="btn ghost sm danger" onclick={() => revoke(d)}><Ban size={13} />{uiText(" Отозвать")}</button>{/if}
      </li>
    {:else}
      <li class="dim">{uiText("Пока ничего не подключено.")}</li>
    {/each}
  </ul>
{/if}

<style>
  .pair-qr { display: block; width: min(212px, 100%); height: auto; margin: 10px 0; image-rendering: pixelated; }
  .endpoint, .advanced label { display: grid; gap: 5px; max-width: 520px; }
  .advanced { margin: 10px 0; }
  .advanced summary { cursor: pointer; color: var(--text-2); }
  .advanced label { margin-top: 8px; }
  .pair { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin: 6px 0 10px; }
  .code { font-size: 24px; font-weight: 700; letter-spacing: 0.12em; color: var(--accent-2); }
  ul { list-style: none; padding: 0; margin: 0; }
  li { display: flex; align-items: center; gap: 8px; padding: 6px 0; border-bottom: 1px solid var(--line); }
  li:last-child { border-bottom: none; }
  li.revoked { opacity: 0.55; }
  .name { flex: 1; font-weight: 600; }
  .small { font-size: 12.5px; }
</style>
