import { api } from "./api";
import { app, get, saveNow } from "./store.svelte";

const pause = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

export async function appliedVoiceStatus(restart = app.dirty) {
  const before = await api.coreState();
  if (!before.running) throw "Включите ассистента, чтобы прослушать голос.";
  await saveNow();
  if (restart) await api.coreRestart();
  const engine = get<string>("tts.engine", "auto");
  const deadline = Date.now() + 30000;
  while (Date.now() < deadline) {
    const core = await api.coreState();
    if (core.running && !core.stopping && (!restart || core.pid !== before.pid)) {
      const status = await api.status().catch(() => null);
      if (status && (status.voice === engine || engine === "auto" && (status.voice === "clone" || status.voice === "piper"))) {
        if (restart) {
          app.dirty = false;
          app.dirtyReasons = [];
        }
        return status;
      }
    }
    await pause(350);
  }
  throw "Настройки голоса ещё не применились. Проверьте состояние ядра.";
}

const cloneFailure: Record<string, string> = {
  reference: "Для этого персонажа нужен образец голоса. Добавьте его на карточке персонажа.",
  gpu: "Для локального Qwen нужна совместимая видеокарта NVIDIA.",
  runtime: "Установите компонент «Фирменный голос» и повторите проверку.",
  adapter: "Для голоса Джарвиса ещё нужны веса профиля. Установите компонент фирменного голоса.",
};

export async function previewClone(text: string, restart: boolean, onPhase: (phase: string) => void) {
  let status = await appliedVoiceStatus(restart || app.dirty);
  const deadline = Date.now() + 300000;
  while (true) {
    const phase = status.voice_status;
    onPhase(phase?.phase ?? "checking");
    if (phase?.phase === "error") {
      throw cloneFailure[phase.reason] ?? "Qwen не загрузился. Подробности в журнале голоса.";
    }
    if (status.clone_ready) {
      if (phase?.reason === "adapter") throw cloneFailure.adapter;
      await api.say(text, true);
      return;
    }
    if (Date.now() >= deadline) throw "Qwen ещё готовит модель. Проверьте состояние голоса и повторите позже.";
    await pause(1500);
    status = await api.status();
  }
}
