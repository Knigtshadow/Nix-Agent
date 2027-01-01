import { app, BrowserWindow, dialog, nativeTheme, session, shell, type WebContents } from 'electron';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { hasServer, isOrion, orionPort, startServer } from './backend';

const DEFAULT_ROOT = 'D:\\AI projects\\Orion';
const SPLASH = join(__dirname, '..', 'shell.html');
const WEB_PREFERENCES = { contextIsolation: true, nodeIntegration: false, sandbox: true, webSecurity: true } as const;

let win: BrowserWindow | null = null;
/** The one web origin the app trusts, known once the server answers. */
let origin: string | undefined;

const settingsFile = (): string => join(app.getPath('userData'), 'settings.json');

function savedRoot(): string | undefined {
  try {
    const { projectRoot } = JSON.parse(readFileSync(settingsFile(), 'utf8')) as { projectRoot?: unknown };
    return typeof projectRoot === 'string' ? projectRoot : undefined;
  } catch {
    return undefined;
  }
}

function saveRoot(projectRoot: string): void {
  if (projectRoot === savedRoot()) return;
  mkdirSync(app.getPath('userData'), { recursive: true });
  writeFileSync(settingsFile(), JSON.stringify({ projectRoot }, null, 2));
}

/** ORION_ROOT, the saved folder or the default; asks when tools/server.py is not there. */
async function projectRoot(parent: BrowserWindow): Promise<string | undefined> {
  const fromEnv = process.env['ORION_ROOT'];
  if (fromEnv && hasServer(fromEnv)) return fromEnv;
  let root = savedRoot() ?? DEFAULT_ROOT;
  while (!hasServer(root)) {
    const { response } = await dialog.showMessageBox(parent, {
      type: 'warning', title: 'Orion', buttons: ['Choose folder', 'Quit'], defaultId: 0, cancelId: 1,
      message: 'The Orion project folder was not found.', detail: `There is no tools\\server.py in ${root}.`,
    });
    if (response !== 0) return undefined;
    const picked = await dialog.showOpenDialog(parent, { title: 'Choose the Orion project folder', properties: ['openDirectory'] });
    if (!picked.canceled && picked.filePaths[0]) root = picked.filePaths[0];
  }
  saveRoot(root);
  return root;
}

/** Shows the splash page, finds or starts the shared server, then opens its page. */
async function connect(window: BrowserWindow): Promise<void> {
  try {
    await window.loadFile(SPLASH);
    const port = orionPort();
    if (!await isOrion(port)) {
      const root = await projectRoot(window);
      if (root === undefined) return app.quit();
      await startServer(root, port);
    }
    if (window.isDestroyed()) return;
    origin = `http://127.0.0.1:${port}`;
    /* A failed load is reported by did-fail-load. */
    await window.loadURL(`${origin}/`).catch(() => undefined);
  } catch (error) {
    if (!window.isDestroyed()) await offerRetry(window, error instanceof Error ? error.message : String(error));
  }
}

async function offerRetry(window: BrowserWindow, detail: string): Promise<void> {
  const { response } = await dialog.showMessageBox(window, {
    type: 'error', title: 'Orion', buttons: ['Try again', 'Quit'], defaultId: 0, cancelId: 1,
    message: 'Orion could not be opened.', detail,
  });
  if (response === 0) void connect(window);
  else app.quit();
}

function isLocal(url: string): boolean {
  try {
    return origin !== undefined && new URL(url).origin === origin;
  } catch {
    return false;
  }
}

function openExternal(url: string): void {
  if (/^https?:\/\//i.test(url)) void shell.openExternal(url);
}

/** Applies to the main window and to any window the page opens (such as Google sign-in). */
function guard(contents: WebContents): void {
  contents.on('will-navigate', details => {
    if (isLocal(details.url)) return;
    details.preventDefault();
    openExternal(details.url);
  });
  contents.on('will-redirect', details => {
    if (!details.isMainFrame || isLocal(details.url)) return;
    details.preventDefault();
    openExternal(details.url);
    if (contents !== win?.webContents) BrowserWindow.fromWebContents(contents)?.close();
  });
  contents.setWindowOpenHandler(({ url }) => {
    if (isLocal(url)) {
      return { action: 'allow', overrideBrowserWindowOptions: { autoHideMenuBar: true, backgroundColor: '#111114', webPreferences: WEB_PREFERENCES } };
    }
    openExternal(url);
    return { action: 'deny' };
  });
  contents.on('will-attach-webview', event => event.preventDefault());
}

/** Microphone, copy buttons and "task finished" notices, for the Orion page only. No camera, no screen capture. */
function limitPermissions(): void {
  const simple = new Set<string>(['clipboard-sanitized-write', 'notifications']);
  session.defaultSession.setPermissionRequestHandler((_contents, permission, done, details) => {
    const types = 'mediaTypes' in details ? details.mediaTypes ?? [] : [];
    const microphone = permission === 'media' && types.length > 0 && types.every(type => type === 'audio');
    done(details.isMainFrame && isLocal(details.requestingUrl) && (microphone || simple.has(permission)));
  });
  session.defaultSession.setPermissionCheckHandler((_contents, permission, requestingOrigin, details) =>
    details.isMainFrame && isLocal(requestingOrigin) &&
    ((permission === 'media' && details.mediaType === 'audio') || simple.has(permission)));
}

function createWindow(): void {
  const window = new BrowserWindow({
    title: 'Orion', width: 1380, height: 880, minWidth: 960, minHeight: 640, center: true,
    backgroundColor: '#111114', autoHideMenuBar: true, webPreferences: WEB_PREFERENCES,
  });
  win = window;
  window.on('closed', () => { win = null; });
  window.webContents.on('did-fail-load', (_event, code, reason, url, isMainFrame) => {
    /* -3 is a load replaced by another one. */
    if (isMainFrame && code !== -3 && isLocal(url)) void offerRetry(window, `The Orion server is not answering (${reason}).`);
  });
  void connect(window);
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (!win) return;
    if (win.isMinimized()) win.restore();
    win.focus();
  });
  app.on('web-contents-created', (_event, contents) => guard(contents));
  app.on('window-all-closed', () => app.quit());
  void app.whenReady().then(() => {
    nativeTheme.themeSource = 'dark';
    limitPermissions();
    createWindow();
  });
}
