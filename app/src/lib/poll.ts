// Poll only while the UI is visible, and refresh immediately when it returns.
export function poll(fn: () => unknown, ms: number, immediate = true) {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let stopped = false;
  let busy = false;
  const visible = () => document.visibilityState === "visible";
  const tick = async () => {
    if (stopped || busy || !visible()) return;
    clearTimeout(timer);
    busy = true;
    try { await fn(); } catch { /* a later poll can recover */ }
    finally {
      busy = false;
      if (!stopped && visible()) timer = setTimeout(tick, ms);
    }
  };
  const visibilityChanged = () => {
    clearTimeout(timer);
    if (visible()) void tick();
  };
  document.addEventListener("visibilitychange", visibilityChanged);
  if (immediate) void tick();
  else if (visible()) timer = setTimeout(tick, ms);
  return () => {
    stopped = true;
    clearTimeout(timer);
    document.removeEventListener("visibilitychange", visibilityChanged);
  };
}
