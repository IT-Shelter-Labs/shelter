// The canvas follows the model. The window and the pointer camera still span
// the whole desktop, including monitors with a negative screen origin.
export function avatarSurface(x: number, y: number, width: number, height: number, bottomMargin: number, dpr: number) {
  const bufferWidth = Math.ceil(Math.max(width * 1.25, height * 1.78) / 32) * 32;
  const bufferHeight = Math.ceil(height * 1.85 / 32) * 32;
  const ratio = Math.min(dpr, 2, Math.sqrt(3_000_000 / (bufferWidth * bufferHeight)));
  return {
    left: Math.floor((x - bufferWidth / 2) * dpr) / dpr,
    top: Math.ceil((y + bottomMargin) * dpr) / dpr - bufferHeight,
    width: bufferWidth, height: bufferHeight, ratio,
  };
}
