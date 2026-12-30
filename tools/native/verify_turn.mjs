// Live-turn + window-control verification inside the native shell (CDP).
const list = await (await fetch('http://127.0.0.1:9222/json/list')).json();
const page = list.find((t) => t.type === 'page' && t.url.includes('desktop=1'));
if (!page) { console.log('NO PAGE'); process.exit(1); }
const ws = new WebSocket(page.webSocketDebuggerUrl);
let id = 0;
const pending = new Map();
const errors = [];
const send = (method, params = {}) => new Promise((res) => { const mid = ++id; pending.set(mid, res); ws.send(JSON.stringify({ id: mid, method, params })); });
ws.onmessage = (ev) => {
  const m = JSON.parse(ev.data);
  if (m.id && pending.has(m.id)) { pending.get(m.id)(m.result); pending.delete(m.id); }
  if (m.method === 'Runtime.exceptionThrown') errors.push(JSON.stringify(m.params).slice(0, 200));
};
await new Promise((r) => { ws.onopen = r; });
await send('Runtime.enable');
const ev = async (expression) => (await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true })).result?.value;

// window controls via the native bridge
await ev(`document.querySelector('.ntb-btn[data-win="maximize"]').click(); 'max'`);
await new Promise((r) => setTimeout(r, 700));
const maxed = await ev(`JSON.stringify({w: window.outerWidth, h: window.outerHeight, icon: document.querySelector('.ntb-btn[data-win="maximize"]').title})`);
await ev(`document.querySelector('.ntb-btn[data-win="maximize"]').click(); 'restore'`);
await new Promise((r) => setTimeout(r, 700));
const restored = await ev(`JSON.stringify({w: window.outerWidth, h: window.outerHeight})`);

// live agent turn (read-only)
await ev(`(() => { const ta = document.querySelector('#page-home textarea'); ta.value = 'List the assets folder and tell me in one sentence what logo files exist.'; document.querySelector('#page-home .send').click(); return 'sent'; })()`);
const obs = await ev(`(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const labels = new Set(); let steps = 0;
  for (let i = 0; i < 90; i++) {
    const l = document.querySelector('#waveLabel');
    if (l && document.querySelector('#waveDock').classList.contains('on')) labels.add(l.textContent);
    steps = Math.max(steps, document.querySelectorAll('.step').length);
    if (!window.orionState.working && i > 10) break;
    await sleep(400);
  }
  return JSON.stringify({
    labels: [...labels], steps,
    verbs: [...document.querySelectorAll('.step-verb')].map(x => x.textContent),
    worked: [...document.querySelectorAll('.worked')].map(w => w.textContent),
    waveOff: !document.querySelector('#waveDock').classList.contains('on'),
    answer: (document.querySelector('.a-msg')?.textContent || '').slice(0, 140)
  });
})()`);
const shot = await send('Page.captureScreenshot', { format: 'png' });
const fs = await import('node:fs');
fs.writeFileSync('C:/Users/amr22/AppData/Local/Temp/opencode/orion-desktop-turn.png', Buffer.from(shot.data, 'base64'));
console.log('MAXIMIZED', maxed);
console.log('RESTORED', restored);
console.log('TURN', obs);
console.log('ERRORS', JSON.stringify(errors));
ws.close();
process.exit(0);
