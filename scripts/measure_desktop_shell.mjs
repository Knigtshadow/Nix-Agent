// Measure a desktop shell: time until the Orion page is loaded, then private memory
// across its whole process tree. Needs the Orion server already running and Node 22+.
//   node scripts/measure_desktop_shell.mjs electron|tauri [screenshot.png]
import { spawn, execFileSync } from 'node:child_process';
import { writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
const kind = process.argv[2];
const shot = process.argv[3];
const debugPort = 9337;
const shells = {
  electron: [path.join(root, 'node_modules/electron/dist/electron.exe'), [path.join(root, 'electron/main.js'), `--remote-debugging-port=${debugPort}`]],
  tauri: [path.join(root, 'desktop/src-tauri/target/release/OrionAgentDesktop.exe'), []]
};
if (!shells[kind]) throw new Error('first argument: electron or tauri');

const sleep = ms => new Promise(r => setTimeout(r, ms));
const t0 = Date.now();
const [exe, args] = shells[kind];
const child = spawn(exe, args, {
  cwd: root, stdio: 'ignore',
  env: { ...process.env, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: `--remote-debugging-port=${debugPort}` }
});

function cdp(url) {
  const ws = new WebSocket(url);
  let id = 0;
  const waiting = new Map();
  ws.onmessage = e => { const m = JSON.parse(e.data); waiting.get(m.id)?.(m.result); waiting.delete(m.id); };
  const send = (method, params = {}) => new Promise(r => { waiting.set(++id, r); ws.send(JSON.stringify({ id, method, params })); });
  return new Promise((r, j) => { ws.onopen = () => r({ send, close: () => ws.close() }); ws.onerror = j; });
}

try {
  let page = null;
  while (!page && Date.now() - t0 < 60000) {
    await sleep(50);
    try {
      const list = await (await fetch(`http://127.0.0.1:${debugPort}/json`)).json();
      page = list.find(t => t.type === 'page' && /^http:\/\/127\.0\.0\.1:808[12]\//.test(t.url));
    } catch { /* not listening yet */ }
  }
  if (!page) throw new Error('the shell never loaded the Orion page');
  const tab = await cdp(page.webSocketDebuggerUrl);
  const evaluate = async expression => (await tab.send('Runtime.evaluate', { expression, returnByValue: true })).result.value;
  while (!(await evaluate("document.readyState === 'complete' && !!window.N && N.state.models.length > 0"))) await sleep(50);
  const ready = Date.now() - t0;

  await sleep(8000); // let memory settle
  const info = await evaluate(`({ url: location.href, shell: window.__ORION_SHELL__ || null, oldTitleBar: !!document.querySelector('.native-titlebar'), models: N.state.models.length, ua: navigator.userAgent.match(/(Edg|Chrome|Electron)\\/[\\d.]+/g) })`);
  const ps = `$all = Get-CimInstance Win32_Process; $ids = @(${child.pid}); do { $new = @($all | Where-Object { $ids -contains $_.ParentProcessId -and $ids -notcontains $_.ProcessId }).ProcessId; $ids += $new } while ($new.Count); $perf = Get-CimInstance Win32_PerfFormattedData_PerfProc_Process | Where-Object { $ids -contains $_.IDProcess }; "$($perf.Count) $([math]::Round(($perf | Measure-Object WorkingSetPrivate -Sum).Sum / 1MB))"`;
  const [processes, privateMB] = execFileSync('powershell', ['-NoProfile', '-Command', ps]).toString().trim().split(' ').map(Number);

  if (shot) {
    const { data } = await tab.send('Page.captureScreenshot', { format: 'png' });
    writeFileSync(shot, Buffer.from(data, 'base64'));
  }
  console.log(JSON.stringify({ kind, readyMs: ready, processes, privateMB, ...info }));
  tab.close();
} finally {
  execFileSync('taskkill', ['/PID', String(child.pid), '/T', '/F'], { stdio: 'ignore' });
}
