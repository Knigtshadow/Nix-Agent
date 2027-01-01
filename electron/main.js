/**
 * Orion — Standalone Electron desktop runtime.
 *
 * The window never loads a web address. The UI is served from the custom
 * `orion://app/` scheme; requests are proxied by this main process to the one
 * Orion server on this computer (port 8082, or ORION_PORT) that every Orion window
 * shares. It is started here only when none is running, and it stays up when this
 * window closes, because other windows may be using it. The session token is read
 * from the server and added to each request, so the renderer never sees it.
 */
const { app, BrowserWindow, session, shell, protocol, net } = require('electron');
const { spawn } = require('child_process');
const fs = require('fs');
const http = require('http');
const path = require('path');

protocol.registerSchemesAsPrivileged([
  {
    scheme: 'orion',
    privileges: { standard: true, secure: true, supportFetchAPI: true, stream: true, corsEnabled: true },
  },
]);

const ROOT = path.resolve(__dirname, '..');
const PERSIST_PARTITION = 'persist:orion';
const APP_ORIGIN = 'orion://app';
const PORT = Number(process.env.ORION_PORT) || 8082;
let secToken = '';
let mainWin = null;

function logDebug(msg) {
  try {
    fs.appendFileSync(path.join(ROOT, '.orion', 'electron_debug.log'), `${new Date().toISOString()} ${msg}\n`);
  } catch (_) {}
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

/** True when Orion answers on the shared port. Also picks up the server's current session token. */
function attach(timeoutMs = 1500) {
  return new Promise((resolve) => {
    const req = http.get(`http://127.0.0.1:${PORT}/`, (res) => {
      let page = '';
      res.setEncoding('utf8');
      res.on('data', (part) => { page += part; });
      res.on('end', () => {
        const found = /orion_sec_token(?:_\d+)?=([^;]+)/.exec((res.headers['set-cookie'] || []).join(';'));
        const ours = page.includes('<title>Orion</title>');
        if (ours && found) secToken = found[1];
        resolve(ours);
      });
    });
    req.on('error', () => resolve(false));
    req.setTimeout(timeoutMs, () => {
      req.destroy();
      resolve(false);
    });
  });
}

async function ensureBackend() {
  if (await attach()) return;
  const py = process.platform === 'win32' ? 'pythonw' : 'python3';
  // Two windows opened together may both get here: the server takes its port exclusively, so one of them wins.
  spawn(py, [path.join(ROOT, 'tools', 'server.py')], {
    cwd: ROOT,
    env: {
      ORION_ENGINE_PROXY: 'http://127.0.0.1:8645',
      ...process.env,
      ORION_HOST: '127.0.0.1',
      ORION_PORT: String(PORT),
      ORION_WORKSPACE: ROOT,
      PYTHONUTF8: '1',
      PYTHONIOENCODING: 'utf-8',
    },
    windowsHide: true,
    stdio: 'ignore',
    detached: true,
  }).unref();
  for (let i = 0; i < 60; i++) {
    await sleep(400);
    if (await attach()) return;
  }
}

/** Proxy every orion:// request to the hidden backend, adding the trusted origin and token. */
function registerProtocol() {
  // Handlers are per-session: register on the partition the window uses.
  session.fromPartition(PERSIST_PARTITION).protocol.handle('orion', async (req) => {
    const u = new URL(req.url);
    const target = `http://127.0.0.1:${PORT}${u.pathname}${u.search}`;
    const headers = new Headers(req.headers);
    headers.set('Origin', `http://127.0.0.1:${PORT}`);
    headers.set('Referer', `http://127.0.0.1:${PORT}/`);
    const init = { method: req.method, headers, redirect: 'follow' };
    if (req.method !== 'GET' && req.method !== 'HEAD' && req.body) {
      init.body = req.body;
      init.duplex = 'half';
    }
    try {
      headers.set('X-Orion-Token', secToken);
      let res = await net.fetch(target, init);
      if (res.status === 401 && await attach() && !init.body) { // the server was restarted and has a new token
        headers.set('X-Orion-Token', secToken);
        res = await net.fetch(target, init);
      }
      if (u.pathname !== '/api/live/audio' || !res.ok) logDebug(`proxy ${req.method} ${u.pathname} -> ${res.status}`); // live voice posts many times a second
      return res;
    } catch (err) {
      logDebug(`proxy ${req.method} ${u.pathname} failed: ${err && err.message}`);
      return new Response(`Orion backend unavailable: ${err && err.message}`, { status: 503 });
    }
  });
}

async function createWindow() {
  // Grant microphone / media permissions for Voice Input & Live Agent
  const ses = session.fromPartition(PERSIST_PARTITION);
  if (ses) {
    const allowedPerms = new Set(['media', 'audioCapture', 'microphone', 'speech-recognition']);
    ses.setPermissionRequestHandler((webContents, permission, callback) => {
      callback(allowedPerms.has(permission));
    });
    if (typeof ses.setPermissionCheckHandler === 'function') {
      ses.setPermissionCheckHandler((webContents, permission) => allowedPerms.has(permission));
    }
  }

  const icoPath = path.join(ROOT, 'assets', 'orion-logo.ico');
  const pngPath = path.join(ROOT, 'assets', 'orion-logo.png');
  const appIcon = fs.existsSync(icoPath) ? icoPath : pngPath;
  mainWin = new BrowserWindow({
    width: 1380,
    height: 880,
    minWidth: 960,
    minHeight: 640,
    title: 'Orion',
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
    if (/^https?:\/\//i.test(url)) {
      shell.openExternal(url);
      return { action: 'deny' };
    }
    return { action: url.startsWith(APP_ORIGIN) ? 'allow' : 'deny' };
  });

  mainWin.webContents.on('will-navigate', (event, targetUrl) => {
    if (!String(targetUrl || '').startsWith(APP_ORIGIN)) {
      event.preventDefault();
      if (/^https?:\/\//i.test(targetUrl)) shell.openExternal(targetUrl);
    }
  });

  mainWin.webContents.on('console-message', (_e, level, message, line, sourceId) => {
    if (level >= 2) logDebug(`console[${level}] ${message} (${sourceId}:${line})`);
  });
  mainWin.webContents.on('did-fail-load', (_e, code, desc, url) => {
    logDebug(`did-fail-load ${code} ${desc} ${url}`);
  });
  mainWin.webContents.on('render-process-gone', (_e, details) => {
    logDebug(`render-process-gone ${details.reason}`);
  });
  try {
    await mainWin.loadURL(`${APP_ORIGIN}/`);
  } catch (err) {
    logDebug(`loadURL failed: ${err && err.message}`);
    throw err;
  }

  // Live hot-reload of the Frontend
  let feTimer = null;
  const frontendDir = path.join(ROOT, 'Frontend');
  try {
    fs.watch(frontendDir, { recursive: true }, (_ev, fname) => {
      if (!fname || !/\.(html|css|js|svg|png)$/i.test(String(fname))) return;
      if (feTimer) clearTimeout(feTimer);
      feTimer = setTimeout(() => {
        if (mainWin && !mainWin.isDestroyed()) mainWin.webContents.reloadIgnoringCache();
      }, 280);
    });
  } catch (_) {}
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (mainWin) {
      if (mainWin.isMinimized()) mainWin.restore();
      mainWin.focus();
    }
  });
  app.whenReady().then(async () => {
    registerProtocol();
    await ensureBackend();
    await createWindow();
  });
}

app.on('before-quit', () => {
  try {
    const ses = session.fromPartition(PERSIST_PARTITION);
    if (ses && ses.cookies && typeof ses.cookies.flushStore === 'function') {
      ses.cookies.flushStore().catch(() => {});
    }
  } catch (_) {}
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit();
});
