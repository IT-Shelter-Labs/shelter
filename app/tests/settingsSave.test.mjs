import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createSettingsSave } from '../src/lib/settingsSave.ts';

test('a later UI-only change does not drop the earlier live reload', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const calls = [];
  const save = createSettingsSave(async () => { calls.push('save'); }, () => calls.push('reload'), assert.fail);
  save.schedule(true);
  save.schedule(false);
  t.mock.timers.tick(250);
  await Promise.resolve();
  assert.deepEqual(calls, ['save', 'reload']);
});

test('immediate saves preserve a live change, while restart saves need no reload', async () => {
  const calls = [];
  const save = createSettingsSave(async () => { calls.push('save'); }, () => calls.push('reload'), assert.fail);
  save.schedule(true);
  await save.flush();
  save.schedule(true);
  await save.flush(false);
  save.schedule(false);
  await save.flush();
  assert.deepEqual(calls, ['save', 'reload', 'save', 'save']);
});

test('a failed save does not reload, and the next successful save can recover', async () => {
  let fail = true;
  let reloads = 0;
  const save = createSettingsSave(async () => { if (fail) throw Error('disk'); }, () => reloads++, assert.fail);
  save.schedule(true);
  await assert.rejects(save.flush(), /disk/);
  assert.equal(reloads, 0);
  fail = false;
  await save.flush();
  assert.equal(reloads, 1);
});
