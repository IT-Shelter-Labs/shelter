export const openAniMotions = [
  { id: "heart", name: "Сердечко" },
  { id: "heart-cheek", name: "Сердечко у щеки" },
  { id: "heart-send", name: "Послать сердечко" },
  { id: "wave", name: "Помахать правой рукой" },
  { id: "wave-left", name: "Помахать левой рукой" },
  { id: "wave-high", name: "Помахать над головой" },
  { id: "wave-both", name: "Помахать двумя руками" },
  { id: "hem", name: "Жест у края наряда" },
] as const;

export function openAniClip(id: string) {
  const name = id === "heart" ? id : id.startsWith("openani-") ? id.slice(8) : "";
  return openAniMotions.find(motion => motion.id === name)?.id;
}

export const needsHeartAlignment = (id: string) => id === "heart" || id === "heart-send";
