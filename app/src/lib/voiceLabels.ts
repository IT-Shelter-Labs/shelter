export const piperLabels = {
  ruslan: "Запасной голос Джарвиса",
  irina: "Запасной женский голос",
  dmitri: "Мужской голос 1",
  denis: "Мужской голос 2",
} as const;

export const piperVoices = Object.entries(piperLabels).map(([value, label]) => ({ value, label }));

export const sileroVoices = [
  { value: "aidar", label: "Мужской голос Silero 1" },
  { value: "eugene", label: "Мужской голос Silero 2" },
  { value: "baya", label: "Женский голос Silero 1" },
  { value: "kseniya", label: "Женский голос Silero 2" },
  { value: "xenia", label: "Женский голос Silero 3" },
];
