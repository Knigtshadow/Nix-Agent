const list = await (await fetch('http://127.0.0.1:9222/json/list')).json();
const page = list.find((t) => t.type === 'page' && t.url.includes('desktop=1'));
const ws = new WebSocket(page.webSocketDebuggerUrl);
let id = 0; const pending = new Map();
const send = (method, params = {}) => new Promise((res) => { const mid = ++id; pending.set(mid, res); ws.send(JSON.stringify({ id: mid, method, params })); });
ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m.result); pending.delete(m.id); } };
await new Promise((r) => { ws.onopen = r; });
await send('Runtime.enable'); await send('Page.enable');
const ev = async (expression) => { const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }); return r.result?.value; };
const fs = await import('node:fs');
const dir = 'C:/Users/amr22/AppData/Local/Temp/opencode/';
for (const p of ['settings','home']) {
  await ev(`show('${p}')`);
  await new Promise((r) => setTimeout(r, 1600));
  const st = await ev(`(() => JSON.stringify({ page: document.body.dataset.page, op: getComputedStyle(document.querySelector('#page-${p}')).opacity, h: document.querySelector('#page-${p}')?.getBoundingClientRect().height }))()`);
  console.log(p, st);
  const shot = await send('Page.captureScreenshot', { format: 'png' });
  fs.writeFileSync(dir + 'orion4-' + p + '.png', Buffer.from(shot.data, 'base64'));
}
ws.close(); process.exit(0);
