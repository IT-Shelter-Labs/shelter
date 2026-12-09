/** A batch needs a live reload if any change in it affects the running core. */
export function createSettingsSave(
  persist: () => Promise<void>,
  reload: () => void,
  reportError: (error: unknown) => void,
  delay = 250,
) {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let needsReload = false;

  async function flush(reloadAfterSave = true) {
    clearTimeout(timer);
    const requestedReload = needsReload;
    needsReload = false;
    try {
      await persist();
    } catch (error) {
      // A later successful save includes the same settings snapshot changes.
      needsReload ||= requestedReload;
      throw error;
    }
    if (requestedReload && reloadAfterSave) reload();
  }

  return {
    schedule(live: boolean) {
      needsReload ||= live;
      clearTimeout(timer);
      timer = setTimeout(() => { void flush().catch(reportError); }, delay);
    },
    flush,
  };
}
