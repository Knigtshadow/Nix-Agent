// Verify all new features in the native Nix Agent app.
const list = await (await fetch('http://127.0.0.1:9222/json/list')).json();
const page = list.find((t) => t.type === 'page' && t.url.includes('desktop=1'));
if (!page) { console.log('NO PAGE', list.map(p=>p.url)); process.exit(1); }
const ws = new WebSocket(page.webSocketDebuggerUrl);
let id = 0; const pending = new Map(); const errors = [];
const send = (method, params = {}) => new Promise((res) => { const mid = ++id; pending.set(mid, res); ws.send(JSON.stringify({ id: mid, method, params })); });
ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m.result); pending.delete(m.id); } if (m.method === 'Runtime.exceptionThrown') errors.push(JSON.stringify(m.params).slice(0, 200)); };
await new Promise((r) => { ws.onopen = r; });
await send('Runtime.enable');
await new Promise((r) => setTimeout(r, 2500));
const ev = async (expression) => { const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }); return r.result?.value; };

// Part 1: structure + new pages + background
const structure = await ev(`(() => {
  const navs = [...document.querySelectorAll('.sidebar .nav[data-page]')].map(n => ({ page: n.dataset.page, label: n.textContent.trim() }));
  return JSON.stringify({
    ready: !!document.querySelector('#app')?.classList.contains('ready'),
    nativeBridge: !!window.nixNative,
    titlebar: !!document.querySelector('.native-titlebar'),
    navs,
    pages: ['browser','terminal','swarm'].map(p => ({ p, exists: !!document.querySelector('#page-'+p) })),
    miniAmbient: !!document.querySelector('#miniAmbient'),
    miniModeSetter: typeof window.__setMiniMode === 'function',
    settingsRows: document.querySelectorAll('#page-settings .setrow').length,
    composerFrame: (() => { const d=document.querySelector('#page-home .composer'); return d?{bg:getComputedStyle(d).backgroundColor,radius:getComputedStyle(d).borderRadius}:null; })()
  });
})()`);
console.log('STRUCTURE', structure);

// Part 2: navigate to each new page and verify rendering
for (const p of ['browser','terminal','swarm']) {
  await ev(`show('${p}')`);
  await new Promise((r) => setTimeout(r, 1200));
  const info = await ev(`(() => {
    const page=document.querySelector('#page-'+'${p}');
    return JSON.stringify({ page:'${p}', visible: page?.classList.contains('on'), bodyPage: document.body.dataset.page, innerLen: page?.innerHTML.length, title: (()=>{const t=document.querySelector('#appbarTitle');return t?t.textContent:null;})() });
  })()`);
  console.log('PAGE', info);
}

// Part 3: test terminal command
await ev(`show('terminal')`);
await new Promise((r) => setTimeout(r, 3500));
const term = await ev(`(() => JSON.stringify({ status: document.querySelector('#termStatus')?.textContent, screenLen: document.querySelector('#termScreen')?.textContent.length }))()`);
console.log('TERMINAL', term);

// Part 4: test browser fetch via UI
await ev(`show('browser'); browserGo('https://example.com')`);
await new Promise((r) => setTimeout(r, 5000));
const br = await ev(`(() => { const b=document.querySelector('#brBody'); return JSON.stringify({ hasMeta: !!b?.querySelector('.browser-meta'), contentLen: b?.querySelector('.browser-content')?.textContent.length||0, hasEmpty: !!b?.querySelector('.browser-empty'), hasLoading: !!b?.querySelector('.browser-loading') }); })()`);
console.log('BROWSER', br);

// Part 5: swarm form
await ev(`show('swarm'); document.querySelector('#swarmNew').click()`);
const sw = await ev(`(() => JSON.stringify({ formOpen: document.querySelector('#swarmForm')?.classList.contains('on'), swarmListExists: !!document.querySelector('#swarmList') }))()`);
console.log('SWARM', sw);

console.log('ERRORS', JSON.stringify(errors));
ws.close();
process.exit(0);
