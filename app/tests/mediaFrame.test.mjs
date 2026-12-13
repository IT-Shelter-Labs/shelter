import {test} from 'node:test';
import assert from 'node:assert/strict';
import {initial, voiceZoom, zoomAt, crop} from '../src/lib/mediaFrame.ts';

test('spoken corners point to the same source pixels as the viewport', () => {
  assert.deepEqual(crop(voiceZoom(initial, 'приблизь верхний левый угол'), 800, 600),
    {x:0,y:0,width:400,height:300});
  assert.deepEqual(crop(voiceZoom(initial, 'приблизь справа снизу'), 800, 600),
    {x:400,y:300,width:400,height:300});
  assert.equal(voiceZoom(initial, 'приблизь в четыре раза').zoom,4);
  assert.equal(voiceZoom(initial, 'в этом углу', {x:0, y:1}).y,.75);
});
test('zoom remains inside the photo and reset cannot overshoot', () => {
  const max = zoomAt(initial, 100, 1, 0);
  assert.deepEqual(crop(max,800,600), {x:700,y:0,width:100,height:75});
  assert.deepEqual(zoomAt(max,.01), initial);
});
