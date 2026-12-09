export const commandExamples = [
  { group: "Компьютер", items: ["Открой браузер", "Сверни все окна", "Громкость на тридцать"] },
  { group: "Игры и стрим", items: ["Запусти Стим", "Выключи микрофон в дискорде", "Сохрани момент в OBS"] },
  { group: "Время и дела", items: ["Таймер на пять минут", "Напомни через час сделать перерыв", "Какие у меня напоминания?"] },
  { group: "Музыка и видео", items: ["Продолжи видео", "Поставь на паузу", "Следующий трек"] },
];

const normalize = (text: string) => text.normalize("NFC").toLowerCase().replaceAll("ё", "е");

export function findCommandExamples(query: string, translate: (text: string) => string) {
  const terms = normalize(query).trim().split(/\s+/u).filter(Boolean);
  if (!terms.length) return commandExamples;
  return commandExamples.map(({ group, items }) => ({
    group,
    items: items.filter((phrase) => {
      const text = normalize([group, phrase, translate(group), translate(phrase)].join(" "));
      return terms.every(term => text.includes(term));
    }),
  })).filter(({ items }) => items.length);
}
