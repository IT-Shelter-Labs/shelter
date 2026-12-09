import assert from "node:assert/strict";
import { test } from "node:test";
import { commandExamples, findCommandExamples } from "../src/lib/commandExamples.ts";

const identity = value => value;
test("empty search keeps the whole catalog", () => {
  assert.deepEqual(findCommandExamples("  ", identity), commandExamples);
});
test("search ignores case and combines phrase and group terms", () => {
  assert.deepEqual(findCommandExamples(" ТРЕК   ВИДЕО ", identity), [
    { group: "Музыка и видео", items: ["Следующий трек"] },
  ]);
  assert.deepEqual(findCommandExamples("несуществующая", identity), []);
});
test("English examples are searchable but preserve the Russian phrase sent to core", () => {
  const translate = value => value === "Таймер на пять минут" ? "Timer for five minutes" : value;
  assert.equal(findCommandExamples("FIVE timer", translate)[0].items[0], "Таймер на пять минут");
});
