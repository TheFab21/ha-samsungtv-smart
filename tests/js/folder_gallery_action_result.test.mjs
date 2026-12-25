// Behavioural test for _dispatchAction() in folder-gallery-card.js (#572).
//
// art_select_image / art_upload answer {"error": ...} instead of raising, and
// the card toasted "Action executed" without asking for that answer. It now
// reads it, but only for this integration's services that declare a response:
// Home Assistant rejects returnResponse on a service that has none.
//
// The methods are extracted from the card source and run against a stand-in,
// as folder_gallery_service_response.test.mjs does.

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(
  resolve(here, '../../custom_components/samsungtv_smart/www/folder-gallery-card.js'),
  'utf8'
);

function method(name) {
  const m = src.match(new RegExp(`\\n  ${name}\\(([^\\n]*)\\) \\{\\n([\\s\\S]*?)\\n  \\}\\n`));
  assert.ok(m, `${name}() must exist in the card`);
  return new Function(m[1], m[2]);
}

console.log = () => {};
console.error = () => {};

const TV = 'media_player.the_frame';
const TV2 = 'media_player.the_other_frame';
const image = { path: '/local/a.jpg', filename: 'MY_F0008.jpg', name: 'MY_F0008', content_id: 'MY_F0008' };

async function run({ action, answer, reject, override = null, services }) {
  const calls = [];
  const toasts = [];
  const card = {
    _serviceError: method('_serviceError'),
    _answersWithResult: method('_answersWithResult'),
    _t: (key, vars) => [key, vars && (vars.name || vars.msg)].filter(Boolean).join('|'),
    showToast: (message, isError = false) => toasts.push([message, isError]),
    _hass: {
      services: services || {
        samsungtv_smart: { art_select_image: { response: { optional: true } }, art_old: {} },
        media_player: { play_media: {}, browse_media: { response: { optional: false } } },
      },
      callService: async (...args) => {
        calls.push(args);
        if (reject) throw new Error(reject);
        return answer && { response: answer };
      },
    },
  };
  await method('_dispatchAction').call(card, image, action, override);
  assert.equal(calls.length, 1);
  assert.equal(toasts.length, 1);
  return { call: calls[0], toast: toasts[0] };
}

const select = {
  perform_action: 'samsungtv_smart.art_select_image',
  target: { entity_id: TV },
  data: { content_id: '{{content_id}}' },
};

// The report: the TV did not answer.
{
  const { call, toast } = await run({
    action: select,
    answer: { [TV]: { error: 'no answer from the TV', content_id: 'MY_F0008' } },
  });
  assert.deepEqual(call.slice(4), [false, true]);
  assert.deepEqual(toast, ['error|no answer from the TV', true]);
}

// Success names the artwork.
{
  const { toast } = await run({ action: select, answer: { [TV]: { success: true } } });
  assert.deepEqual(toast, ['action_executed|art_select_image (MY_F0008)', false]);
}

// `wake: false` with Art Mode off: nothing was done, so do not say it was.
{
  const { toast } = await run({
    action: select,
    answer: { [TV]: { skipped: true, reason: 'art_mode_off' } },
  });
  assert.deepEqual(toast, ['action_skipped', true]);
}

// Several targets: one failing is enough to report it.
{
  const { toast } = await run({
    action: { ...select, target: { entity_id: [TV, TV2] } },
    answer: { [TV]: { success: true }, [TV2]: { error: 'boom' } },
  });
  assert.deepEqual(toast, ['error|boom', true]);
}

// Entity in the service data, and a target given as a device.
for (const action of [
  { ...select, target: undefined, data: { entity_id: TV } },
  { ...select, target: { device_id: 'abc' } },
]) {
  const { toast } = await run({ action, answer: { [TV]: { error: 'boom' } } });
  assert.deepEqual(toast, ['error|boom', true]);
}

// The Frame picked in the chooser is the one whose answer is read.
{
  const { call, toast } = await run({
    action: select, override: TV2, answer: { [TV2]: { error: 'boom' } },
  });
  assert.equal(call[3].entity_id, TV2);
  assert.deepEqual(toast, ['error|boom', true]);
}

// A service that declares no response, or another integration's: called and
// toasted exactly as before.
for (const service of ['samsungtv_smart.art_old', 'media_player.play_media', 'media_player.browse_media']) {
  const { call, toast } = await run({ action: { ...select, perform_action: service } });
  assert.equal(call.length, 4);
  assert.deepEqual(toast, [`action_executed|${service.split('.')[1]}`, false]);
}

// No service list yet: the old call, not a crash.
{
  const { call } = await run({ action: select, services: {} });
  assert.equal(call.length, 4);
}

// A raised error is still reported.
{
  const { toast } = await run({ action: select, reject: 'unavailable' });
  assert.deepEqual(toast, ['error|unavailable', true]);
}

console.info('ok');
