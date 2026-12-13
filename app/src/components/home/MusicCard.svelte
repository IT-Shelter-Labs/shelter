<script lang="ts">
  import { Film, Music2, Pause, Play, SkipBack, SkipForward, Volume2, VolumeX } from "@lucide/svelte";
  import { onMount } from "svelte";
  import { api, type MediaItem } from "../../lib/api";
  import { t as uiText } from "../../lib/i18n.svelte";
  import { poll } from "../../lib/poll";
  import { app, toastError } from "../../lib/store.svelte";

  const STATUS_INTERVAL_MS = 3000;
  const MAX_ARTWORK_RETRY_MS = 30_000;
  type ArtworkRequest = Pick<MediaItem, "key" | "source"> & {
    pending: boolean;
    retryAt: number;
    retryDelay: number;
  };

  let now = $state<MediaItem | null>(null);
  let clock = $state(0);
  let sampledAt = $state(0);
  let busy = $state(false);
  let previewSeek = $state<number | null>(null);
  let previewVolume = $state<number | null>(null);
  let artwork = $state("");
  let wideArt = $state(false);
  let artworkRequest: ArtworkRequest | null = null;
  let requestId = 0;
  let destroyed = false;
  const volumeLabel = $derived(now?.volume?.scope === "application" ? "Громкость приложения"
    : now?.volume?.scope === "player" ? "Громкость плеера" : "Громкость системы");
  const position = $derived.by(() => {
    const timeline = now?.timeline;
    if (!timeline) return 0;
    if (previewSeek !== null) return Math.min(previewSeek, timeline.duration);
    if (!now?.playing) return timeline.position;
    const elapsed = Math.max(0, Math.min(clock - sampledAt, STATUS_INTERVAL_MS)) / 1000;
    const limit = Math.max(timeline.position, timeline.duration - 0.001);
    return Math.min(timeline.position + elapsed * timeline.rate, limit);
  });

  function refreshArtwork(item: MediaItem | null) {
    if (item?.key !== artworkRequest?.key || item?.source !== artworkRequest?.source) {
      artwork = "";
      wideArt = false;
      artworkRequest = item?.key && item.source ? {
        key: item.key, source: item.source, pending: false, retryAt: 0, retryDelay: STATUS_INTERVAL_MS,
      } : null;
    }
    const request = artworkRequest;
    const time = performance.now();
    if (!item?.has_artwork || !request || request.pending || artwork || time < request.retryAt) return;
    // The player can publish metadata before its artwork stream is readable.
    request.pending = true;
    request.retryAt = time + request.retryDelay;
    request.retryDelay = Math.min(request.retryDelay * 2, MAX_ARTWORK_RETRY_MS);
    void api.mediaArtwork(request).then(({ artwork: image }) => {
      if (!destroyed && artworkRequest === request && image?.startsWith("data:image/")) artwork = image;
    }).catch(() => {
      // The status poll retries without blocking playback controls.
    }).finally(() => { request.pending = false; });
  }

  async function refresh() {
    const id = ++requestId;
    const item = app.status ? (await api.media()).playing : null;
    if (destroyed || id !== requestId) return;
    if (item?.key !== now?.key || item?.source !== now?.source) {
      previewSeek = null;
      previewVolume = null;
    }
    if (!item?.timeline) previewSeek = null;
    now = item;
    clock = sampledAt = performance.now();
    refreshArtwork(item);
  }

  onMount(() => {
    const stopPoll = poll(() => busy ? undefined : refresh(), STATUS_INTERVAL_MS);
    const stopClock = poll(() => {
      if (now?.playing && now.timeline) clock = performance.now();
    }, 250);
    return () => { destroyed = true; stopPoll(); stopClock(); };
  });

  async function press(action: string, value?: number) {
    if (!now || busy) return;
    busy = true;
    ++requestId;
    try {
      const {ok} = await api.mediaControl(action, now, value);
      if (!ok) throw new Error(uiText("Плеер не выполнил команду"));
      await refresh();
    } catch (error) {
      if (!destroyed) toastError(error);
    } finally {
      busy = false;
      previewSeek = null;
      previewVolume = null;
    }
  }

  function time(value: number) {
    const seconds = Math.max(0, Math.floor(value));
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor(seconds / 60) % 60;
    const padded = (part: number) => String(part).padStart(2, "0");
    return hours ? `${hours}:${padded(minutes)}:${padded(seconds % 60)}` : `${minutes}:${padded(seconds % 60)}`;
  }
</script>

{#if !now}
  <p class="empty dim"><Film size={16} />{uiText("Запустите видео или музыку. Здесь появится плеер, если он доступен системе.")}</p>
{:else}
  <div class="player">
    <div class="track">
      <div class="cover" class:wide={wideArt}>
        {#if artwork}
          {#key artwork}
            <img src={artwork} alt="" onerror={() => { artwork = ""; wideArt = false; }}
              onload={({ currentTarget }) => {
                const { naturalWidth, naturalHeight } = currentTarget as HTMLImageElement;
                wideArt = naturalWidth > naturalHeight * 1.3;
              }} />
          {/key}
        {:else if now.kind === "video"}<Film size={25} />
        {:else}<Music2 size={25} />{/if}
      </div>
      <div class="meta">
        <span class="source">{now.app}</span>
        <b title={now.title}>{now.title || uiText("Без названия")}</b>
        {#if now.artist || now.album}
          <span class="artist" title={[now.artist, now.album].filter(Boolean).join(" · ")}>{[now.artist, now.album].filter(Boolean).join(" · ")}</span>
        {/if}
      </div>
    </div>

    {#if now.timeline}
      <div class="timeline">
        <span class="mono">{time(position)}</span>
        {#if now.timeline.seekable}
          <input type="range" min="0" max={now.timeline.duration} step="any" value={position} disabled={busy}
            aria-label={uiText("Позиция воспроизведения")} aria-valuetext={time(position)}
            oninput={(event) => { previewSeek = event.currentTarget.valueAsNumber; }}
            onchange={(event) => press("seek", event.currentTarget.valueAsNumber)}
            onblur={() => { if (!busy) previewSeek = null; }} />
        {:else}
          <progress max={now.timeline.duration} value={position} aria-label={uiText("Позиция воспроизведения")}></progress>
        {/if}
        <span class="mono">{time(now.timeline.duration)}</span>
      </div>
    {/if}

    <div class="controls">
      <div class="transport">
        <button class="btn ghost icon sm" disabled={busy || now.previous_enabled === false} title={uiText("Предыдущий элемент")} aria-label={uiText("Предыдущий элемент")} onclick={() => press("previous")}><SkipBack size={16} /></button>
        <button class="btn icon playback" disabled={busy || (now.playing ? now.pause_enabled : now.play_enabled) === false}
          aria-label={uiText(now.playing ? "Пауза" : "Продолжить")} onclick={() => press(now?.playing ? "pause" : "play")}>
          {#if now.playing}<Pause size={17} />{:else}<Play size={17} />{/if}
        </button>
        <button class="btn ghost icon sm" disabled={busy || now.next_enabled === false} title={uiText("Следующий элемент")} aria-label={uiText("Следующий элемент")} onclick={() => press("next")}><SkipForward size={16} /></button>
      </div>
      {#if now.volume}
        {@const level = previewVolume ?? now.volume.level}
        <label class="volume" title={uiText(volumeLabel)}>
          {#if level === 0}<VolumeX size={15} />{:else}<Volume2 size={15} />{/if}
          <input type="range" min="0" max="100" step="1" value={level} disabled={busy} aria-label={uiText(volumeLabel)}
            oninput={(event) => { previewVolume = event.currentTarget.valueAsNumber; }}
            onchange={(event) => press("volume", event.currentTarget.valueAsNumber)}
            onblur={() => { if (!busy) previewVolume = null; }} />
          <span class="mono">{level}%</span>
        </label>
      {/if}
    </div>
  </div>
{/if}

<style>
  .empty { display: flex; gap: 8px; align-items: center; font-size: 13px; }
  .empty :global(svg) { flex: none; }
  .player { display: grid; gap: 12px; margin-top: 7px; }
  .track { display: flex; min-width: 0; align-items: center; gap: 13px; }
  .cover {
    flex: none; width: 68px; height: 68px; border: 1px solid var(--line-2); border-radius: 12px;
    overflow: hidden; display: grid; place-items: center; color: var(--accent-2);
    background: radial-gradient(at 20% 0%, var(--accent-soft), transparent 80%), var(--surface-solid);
  }
  .cover.wide { width: clamp(88px, 9vw, 112px); }
  .cover img { width: 100%; height: 100%; object-fit: cover; }
  .meta { min-width: 0; display: grid; gap: 3px; line-height: 1.3; }
  .meta b { font-size: 14px; display: -webkit-box; line-clamp: 2; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; overflow-wrap: anywhere; }
  .meta span { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
  .source { font-size: 11.5px; color: var(--accent-2); }
  .artist { font-size: 12px; color: var(--text-2); }
  .timeline, .controls, .transport, .volume { display: flex; align-items: center; gap: 8px; }
  .timeline, .volume { color: var(--text-2); font-size: 11px; }
  .timeline span { min-width: 28px; }
  .timeline span:last-child, .volume span { text-align: right; }
  .controls { justify-content: space-between; flex-wrap: wrap; min-width: 0; }
  .transport { gap: 4px; }
  .playback { border-color: var(--line-2); background: var(--accent-soft); color: var(--accent-2); }
  .volume { flex: 1; max-width: 150px; min-width: 95px; }
  .volume span { min-width: 30px; }
  .volume :global(svg) { flex: none; }
  input[type="range"], progress { flex: 1; height: 16px; width: 100%; min-width: 0; margin: 0; accent-color: var(--accent); }
  progress { height: 5px; }
</style>
