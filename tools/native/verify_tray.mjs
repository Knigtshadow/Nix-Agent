// Close-to-tray residency test: click the native close button, report state.
const list = await (await fetch('http://127.0.0.1:9222/json/list')).json();
const page = list.find((t) => t.type === 'page' && t.url.includes('desktop=1'));
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((r) => { ws.onopen = r; });
ws.send(JSON.stringify({ id: 1, method: 'Runtime.evaluate', params: { expression: `document.querySelector('.ntb-btn[data-win="close"]').click(); 'close-clicked'` } }));
await new Promise((r) => setTimeout(r, 800));
ws.close();
console.log('close clicked');
process.exit(0);
