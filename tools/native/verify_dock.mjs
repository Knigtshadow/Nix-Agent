// Verify the new right-dock tabbed workspace + sidebar groups + model validation.
const list = await (await fetch('http://127.0.0.1:9222/json/list')).json();
const page = list.find((t) => t.type === 'page' && t.url.includes('desktop=1'));
if (!page) { console.log('NO PAGE'); process.exit(1); }
const ws = new WebSocket(page.webSocketDebuggerUrl);
let id = 0; const pending = new Map(); const errors = [];
const send = (method, params = {}) => new Promise((res) => { const mid = ++id; pending.set(mid, res); ws.send(JSON.stringify({ id: mid, method, params })); });
ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m.result); pending.delete(m.id); } if (m.method === 'Runtime.exceptionThrown') errors.push(JSON.stringify(m.params).slice(0, 200)); };
await new Promise((r) => { ws.onopen = r; });
await send('Runtime.enable');
const ev = async (expression) => { const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }); return r.result?.value; };
await ev(`(async () => { const s=ms=>new Promise(r=>setTimeout(r,ms)); for(let i=0;i<40;i++){if(document.querySelector('#app')?.classList.contains('ready'))break;await s(250);} return 'ready'; })()`);

// Sidebar groups + projects
const side = await ev(`(() => JSON.stringify({
  navLabels: [...document.querySelectorAll('.nav-lbl')].map(x=>x.textContent.trim()),
  dockNavs: [...document.querySelectorAll('.dock-nav')].map(x=>({dock:x.dataset.dock, sidebar:x.closest('.sidebar')?true:false})),
  projects: document.querySelectorAll('#projList .proj-item').length,
  settingsNavs: [...document.querySelectorAll('.sidebar .nav[data-page="settings"]')].length,
  convSection: !!document.querySelector('#convList')
}))()`);
console.log('SIDEBAR', side);

// Open a conversation then a dock tool from home: left must be chat, right dock on.
await ev(`openDock('terminal',{fromHome:true})`);
await new Promise((r) => setTimeout(r, 2500));
const term = await ev(`(() => JSON.stringify({
  bodyPage: document.body.dataset.page,
  leftChat: !!document.querySelector('#page-conversation')?.classList.contains('on'),
  artOn: document.querySelector('#art')?.classList.contains('on'),
  activeTab: document.querySelector('#artTabs button.on')?.dataset.dock || document.querySelector('#artTabs button.on')?.dataset.t,
  dockPanesOn: document.querySelector('#dockPanes')?.classList.contains('on'),
  terminalPaneOn: !!document.querySelector('[data-pane="terminal"]')?.classList.contains('on'),
  termScreen: document.querySelector('#termScreen')?.textContent.length||0,
  mainSplit: getComputedStyle(document.querySelector('.main')).marginRight
}))()`);
console.log('DOCK_TERMINAL', term);

// Open browser + swarm as additional tabs, switch, verify independent panes.
await ev(`openDock('browser')`);
await ev(`browserGo('https://example.com')`);
await new Promise((r) => setTimeout(r, 4000));
await ev(`openDock('swarm')`);
await new Promise((r) => setTimeout(r, 800));
const tabs = await ev(`(() => JSON.stringify({
  openTabs: [...document.querySelectorAll('#artTabs button[data-dock]')].filter(b=>b.style.display!=='none').map(b=>b.dataset.dock),
  active: document.querySelector('#artTabs button.on')?.dataset.dock || document.querySelector('#artTabs button.on')?.dataset.t,
  panes: [...document.querySelectorAll('#dockPanes .dock-pane')].map(p=>({p:p.dataset.pane,on:p.classList.contains('on'),len:p.textContent.length})),
  browserContent: document.querySelector('#brBody .browser-content')?.textContent.length||0
}))()`);
console.log('TABS', tabs);

// Switch back to terminal tab — session must survive.
await ev(`activateDock('terminal')`);
await new Promise((r) => setTimeout(r, 900));
const back = await ev(`(() => JSON.stringify({ active: document.querySelector('#artTabs button.on')?.dataset.dock, screenLen: document.querySelector('#termScreen')?.textContent.length||0, session: typeof termSession!=='undefined' ? termSession : null }))()`);
console.log('BACK_TO_TERMINAL', back);

// Close a tab.
await ev(`closeDockTab('browser')`);
const closed = await ev(`(() => JSON.stringify({ browserTabHidden: document.querySelector('#artTabs button[data-dock="browser"]')?.style.display==='none', active: document.querySelector('#artTabs button.on')?.dataset.dock||document.querySelector('#artTabs button.on')?.dataset.t }))()`);
console.log('CLOSE_TAB', closed);

console.log('ERRORS', JSON.stringify(errors));
ws.close(); process.exit(0);
