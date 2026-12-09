// Verify responsive design across viewports via CDP Emulation.setDeviceMetricsOverride.
const list = await (await fetch('http://127.0.0.1:9222/json/list')).json();
const page = list.find((t) => t.type === 'page' && t.url.includes('desktop=1'));
if (!page) { console.log('NO PAGE'); process.exit(1); }
const ws = new WebSocket(page.webSocketDebuggerUrl);
let id = 0; const pending = new Map(); const errors = [];
const send = (method, params = {}) => new Promise((res) => { const mid = ++id; pending.set(mid, res); ws.send(JSON.stringify({ id: mid, method, params })); });
ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m.result); pending.delete(m.id); } if (m.method === 'Runtime.exceptionThrown') errors.push(JSON.stringify(m.params).slice(0, 200)); };
await new Promise((r) => { ws.onopen = r; });
await send('Runtime.enable'); await send('Page.enable');
const ev = async (expression) => { const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }); return r.result?.value; };
await ev(`(async () => { const s=ms=>new Promise(r=>setTimeout(r,ms)); for(let i=0;i<40;i++){if(document.querySelector('#app')?.classList.contains('ready'))break;await s(250);} return 'ready'; })()`);

const sizes = [
  { name: 'ultrawide', w: 1920, h: 1080 },
  { name: 'desktop', w: 1440, h: 900 },
  { name: 'laptop', w: 1100, h: 720 },
  { name: 'tablet', w: 820, h: 1180 },
  { name: 'phone', w: 390, h: 844 },
];
for (const s of sizes) {
  await send('Emulation.setDeviceMetricsOverride', { width: s.w, height: s.h, deviceScaleFactor: 1, mobile: s.w < 700 });
  await new Promise((r) => setTimeout(r, 700));
  const info = await ev(`(() => {
    const main=document.querySelector('.main'), side=document.querySelector('.sidebar'), comp=document.querySelector('#page-home .composer'), art=document.querySelector('#art');
    const mr=main.getBoundingClientRect(), cr=comp.getBoundingClientRect(), sr=side.getBoundingClientRect();
    const cs=getComputedStyle(document.body);
    return JSON.stringify({
      density: document.body.dataset.density,
      innerW: window.innerWidth,
      mainW: Math.round(mr.width), mainH: Math.round(mr.height),
      sidebarW: Math.round(sr.width), sidebarPos: getComputedStyle(side).position,
      composerW: Math.round(cr.width), composerRight: Math.round(cr.right),
      overflowX: document.documentElement.scrollWidth > window.innerWidth,
      artPos: getComputedStyle(art).position,
      greetingFont: getComputedStyle(document.querySelector('.greeting')).fontSize,
      chatPad: getComputedStyle(document.querySelector('.chat')).padding,
      dockScrim: document.body.classList.contains('dock-open')
    });
  })()`);
  console.log(s.name, info);
}
// Clear override.
await send('Emulation.clearDeviceMetricsOverride');
await new Promise((r) => setTimeout(r, 500));
console.log('ERRORS', JSON.stringify(errors));
ws.close(); process.exit(0);
