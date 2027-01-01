import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const source = name => readFileSync(new URL('../Frontend/js/' + name, import.meta.url), 'utf8');
const between = (text, from, to) => { const a = text.indexOf(from), b = text.indexOf(to, a); assert.ok(a >= 0 && b > a, from); return text.slice(a, b); };

/* Retry sends the failed message again in the same chat, and the page shows it once. */
{
  const bubbles = [], sent = [], retries = [];
  const box = { children: [], appendChild() {} };
  const world = {
    state: { cid: null, run: null, project: '' }, N: { asks: { clear() {} } }, AbortController,
    newRun: cid => ({ cid, abort: new AbortController(), container: { prepend: b => bubbles.push(b) }, turn: { card() {}, finish() {} } }),
    userBubble: text => text, thread: () => box, setHome() {}, follow() {}, emit() {}, visible: () => false, clearInterval() {},
    isStream: () => true, pump: async run => { run.cid = 'c1'; run.finished = true; retries.push(run.retry); }, followEvents: async () => {},
    endRun: () => { world.state.run = null; }, errorBox: m => m,
    fetch: async (_, o) => { sent.push(JSON.parse(o.body)); return { ok: true }; }
  };
  const send = new Function(...Object.keys(world), between(source('chat.js'), '  async function send(payload', '  /* Opening a conversation that is still running') + 'return send;')(...Object.values(world));
  await send({ conversation_id: null, message: 'make a promo' }, []);
  await retries[0]();
  await retries[1]();
  assert.deepEqual(bubbles, ['make a promo']);
  assert.deepEqual(sent.map(x => [x.conversation_id, x.message, x.retry]), [[null, 'make a promo', undefined], ['c1', 'make a promo', true], ['c1', 'make a promo', true]]);
}

/* Stop gives a waiting message back to the box. */
{
  const code = source('composer.js');
  const box = { value: 'typed since' }, state = { attachments: ['b'], calls: [] };
  const make = new Function('state', 'input', 'paintChips', 'grow', 'sync',
    `let queued = { text: 'make it vertical', attachments: ['a'], calls: [] };\n${between(code, '  function unqueue()', '  /* A task asked for by voice')}\nreturn [unqueue, () => queued];`);
  const [unqueue, waiting] = make(state, () => box, () => {}, () => {}, () => {});
  unqueue();
  assert.equal(box.value, 'make it vertical\ntyped since');
  assert.deepEqual([state.attachments, waiting()], [['a', 'b'], null]);
  assert.match(code, /#stopBtn'\)\.onclick = \(\) => \{ unqueue\(\); N\.chat\.stop\(\); \}/);
}
/* Two questions at once: nothing is sent until both are answered, then one message with the chosen models. */
{
  const code = source('chat.js'), sent = [], open = new Set();
  const card = () => {
    const opt = { dataset: { i: '0' }, classList: { toggle() {} } }, input = { value: '' }, button = {};
    const el = { dataset: {}, parentElement: { any: true }, replaceWith: () => open.delete(el), opt, input, button };
    open.add(el);
    return el;
  };
  const world = {
    h: html => html.includes('class="ask"') ? card() : {}, esc: x => x, toast() {}, api: {},
    $: (what, el) => what === 'input' ? el.input : what === '.btn.primary' ? el.button : [...open].find(x => x.dataset.followup),
    $$: (_, el) => [el.opt],
    state: { run: null, permMode: 'turbo', cid: 'c1', model: 'orion-router' },
    N: { chat: { send: m => sent.push(m) }, sidebar: { active: () => '' }, picker: { orchestra: () => ({ lead: '', partner: 'big' }) } }
  };
  const questionCard = new Function(...Object.keys(world), between(code, '  function questionCard(run, d) {', '  /* ---------- live run') + 'return questionCard;')(...Object.values(world));
  const run = { cid: 'c1' }, ask = question => questionCard(run, { followup: true, questions: [{ question, options: ['yes'] }] });
  const a = ask('style?'), b = ask('logo?');
  await a.opt.onclick();
  assert.equal(sent.length, 0);
  await b.opt.onclick();
  assert.equal(sent.length, 1);
  assert.equal(sent[0].message, 'My answer to "style?": yes\nMy answer to "logo?": yes');
  assert.deepEqual(sent[0].orchestra, { lead: '', partner: 'big' });
}
console.log('chat retry: OK');
