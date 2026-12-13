/** A batch needs a live reload if any change in it affects the running core. */
export function createSettingsSave(
  persist: () => Promise<void>,
  reload: () => void,
  reportError: (error: unknown) => void,
  delay = 250,
) {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let liveRevision = 0;
  let appliedRevision = 0;

  async function flush(reloadAfterSave = true) {
    clearTimeout(timer);
    const revision = liveRevision;
    await persist();
    // A later snapshot may already be queued when an earlier write fails.
    // Only a successful write can consume a live change.
    if (revision > appliedRevision) {
      appliedRevision = revision;
      if (reloadAfterSave) reload();
    }
  }

  return {
    schedule(live: boolean) {
      if (live) liveRevision++;
      clearTimeout(timer);
      timer = setTimeout(() => { void flush().catch(reportError); }, delay);
    },
    flush,
  };
}
