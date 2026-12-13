// The canvas follows the model. The window and the pointer camera still span
// the whole desktop, including monitors with a negative screen origin.
export function avatarSurface(x: number, y: number, width: number, height: number, bottomMargin: number, dpr: number,
    standingSpan?: number) {
  const fullWidth = Math.ceil(Math.max(width * 1.25, height * 1.78) / 32) * 32;
  const fullHeight = Math.ceil(height * 1.85 / 32) * 32;
  // Keep the same pixel density across poses. Reserve the full reach for
  // actions, but don't multisample all that transparent space while standing.
  const ratio = Math.min(dpr, 2, Math.sqrt(3_000_000 / (fullWidth * fullHeight)));
  const bufferWidth = standingSpan === undefined ? fullWidth : Math.min(fullWidth,
    Math.ceil(Math.max(standingSpan * 1.25, height * .94 + 48) / 32) * 32);
  const bufferHeight = standingSpan === undefined ? fullHeight : Math.min(fullHeight,
    Math.ceil((height * 1.45 + 32) / 32) * 32);
  return {
    left: Math.floor((x - bufferWidth / 2) * dpr) / dpr,
    top: Math.ceil((y + bottomMargin) * dpr) / dpr - bufferHeight,
    width: bufferWidth, height: bufferHeight, ratio,
  };
}
