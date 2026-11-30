<script lang="ts">
  import { onMount } from "svelte";
  import { Mic, Send } from "@lucide/svelte";
  import { t as uiText } from "../lib/i18n.svelte";
  import { api, on } from "../lib/api";
  import { app, toast } from "../lib/store.svelte";

  type Contact = { id: string; name: string; username: string; phone_tail?: string };
  type Draft = { id: string; text: string; contacts: Contact[]; locked: boolean; selected: string; sending: boolean; voiceArmed?: boolean };
  let dialog: HTMLDialogElement;
  let draft = $state<Draft | null>(null);
  let recipient = $state("");
  let text = $state("");
  let busy = $state(false);
  let error = $state("");
  let revision = 0;
  const editable = $derived(!!draft && !draft.locked && !draft.sending && !draft.voiceArmed && !busy);
  const sendable = $derived(!!draft && !draft.sending && !draft.voiceArmed && !busy && !!recipient && !!text.trim());

  onMount(() => {
    const subscription = on<{kind: string; error?: string}>("core:event", (event) => {
      if (event.kind === "telegram_draft" && !busy) { error = ""; void refresh(); }
      if (event.kind === "telegram_review_changed" && !busy) { error = event.error ?? ""; void refresh(); }
    });
    const connection = on<boolean>("core:connected", (connected) => { if (connected && !busy) void refresh(); });
    const visible = () => { if (!document.hidden && !busy) void refresh(); };
    document.addEventListener("visibilitychange", visible);
    if (app.core?.running) void refresh();
    return () => {
      ++revision;
      document.removeEventListener("visibilitychange", visible);
      void subscription.then((stop) => stop());
      void connection.then((stop) => stop());
    };
  });

  $effect(() => {
    if (!(draft?.voiceArmed || draft?.sending) || busy) return;
    const timer = setInterval(() => void refresh(), 1100);
    return () => clearInterval(timer);
  });

  async function refresh() {
    const version = ++revision;
    try {
      const result = await api.telegramAccount<{draft: Draft | null}>({op: "draft"});
      if (version !== revision) return;
      const next = result.draft;
      if (!next) { draft = null; dialog.close(); return; }
      if (next.id !== draft?.id || next.locked || next.voiceArmed) {
        text = next.text;
        recipient = next.selected || (next.contacts.length === 1 ? next.contacts[0].id : "");
      }
      draft = next;
      if (!dialog.open) dialog.showModal();
    } catch {
      // The core may be starting or reconnecting.
    }
  }

  async function reviewByVoice() {
    if (!draft || busy || (!draft.voiceArmed && (!sendable || draft.locked))) return;
    ++revision;
    busy = true;
    error = "";
    try {
      await api.telegramAccount({op: draft.voiceArmed ? "disarm-voice" : "arm-voice", id: draft.id, recipient, text});
      await refresh();
    } catch (e) { error = String(e); }
    finally { busy = false; }
  }

  async function finish(op: "discard" | "send") {
    if (!draft || busy || draft.sending) return;
    ++revision;
    busy = true;
    error = "";
    try {
      await api.telegramAccount({op, id: draft.id, recipient, text});
      draft = null;
      dialog.close();
      if (op === "send") toast("Сообщение отправлено в Telegram", "success");
    } catch (e) {
      error = String(e);
      await refresh();
    } finally { busy = false; }
  }

  function contactLabel(contact: Contact) {
    const detail = contact.username ? "@" + contact.username : contact.phone_tail ? "••••" + contact.phone_tail : "#" + contact.id;
    return [contact.name, detail].filter(Boolean).join(" · ");
  }
</script>

<dialog bind:this={dialog} aria-labelledby="telegram-draft-title" oncancel={(event) => { event.preventDefault(); void finish("discard"); }}>
  {#if draft}
    <header><Send size={19} /><h2 id="telegram-draft-title">{uiText("Сообщение в Telegram")}</h2></header>
    <form onsubmit={(e) => { e.preventDefault(); void finish("send"); }}>
      <label>{uiText("Получатель")}
        <select required bind:value={recipient} disabled={!editable}>
          <option value="" disabled>{uiText("Выберите контакт")}</option>
          {#each draft.contacts as contact (contact.id)}
            <option value={contact.id} data-i18n="off">{contactLabel(contact)}</option>
          {/each}
        </select>
      </label>
      <label>{uiText("Текст сообщения")}
        <textarea required maxlength={1600} rows={5} bind:value={text} readonly={!editable} data-i18n="off"></textarea>
      </label>
      {#if draft.voiceArmed}
        <p class="notice" role="status">{uiText("Скажите «Отправь черновик» для отправки или «Стоп» для выхода из голосового подтверждения.")}</p>
      {/if}
      {#if draft.locked && !draft.sending}
        <p class="notice warn">{uiText("Telegram пока не подтвердил отправку. Проверьте чат. Из этого окна можно повторить то же сообщение.")}</p>
      {/if}
      {#if error}<p class="notice bad" role="alert">{uiText(error)}</p>{/if}
      <div class="buttons">
        <button type="button" class="btn" disabled={busy || draft.sending} onclick={() => finish("discard")}>{uiText("Отмена")}</button>
        {#if !draft.locked}
          <button type="button" class="btn" disabled={busy || draft.sending || (!draft.voiceArmed && !sendable)} onclick={reviewByVoice}>
            <Mic size={15} />{uiText(draft.voiceArmed ? "Выключить голосовое подтверждение" : "Подтвердить голосом")}
          </button>
        {/if}
        <button class="btn primary" disabled={!sendable}><Send size={15} />{uiText(busy || draft.sending ? "Отправляю…" : draft.locked ? "Повторить отправку" : "Отправить")}</button>
      </div>
    </form>
  {/if}
</dialog>

<style>
  dialog { width: min(500px, 90vw); color: var(--text); background: var(--surface, #101a24); border: 1px solid var(--line); border-radius: 16px; padding: 22px; }
  dialog::backdrop { background: #03080cbc; }
  header { display: flex; gap: 10px; align-items: center; margin-bottom: 16px; }
  h2 { margin: 0; font-size: 19px; }
  form, label { display: grid; gap: 8px; }
  form { gap: 14px; }
  select, textarea { width: 100%; }
  textarea { min-height: 100px; resize: vertical; }
  .buttons { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
</style>
