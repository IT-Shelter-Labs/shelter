export function captionPosition(x: number, headY: number, width: number, height: number, viewportWidth: number, viewportHeight: number) {
  return {
    left: Math.max(8, Math.min(Math.max(8, viewportWidth-width-8), x-width/2)),
    top: Math.max(8, Math.min(Math.max(8, viewportHeight-height-8), headY-height-12)),
  };
}

/** Subtitles, task status and errors share one flow; never overlay each other. */
export class CaptionLayout {
  private width = 320;
  private height = 0;
  private left = NaN;
  private top = NaN;
  private observer: ResizeObserver;
  private root: HTMLElement;
  constructor(root: HTMLElement) {
    this.root = root;
    this.observer = new ResizeObserver(entries => {
      const entry = entries[0];
      if (entry) { this.width=entry.contentRect.width; this.height=entry.contentRect.height; }
    });
    this.observer.observe(root);
  }
  place(x: number, headY: number, screen?: { x: number; y: number; width: number; height: number }) {
    const area = screen ?? { x: 0, y: 0, width: innerWidth, height: innerHeight };
    const p=captionPosition(x-area.x,headY-area.y,this.width,this.height,area.width,area.height);
    // In a top corner, place text beside the actor instead of over the face.
    if (screen && headY - area.y < this.height + 20 && area.width > this.width + 112) {
      const localX = x - area.x;
      if (localX + 84 + this.width <= area.width) p.left = localX + 76;
      else if (localX >= this.width + 84) p.left = localX - 76 - this.width;
    }
    const left = Math.round(area.x+p.left), top = Math.round(area.y+p.top);
    if (left === this.left && top === this.top) return;
    this.left = left;
    this.top = top;
    this.root.style.translate = `${left}px ${top}px`;
  }
  dispose() { this.observer.disconnect(); }
}
