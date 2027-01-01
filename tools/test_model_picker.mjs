// One row per model, with its thinking levels taken from the variant ids. Run: node tools/test_model_picker.mjs
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const m = (id, name) => ({ id, name, provider: 'antigravity', efforts: ['Low', 'Medium', 'High', 'Extra High'] });
const state = { effort: 'High', model: 'gemini-4-neon-medium', models: [
  m('gemini-4-neon-high', 'Gemini Neon (High) (Orion CLI)'), m('gemini-4-neon-xhigh', 'Gemini Neon (XHigh) (Orion CLI)'),
  m('gemini-4-neon-medium', 'Gemini Neon (Medium) (Orion CLI)'), m('gemini-4-neon-low', 'Gemini Neon (Low) (Orion CLI)'),
  m('gemini-helium-low', 'Gemini Helium (Low) (Orion CLI)'), m('claude-opus-5-5-high', 'Claude Opus 5.5 (High) (Orion CLI)'),
  { id: 'x/solar:free', name: 'Solar (free)', provider: 'nous', efforts: ['High', 'Low'] }] };
const N = { $: () => null, $$: () => [], esc: String, state, api: {}, toast() {}, on() {}, store: { get() {}, set() {}, json: () => ({}), setJson() {} } };
vm.runInNewContext(readFileSync(new URL('../Frontend/js/modelpicker.js', import.meta.url), 'utf8'),
  { N, window: { N }, document: { addEventListener() {} }, addEventListener() {}, setTimeout() {} });

const rows = N.modelNames.rows();
assert.deepEqual([...rows.map(r => r.name)], ['Gemini Neon', 'Gemini Helium', 'Claude Opus 5.5', 'Solar (free)']);
assert.deepEqual([...rows[0].efforts], ['Low', 'Medium', 'High', 'Extra High']);
assert.deepEqual([...rows[1].efforts], ['Low']);
assert.deepEqual([...rows[3].efforts], ['Low', 'High']);
assert.equal(N.modelNames.variant(rows[0], 'Extra High').id, 'gemini-4-neon-xhigh');
assert.equal(N.modelNames.idEffort({ id: 'gemini-4-neon-medium' }), 'Medium');
assert.equal(rows[0].selected, true);
console.log('model picker: OK');
