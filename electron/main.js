/**
 * Nix Agent — Clean Official Electron Desktop Runtime (Zero Antigravity)
 * Attaches to live Nix Agent server (8081 or 8082) or launches tools/server.py silently (windowsHide: true).
 */
const { app, BrowserWindow, session, shell } = require('electron');
const { spawn } = require('child_process');
const fs = require('fs');
const http = require('http');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const CANDIDATE_PORTS = [8081, 8082];
const PERSIST_PARTITION = 'persist:nix-agent';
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
    env: { ...process.env, NIX_PORT: '8081', PYTHONIOENCODING: 'utf-8' },
    windowsHide: true,
    stdio: 'ignore',
    detached: false,
  });

  for (let i = 0; i < 25; i++) {
    await new Promise((r) => setTimeout(r, 400));
    port = await findLivePort();
    if (port) return port;
  }
  return 8081;
}

async function createWindow() {
  const port = await ensureBackendRunning();
  const icoPath = path.join(ROOT, 'assets', 'nix-logo.ico');
  const pngPath = path.join(ROOT, 'assets', 'nix-logo.png');
  const appIcon = fs.existsSync(icoPath) ? icoPath : pngPath;
  mainWin = new BrowserWindow({
    width: 1380,
    height: 880,
    minWidth: 960,
    minHeight: 640,
    title: 'Nix Agent',
    backgroundColor: '#0b0f19',
    icon: appIcon,
    autoHideMenuBar: true,
    webPreferences: {
      partition: PERSIST_PARTITION,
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

app.on('before-quit', () => {
  try {
    const ses = session.fromPartition(PERSIST_PARTITION);
    if (ses && ses.cookies && typeof ses.cookies.flushStore === 'function') {
      ses.cookies.flushStore().catch(() => {});
    }
  } catch (_) {}
});

app.on('window-all-closed', () => {
  if (serverProc && !serverProc.killed) {
    try { serverProc.kill(); } catch (_) {}
  }
  if (process.platform !== 'darwin') app.quit();
});
