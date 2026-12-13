<script lang="ts">
  import { onMount } from "svelte";
  import { invoke } from "@tauri-apps/api/core";
  import { listen } from "@tauri-apps/api/event";
  import { getCurrentWindow } from "@tauri-apps/api/window";
  import { openUrl } from "@tauri-apps/plugin-opener";
  import { ScanEye, AudioLines, ChevronLeft, ChevronRight, X, Maximize2, ExternalLink, ZoomIn, ZoomOut, Scan, Image, Film } from "@lucide/svelte";
  import { initial, zoomAt, voiceZoom, frameJPEG } from "../lib/mediaFrame";
  import { language } from "../lib/language";

  type View = { id: string; kind: "image" | "audio" | "video"; topic: string; index: number;
    items: { title: string; url: string; full?: string; source: string }[] };
  type Message = { kind: string; op: string; id: string; index: number; view: View; request: string; text: string };
  const win = getCurrentWindow();
  const t = (ru: string, en: string) => language() === "en" ? en : ru;
  let view = $state<View>();
  let item = $derived(view?.items[view.index]);
  let lens = $state(initial);
  let answer = $state("");
  let error = $state("");
  let ready = $state(false);
  let attempt = $state(0);
  let highRes = $state("");
  let slow = $state(false);
  const retry = () => {
    error = highRes = "";
    slow = ready = false;
    attempt++;
  };
  // Delay large originals until someone zooms. Keep the preview visible during
  // loading, including when the higher-resolution request fails.
  $effect(() => {
    if (view?.kind !== "image" || !ready || lens.zoom <= 1 || highRes || !item?.full) return;
    const large = new window.Image();
    large.crossOrigin = "anonymous";
    large.onload = () => { highRes = large.src; };
    large.src = item.full;
    return () => { large.onload = null; };
  });
  $effect(() => {
    if (!view || view.kind !== "image" || !ready || view.items.length < 2) return;
    const next = new window.Image();
    next.crossOrigin = "anonymous";
    next.fetchPriority = "low";
    next.src = view.items[(view.index + 1) % view.items.length].url;
    return () => { next.removeAttribute("src"); };
  });
  $effect(() => {
    if (!item || view?.kind !== "image" || error || ready) return;
    const timer = setTimeout(() => { slow = true; }, 6500);
    return () => clearTimeout(timer);
  });
  let image = $state<HTMLImageElement>();
  let player = $state<HTMLMediaElement>();
  let viewport: HTMLDivElement = $state()!;
  let pointer: { x:number; y:number } | undefined;
  let drag: { x: number; y: number; start: typeof lens } | undefined;
  const post = (op: string, data = {}) => invoke("core_post", { path: "/api/showcase", body: { id: view?.id, op, ...data } });
  const failure = () => error = t("Материал недоступен. Выберите другой или откройте источник.", "Unavailable. Try another result or open the source.");
  const step = (op: string) => post(op).catch(failure);
  const explain = () => invoke("core_post", { path: "/api/ask", body: { text: "Опиши кадр" } }).catch(failure);
  const close = async () => {
    player?.pause();
    try { await post("close"); } finally { await win.destroy().catch(() => {}); }
  };
  const source = () => item && openUrl(item.source).catch(failure);
  const youtube = () => openUrl("https://www.youtube.com/results?search_query=" + encodeURIComponent(view?.topic ?? "")).catch(failure);

  function update(next: View) {
    if (!next.id) return;
    if (next.id === view?.id && next.index === view.index) {
      // Additional results may arrive while the first image is already zoomed.
      view = next;
      return;
    }
    player?.pause();
    answer = error = highRes = "";
    slow = false;
    attempt = 0;
    drag = pointer = undefined;
    lens = initial;
    ready = false;
    view = next;
  }
  function receive(e: Message) {
    if (e.kind !== "showcase") return;
    if (e.op === "open" || (e.op === "update" && (!view || view.id === e.view.id))) return update(e.view);
    if (!view || e.id !== view.id) return;
    if (e.op === "close") { void win.destroy(); return; }
    if (e.op === "capture") {
      let frame = "";
      try {
        const media = view.kind === "image" ? image : player;
        if (ready && view.index === e.index && (media instanceof HTMLImageElement || media instanceof HTMLVideoElement)) {
          player?.pause();
          frame = frameJPEG(media, lens);
        }
      } catch { failure(); }
      void post("frame", { frame, request: e.request, index: view.index }).catch(failure);
    }
    if (e.op === "answer" && e.index === view.index) answer = e.text;
    if (e.op === "zoom") lens = voiceZoom(lens, e.text, pointer);
    if (e.op === "out") lens = zoomAt(lens, .5);
    if (e.op === "reset") lens = initial;
    if (e.op === "play") void player?.play().catch(failure);
    if (e.op === "pause") player?.pause();
  }
  onMount(() => {
    const events = listen<Message>("core:event", ({ payload }) => receive(payload));
    const closing = win.onCloseRequested(e => { e.preventDefault(); void close(); });
    void events.then(async () => {
      const snapshot = await invoke<View>("core_get", { path: "/api/showcase" });
      if (!view && snapshot.id) update(snapshot);
      else if (!view) void win.destroy();
    }).catch(failure);
    return () => { void events.then(f => f()); void closing.then(f => f()); };
  });
  function key(e: KeyboardEvent) {
    if (e.key === "Escape") void close();
    if (e.target instanceof HTMLMediaElement || !item) return;
    if (e.key === "ArrowRight") void step("next");
    if (e.key === "ArrowLeft") void step("previous");
    if (e.key === "+" || e.key === "=") lens = zoomAt(lens, 1.5);
    if (e.key === "-") lens = zoomAt(lens, 1/1.5);
    if (e.key === "0") lens = initial;
  }
  function wheel(e: WheelEvent) {
    e.preventDefault();
    const r = viewport.getBoundingClientRect();
    lens = zoomAt(lens, e.deltaY < 0 ? 1.2 : 1/1.2, (e.clientX-r.left)/r.width, (e.clientY-r.top)/r.height);
  }
  function down(e: PointerEvent) {
    if (e.button !== 0 || lens.zoom === 1) return;
    viewport.setPointerCapture(e.pointerId);
    drag = { x: e.clientX, y: e.clientY, start: lens };
  }
  function move(e: PointerEvent) {
    const r = viewport.getBoundingClientRect();
    pointer = {x:(e.clientX-r.left)/r.width, y:(e.clientY-r.top)/r.height};
    if (!drag) return;
    const { start, x, y } = drag;
    lens = zoomAt({ zoom: start.zoom, x: start.x - (e.clientX-x)/viewport.clientWidth/start.zoom,
      y: start.y - (e.clientY-y)/viewport.clientHeight/start.zoom }, 1);
  }
  let transform = $derived(`translate(${50-lens.x*lens.zoom*100}%, ${50-lens.y*lens.zoom*100}%) scale(${lens.zoom})`);
  let aspect = $state(1);
</script>

<svelte:window onkeydown={key}/>
<header data-tauri-drag-region>
  <strong data-tauri-drag-region>Shelter</strong>
  <h1 data-tauri-drag-region>{view?.topic ?? ""}</h1>
  <button title={t("Развернуть", "Maximize")} onclick={() => win.toggleMaximize()}><Maximize2/></button>
  <button title={t("Закрыть", "Close")} onclick={close}><X/></button>
</header>
<section aria-label={t("Просмотр", "Viewer")}>
  {#if view && item}
    {#key view.id + ":" + view.index + ":" + attempt}
      {#if view.kind === "audio"}
        <div class="sound">
          <AudioLines size={84} strokeWidth={1.2}/>
          <h2>{item.title}</h2>
          <audio bind:this={player} src={item.url} controls autoplay onerror={failure}></audio>
        </div>
      {:else}
        <!-- svelte-ignore a11y_no_static_element_interactions (keyboard equivalents in toolbar) -->
        <div class="frame" bind:this={viewport} class:zoomed={lens.zoom>1}
          style:width={`min(100cqw, ${aspect * 100}cqh)`} style:aspect-ratio={aspect}
          onwheel={wheel} onpointerdown={down} onpointermove={move}
          onlostpointercapture={() => drag=undefined}>
          {#if view.kind === "image"}
            <img bind:this={image} crossorigin="anonymous" src={highRes || item.url} alt={item.title} draggable="false"
              style:transform onload={e => { const img = e.currentTarget as HTMLImageElement; aspect=img.naturalWidth/img.naturalHeight; ready=true; slow=false; }}
              onerror={() => { if (highRes) highRes=""; else failure(); }}/>
          {:else}
            <!-- svelte-ignore a11y_media_has_caption (public video files may have no caption track) -->
            <video bind:this={player} crossorigin="anonymous" src={item.url} controls autoplay playsinline style:transform
              onloadedmetadata={e => { aspect=e.currentTarget.videoWidth/e.currentTarget.videoHeight; ready=true; }} onerror={failure}></video>
          {/if}
        </div>
      {/if}
    {/key}
    {#if view.kind === "image" && !ready && (error || slow)}
      <div class="loading">
        <p>{error || t("Загрузка занимает больше времени, чем обычно.", "Taking longer than usual.")}</p>
        <button onclick={retry}>{t("Повторить", "Retry")}</button>
        {#if view.items.length > 1}<button onclick={()=>step("next")}>{t("Следующее фото", "Next photo")}</button>{/if}
      </div>
    {:else if !ready && !error && view.kind !== "audio"}
      <span class="loading">{t("Загружаю…","Loading…")}</span>
    {/if}
  {:else if view}
    <div class="sound"><Film/><h2>{t("В коллекции нет подходящего видео","No matching video in the collection")}</h2>
    <button onclick={youtube}>YouTube <ExternalLink/></button></div>
  {/if}
  {#if (error || answer) && !(view?.kind === "image" && !ready)}
    <aside aria-live="polite"><p>{error || answer}</p><button title={t("Скрыть","Dismiss")} onclick={()=>error=answer=""}><X/></button></aside>
  {/if}
</section>
{#if view && item}
  <footer>
    <div class="credit">
      {#if view.kind==="image"}<Image/>{:else if view.kind==="video"}<Film/>{:else}<AudioLines/>{/if}
      <span title={item.title}>{item.title}</span>
      {#if view.kind !== "audio" && ready}
        <button title={t("Описать видимую область с помощью модели зрения","Describe visible area with vision model")} onclick={explain}><ScanEye/>{t("Объяснить","Explain")}</button>
      {/if}
      <button title={t("Открыть источник","Source")} onclick={source}><span class="provider">{item.source.includes("wikipedia.org")?"Wikipedia":"Wikimedia Commons"}</span> <ExternalLink/></button>
      {#if view.kind==="video"}<button onclick={youtube}>YouTube <ExternalLink/></button>{/if}
    </div>
    <div class="tools">
      <button title={t("Назад","Previous")} disabled={view.items.length<2} onclick={()=>step("previous")}><ChevronLeft/></button>
      <span>{view.index+1} / {view.items.length}</span>
      <button title={t("Далее","Next")} disabled={view.items.length<2} onclick={()=>step("next")}><ChevronRight/></button>
      {#if view.kind!=="audio"}
        <div class="space"></div>
        <button title={t("Отдалить","Zoom out")} disabled={lens.zoom<=1} onclick={()=>lens=zoomAt(lens,1/1.5)}><ZoomOut/></button>
        <span>{Math.round(lens.zoom*100)}%</span>
        <button title={t("Приблизить","Zoom in")} disabled={lens.zoom>=8} onclick={()=>lens=zoomAt(lens,1.5)}><ZoomIn/></button>
        <button title={t("Показать целиком","Fit")} onclick={()=>lens=initial}><Scan/></button>
      {/if}
    </div>
  </footer>
{/if}

<style>
  :global(:root){--ink:#e5f5fa;--dim:#9ebac6;--edge:#243d4a;--accent:#71dffb;--panel:#0c1721;--sky:#142e3d;--base:#04090e;--overlay:#08131ef2;--font:"Inter Variable","Segoe UI",sans-serif;color-scheme:dark}
  :global(body){margin:0;overflow-x:clip;font:14px var(--font);color:var(--ink);background:var(--panel)}
  :global(#viewer){display:grid;grid-template-rows:auto minmax(0,1fr) auto;height:100dvh}
  header,.credit,.tools,button,aside{display:flex;align-items:center;gap:8px}
  header{padding:6px 12px 6px 20px;border-bottom:1px solid var(--edge);user-select:none}
  strong{color:var(--accent);font-weight:650}
  h1,.credit>span{flex:1;margin:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  h1{font-size:15px;font-weight:540;padding-left:12px}
  h1:first-letter{text-transform:uppercase}
  section{container-type:size;position:relative;display:grid;place-items:center;overflow:clip;background:radial-gradient(ellipse at top,var(--sky),var(--base) 80%)}
  .frame{overflow:clip;touch-action:none;user-select:none}
  .zoomed{cursor:grab}
  .zoomed:active{cursor:grabbing}
  img,video{display:block;width:100%;height:100%;transform-origin:top left;object-fit:contain}
  .sound{text-align:center;display:grid;justify-items:center;gap:20px;padding:24px;color:var(--accent)}
  h2{font-size:20px;overflow-wrap:anywhere;line-height:1.4;color:var(--ink);margin:0}
  audio{width:min(420px,80cqw)}
  aside,.loading{position:absolute;padding:10px 16px;border:1px solid var(--edge);border-radius:14px;background:var(--overlay)}
  div.loading{max-width:80%;display:flex;flex-wrap:wrap;gap:6px;justify-content:center;text-align:center}
  .loading p{flex-basis:100%}
  .loading button{border-color:var(--edge);background:var(--sky)}
  aside{bottom:14px;max-width:min(600px,85%);align-items:flex-start;animation:reveal .18s ease-out}
  p{margin:5px 0;line-height:1.5;max-height:32cqh;overflow:auto;overflow-wrap:anywhere}
  footer{padding:4px 16px 12px;border-top:1px solid var(--edge)}
  .credit{color:var(--dim);font-size:13px;padding-bottom:3px}
  button{justify-content:center;border:1px solid transparent;background:transparent;border-radius:9px;min-width:36px;height:36px;color:var(--ink);cursor:pointer;font:inherit}
  .credit button,.sound button{color:var(--accent)}
  header :global(svg),footer :global(svg),aside :global(svg){width:18px;height:18px;flex-shrink:0}
  .credit button :global(svg){width:14px}
  .tools{gap:4px;font-variant-numeric:tabular-nums}
  .tools span{text-align:center;min-width:52px}
  .space{flex:1}
  .tools button,.sound button{border-color:var(--edge);background:var(--sky)}
  button:hover:enabled{color:var(--accent);border-color:var(--accent)}
  button:focus-visible{outline:2px solid var(--accent)}
  button:disabled{opacity:.42;cursor:default}
  @media(max-width:570px){.provider{display:none}}
  @keyframes reveal{from{transform:translateY(6px);opacity:0}}
  @media(prefers-reduced-motion:reduce){aside{animation:none}}
</style>
