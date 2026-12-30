import { app, BrowserWindow, dialog, ipcMain, net, protocol, session, shell, utilityProcess, type IpcMainEvent, type IpcMainInvokeEvent, type UtilityProcess } from 'electron';
import { existsSync } from 'node:fs';
import { isAbsolute, join, relative, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { ApprovalBroker } from './approvals';
import { clampSize, TerminalManager } from './terminals';
import type { AgentEvent, Channels, ChatRequest, HostCommand, HostMessage } from './shared/ipc';

const CH: Channels = {
  chatSend: 'chat:send',
  chatCancel: 'chat:cancel',
  agentEvent: 'agent:event',
  approvalRequest: 'approval:request',
  approvalRespond: 'approval:respond',
  workspaceChoose: 'workspace:choose',
  termCreate: 'term:create',
  termWrite: 'term:write',
  termResize: 'term:resize',
  termKill: 'term:kill',
  termData: 'term:data',
  termExit: 'term:exit',
};

const ROOT = app.getAppPath();
const RENDERER_DIR = join(ROOT, 'dist', 'renderer');
const AGENT_HOST = join(ROOT, 'out', 'agent-core', 'host.js');
const DEV_URL = app.isPackaged ? undefined : process.env['ORION_DEV_URL'];
const APP_ORIGIN = 'app://orion';
const CSP = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; " +
  "media-src 'self' blob:; worker-src 'self' blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'";

protocol.registerSchemesAsPrivileged([{ scheme: 'app', privileges: { standard: true, secure: true, supportFetchAPI: true } }]);

let win: BrowserWindow | null = null;
let agent: UtilityProcess | null = null;
let workspace: string | null = null;
const approvals = new ApprovalBroker();
const activeChats = new Set<string>();

const toRenderer = (channel: string, ...args: unknown[]): void => {
  if (win && !win.isDestroyed()) win.webContents.send(channel, ...args);
};
const terminals = new TerminalManager(
  (id, data) => toRenderer(CH.termData, id, data),
  (id, code) => toRenderer(CH.termExit, id, code),
);

/** Serves only the built renderer (and the fallback page), never arbitrary files. */
function serveApp(): void {
  protocol.handle('app', async request => {
    const url = new URL(request.url);
    const built = existsSync(join(RENDERER_DIR, 'index.html'));
    const base = built ? RENDERER_DIR : join(ROOT, 'out');
    const name = url.pathname === '/' ? (built ? 'index.html' : 'shell.html') : decodeURIComponent(url.pathname).slice(1);
    const file = resolve(base, name);
    const inside = relative(base, file);
    const allowed = url.host === 'orion' && inside !== '' && !inside.startsWith('..') && !isAbsolute(inside) && (built || inside === 'shell.html');
    if (!allowed || !existsSync(file)) return new Response('Not found', { status: 404 });
    const response = await net.fetch(pathToFileURL(file).toString());
    const headers = new Headers(response.headers);
    headers.set('Content-Security-Policy', CSP);
    headers.set('X-Content-Type-Options', 'nosniff');
    return new Response(response.body, { status: response.status, headers });
  });
}

const trustedOrigin = (url: string): boolean =>
  url.startsWith(`${APP_ORIGIN}/`) || (!!DEV_URL && new URL(url).origin === new URL(DEV_URL).origin);

/** Every IPC message must come from the top frame of our own window. */
function fromApp(event: IpcMainInvokeEvent | IpcMainEvent): boolean {
  const frame = event.senderFrame;
  return !!win && !!frame && event.sender === win.webContents && frame === win.webContents.mainFrame && trustedOrigin(frame.url);
}

function handle(channel: string, fn: (...args: unknown[]) => unknown): void {
  ipcMain.handle(channel, (event, ...args: unknown[]) => {
    if (!fromApp(event)) throw new Error('Blocked: untrusted sender.');
    return fn(...args);
  });
}

function isChatRequest(value: unknown): value is ChatRequest {
  const r = value as Partial<ChatRequest> | null;
  return !!r && typeof r.chatId === 'string' && typeof r.text === 'string' && r.text.length <= 1_000_000 &&
    !!r.provider && (r.provider.kind === 'cloud' || r.provider.kind === 'local') &&
    typeof r.provider.model === 'string' && typeof r.provider.baseUrl === 'string' && /^https?:\/\//i.test(r.provider.baseUrl);
}

function startAgent(): UtilityProcess {
  if (agent) return agent;
  if (!existsSync(AGENT_HOST)) throw new Error('The agent core is not built yet.');
  const child = utilityProcess.fork(AGENT_HOST, [], { serviceName: 'orion-core' });
  child.on('message', (message: HostMessage) => {
    if (message.type === 'approval-request') {
      const { type: _type, ...request } = message;
      approvals.open(request.id, decision => child.postMessage({ type: 'approval', id: request.id, decision } satisfies HostCommand));
      toRenderer(CH.approvalRequest, request);
      return;
    }
    if (message.type === 'done' || message.type === 'error') activeChats.delete(message.chatId);
    toRenderer(CH.agentEvent, message);
  });
  child.on('exit', code => {
    agent = null;
    approvals.denyAll();
    for (const chatId of activeChats) toRenderer(CH.agentEvent, { type: 'error', chatId, message: `Agent core stopped (code ${code}).` } satisfies AgentEvent);
    activeChats.clear();
  });
  agent = child;
  return child;
}

function registerIpc(): void {
  handle(CH.chatSend, request => {
    if (!isChatRequest(request)) throw new Error('Invalid chat request.');
    if (!workspace) throw new Error('Choose a workspace folder first.');
    startAgent().postMessage({ type: 'chat', request, workspace } satisfies HostCommand);
    activeChats.add(request.chatId);
  });
  handle(CH.chatCancel, chatId => {
    if (typeof chatId !== 'string') return;
    agent?.postMessage({ type: 'cancel', chatId } satisfies HostCommand);
  });
  handle(CH.approvalRespond, (id, decision) =>
    typeof id === 'string' && (decision === 'allow' || decision === 'deny') ? approvals.resolve(id, decision) : false);
  /* The folder comes from the native dialog only; the renderer cannot name a path. */
  handle(CH.workspaceChoose, async () => {
    if (!win) return null;
    const picked = await dialog.showOpenDialog(win, { properties: ['openDirectory', 'createDirectory'] });
    if (!picked.canceled && picked.filePaths[0]) workspace = picked.filePaths[0];
    return workspace;
  });
  handle(CH.termCreate, (kind, cols, rows) => {
    if (kind !== 'powershell' && kind !== 'gitbash') throw new Error('Unknown shell.');
    if (!workspace) throw new Error('Choose a workspace folder first.');
    return terminals.create(kind, workspace, clampSize(cols, 80), clampSize(rows, 24));
  });
  handle(CH.termKill, id => { if (typeof id === 'string') terminals.kill(id); });
  ipcMain.on(CH.termWrite, (event, id: unknown, data: unknown) => {
    if (fromApp(event) && typeof id === 'string' && typeof data === 'string') terminals.write(id, data);
  });
  ipcMain.on(CH.termResize, (event, id: unknown, cols: unknown, rows: unknown) => {
    if (fromApp(event) && typeof id === 'string') terminals.resize(id, clampSize(cols, 80), clampSize(rows, 24));
  });
}

function createWindow(): void {
  win = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 960,
    minHeight: 640,
    show: false,
    backgroundColor: '#0b0f19',
    autoHideMenuBar: true,
    webPreferences: {
      preload: join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
    },
  });
  win.once('ready-to-show', () => win?.show());
  win.on('closed', () => { win = null; approvals.denyAll(); terminals.killAll(); });
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https:\/\//i.test(url)) void shell.openExternal(url);
    return { action: 'deny' };
  });
  win.webContents.on('will-navigate', (event, url) => { if (!trustedOrigin(url)) event.preventDefault(); });
  void win.loadURL(DEV_URL ?? `${APP_ORIGIN}/`);
}

async function checkForUpdates(): Promise<void> {
  if (!app.isPackaged || !existsSync(join(process.resourcesPath, 'app-update.yml'))) return;
  /* Typed locally so the shell type-checks without the package's declarations. */
  const { autoUpdater } = require('electron-updater') as { autoUpdater: { checkForUpdatesAndNotify(): Promise<unknown> } };
  await autoUpdater.checkForUpdatesAndNotify();
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (!win) return;
    if (win.isMinimized()) win.restore();
    win.focus();
  });
  void app.whenReady().then(() => {
    session.defaultSession.setPermissionRequestHandler((_wc, _permission, done) => done(false));
    session.defaultSession.setPermissionCheckHandler(() => false);
    serveApp();
    registerIpc();
    createWindow();
    checkForUpdates().catch(error => console.error('Update check failed:', error));
  });
  app.on('window-all-closed', () => app.quit());
  app.on('before-quit', () => { approvals.denyAll(); terminals.killAll(); agent?.kill(); });
}
