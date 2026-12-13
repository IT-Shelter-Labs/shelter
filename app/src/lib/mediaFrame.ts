export type Lens = { zoom: number; x: number; y: number };
export const initial: Lens = { zoom: 1, x: .5, y: .5 };

export function zoomAt(lens: Lens, factor: number, x = .5, y = .5): Lens {
  const zoom = Math.max(1, Math.min(8, lens.zoom * factor));
  const clamp = (v: number) => Math.max(.5 / zoom, Math.min(1 - .5 / zoom, v));
  const delta = 1 / lens.zoom - 1 / zoom;
  return { zoom, x: clamp(lens.x + (x - .5) * delta), y: clamp(lens.y + (y - .5) * delta) };
}

export function voiceZoom(lens: Lens, words: string, pointer?: {x:number;y:number}): Lens {
  const q = words.toLowerCase();
  if (pointer && /этом углу|этот угол|сюда|тут|здесь/.test(q)) return zoomAt(lens, 2, pointer.x, pointer.y);
  const x = /лев/.test(q) ? 0 : /прав/.test(q) ? 1 : .5;
  const y = /верх/.test(q) ? 0 : /ниж|низ/.test(q) ? 1 : .5;
  return zoomAt(lens, Number(q.match(/в ([234]) раза/)?.[1] ?? (/три раза/.test(q) ? 3 : /четыре раза/.test(q) ? 4 : 2)), x, y);
}

// Coordinates in source pixels. The viewport has the same aspect ratio as the media.
export function crop(lens: Lens, width: number, height: number) {
  return { x: (lens.x - .5 / lens.zoom) * width, y: (lens.y - .5 / lens.zoom) * height,
    width: width / lens.zoom, height: height / lens.zoom };
}

export function frameJPEG(source: HTMLImageElement | HTMLVideoElement, lens: Lens) {
  const r = source instanceof HTMLImageElement ? crop(lens, source.naturalWidth, source.naturalHeight)
    : crop(lens, source.videoWidth, source.videoHeight);
  if (!r.width || !r.height) return "";
  const canvas = document.createElement("canvas");
  const scale = Math.min(1, 1100 / Math.max(r.width, r.height));
  canvas.width = Math.max(1, Math.round(r.width * scale));
  canvas.height = Math.max(1, Math.round(r.height * scale));
  const ctx = canvas.getContext("2d");
  if (!ctx) return "";
  ctx.drawImage(source, r.x, r.y, r.width, r.height, 0, 0, canvas.width, canvas.height);
  for (const quality of [.88, .7, .48]) {
    const data = canvas.toDataURL("image/jpeg", quality).split(",")[1];
    if (data.length < 980000) return data;
  }
  return "";
}
