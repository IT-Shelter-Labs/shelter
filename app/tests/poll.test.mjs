import assert from 'node:assert/strict';
import { test } from 'node:test';
import { poll } from '../src/lib/poll.ts';

function visibility(t, state = 'visible') {
  const prior = Object.getOwnPropertyDescriptor(globalThis, 'document');
  const doc = new EventTarget();
  doc.visibilityState = state;
  Object.defineProperty(globalThis, 'document', { value: doc, configurable: true });
  t.after(() => prior ? Object.defineProperty(globalThis, 'document', prior) : delete globalThis.document);
  return value => {
    doc.visibilityState = value;
    doc.dispatchEvent(new Event('visibilitychange'));
  };
}

test('polling does not run in a hidden window and refreshes on return', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const show = visibility(t, 'hidden');
  let count = 0;
  const stop = poll(() => { count++; }, 100);
  t.mock.timers.tick(1000);
  assert.equal(count, 0);
  show('visible');
  assert.equal(count, 1);
  await Promise.resolve();
  t.mock.timers.tick(100);
  assert.equal(count, 2);
  await Promise.resolve();
  show('hidden');
  t.mock.timers.tick(1000);
  assert.equal(count, 2);
  stop();
  show('visible');
  assert.equal(count, 2);
});

test('returning to the foreground does not overlap a pending request', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const show = visibility(t);
  let count = 0;
  let complete;
  const stop = poll(() => { count++; return new Promise(resolve => { complete = resolve; }); }, 100, false);
  assert.equal(count, 0);
  t.mock.timers.tick(100);
  show('hidden');
  show('visible');
  assert.equal(count, 1);
  complete();
  await Promise.resolve();
  t.mock.timers.tick(100);
  assert.equal(count, 2);
  stop();
  complete();
  await Promise.resolve();
  t.mock.timers.tick(500);
  assert.equal(count, 2);
});
