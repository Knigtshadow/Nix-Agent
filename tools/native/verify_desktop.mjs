// Verify the running Orion desktop shell over the loopback CDP channel.
// Usage: node tools/native/verify_desktop.mjs <screenshot-out.png>
const list = await (await fetch('http://127.0.0.1:9222/json/list')).json();
const page = list.find((t) => t.type === 'page' && t.url.includes('desktop=1')) ||
             list.find((t) => t.type === 'page');
if (!page) { console.log('NO PAGE TARGET:', JSON.stringify(list)); process.exit(1); }
console.log('TARGET', page.url);

const ws = new WebSocket(page.webSocketDebuggerUrl);
let id = 0;
const pending = new Map();
const errors = [];
const send = (method, params = {}) => new Promise((res, rej) => {
  const mid = ++id;
  pending.set(mid, { res, rej });
  ws.send(JSON.stringify({ id: mid, method, params }));
});
ws.onmessage = (ev) => {
  const m = JSON.parse(ev.data);
  if (m.id && pending.has(m.id)) { pending.get(m.id).res(m.result); pending.delete(m.id); }
  if (m.method === 'Runtime.exceptionThrown') errors.push('EXC ' + JSON.stringify(m.params.exceptionDetails?.exception?.description || m.params).slice(0, 300));
  if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') errors.push('CON ' + (m.params.args || []).map((a) => a.value || a.description || '').join(' ').slice(0, 300));
};
await new Promise((r) => { ws.onopen = r; });
await send('Page.enable');
await send('Runtime.enable');
await new Promise((r) => setTimeout(r, 2500));

const expr = `(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  for (let i = 0; i < 40; i++) {
    if (document.querySelector('#app')?.classList.contains('ready') && window.state?.models?.length) break;
    await sleep(250);
  }
  return JSON.stringify({
    url: location.href,
    ready: document.querySelector('#app')?.classList.contains('ready'),
    nativeBridge: !!window.orionNative,
    titlebar: !!document.querySelector('.native-titlebar'),
    heroGl: document.querySelector('#heroWrap')?.classList.contains('has-gl'),
    crumbGone: !document.querySelector('.crumb'),
    poweredGone: !document.body.innerText.includes('Powered by'),
    openEditorGone: !document.querySelector('#openEditor'),
    models: window.state?.models?.length,
    effort: window.state?.effort,
    waveDock: !!document.querySelector('#waveDock'),
    ambient: !!document.querySelector('#ambientBg'),
    bodyPadTop: getComputedStyle(document.body).paddingTop
  });
})()`;
const r = await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
console.log('STATE', r.result?.value);
console.log('ERRORS', JSON.stringify(errors));

const shot = await send('Page.captureScreenshot', { format: 'png' });
const fs = await import('node:fs');
fs.writeFileSync(process.argv[2] || 'orion-desktop.png', Buffer.from(shot.data, 'base64'));
console.log('SHOT saved to', process.argv[2] || 'orion-desktop.png');
ws.close();
process.exit(0);
