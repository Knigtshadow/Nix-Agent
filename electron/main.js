/**
 * Nix Agent 2 — Clean Official Electron Desktop Runtime (Zero Antigravity)
 * Attaches to live NA2 server (8082 or 8081) or launches tools/server.py silently (windowsHide: true).
 */
const { app, BrowserWindow, shell } = require('electron');
const { spawn } = require('child_process');
const http = require('http');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const CANDIDATE_PORTS = [8082, 8081];
let serverProc = null;
let mainWin = null;

function probePort(port, timeoutMs = 1000) {
  return new Promise((resolve) => {
    const req = http.get(`http://127.0.0.1:${port}/`, (res) => {
      res.resume();
      resolve(res.statusCode >= 200 && res.statusCode < 500);
    });
    req.on('error', () => resolve(false));
    req.setTimeout(timeoutMs, () => {
      req.destroy();
      resolve(false);
    });
  });
}

async function findLivePort() {
  for (const p of CANDIDATE_PORTS) {
    if (await probePort(p)) return p;
  }
  return null;
}

async function ensureBackendRunning() {
  let port = await findLivePort();
  if (port) return port;

  const py = process.platform === 'win32' ? 'pythonw' : 'python3';
  serverProc = spawn(py, [path.join(ROOT, 'tools', 'server.py')], {
    cwd: ROOT,
    windowsHide: true,
    stdio: 'ignore',
    detached: false,
  });

  for (let i = 0; i < 25; i++) {
    await new Promise((r) => setTimeout(r, 400));
    port = await findLivePort();
    if (port) return port;
  }
  return 8082;
}

async function createWindow() {
  const port = await ensureBackendRunning();
  mainWin = new BrowserWindow({
    width: 1380,
    height: 880,
    minWidth: 960,
    minHeight: 640,
    title: 'Nix Agent 2',
    backgroundColor: '#0b0f19',
    icon: path.join(ROOT, 'icon.png'),
    autoHideMenuBar: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  mainWin.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) shell.openExternal(url);
    return { action: 'deny' };
  });

  await mainWin.loadURL(`http://127.0.0.1:${port}/`);
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) { app.quit(); } else {
  app.on("second-instance", () => { if (mainWin) { if (mainWin.isMinimized()) mainWin.restore(); mainWin.focus(); } });
}
app.whenReady().then(createWindow);

app.on('window-all-closed', () => {
  if (serverProc && !serverProc.killed) {
    try { serverProc.kill(); } catch (_) {}
  }
  if (process.platform !== 'darwin') app.quit();
});
