import { contextBridge, ipcRenderer, type IpcRendererEvent } from 'electron';
/* A sandboxed preload cannot require local files, so only types come from ./shared. */
import type { Channels, OrionApi, Unsubscribe } from './shared/ipc';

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

function subscribe<A extends unknown[]>(channel: string, listener: (...args: A) => void): Unsubscribe {
  const wrapped = (_event: IpcRendererEvent, ...args: unknown[]) => listener(...(args as A));
  ipcRenderer.on(channel, wrapped);
  return () => { ipcRenderer.removeListener(channel, wrapped); };
}

const api: OrionApi = {
  chat: {
    send: request => ipcRenderer.invoke(CH.chatSend, request),
    cancel: chatId => ipcRenderer.invoke(CH.chatCancel, chatId),
    onEvent: listener => subscribe(CH.agentEvent, listener),
  },
  approvals: {
    onRequest: listener => subscribe(CH.approvalRequest, listener),
    respond: (id, decision) => ipcRenderer.invoke(CH.approvalRespond, id, decision),
  },
  workspace: { choose: () => ipcRenderer.invoke(CH.workspaceChoose) },
  terminal: {
    create: (shell, cols, rows) => ipcRenderer.invoke(CH.termCreate, shell, cols, rows),
    write: (id, data) => ipcRenderer.send(CH.termWrite, id, data),
    resize: (id, cols, rows) => ipcRenderer.send(CH.termResize, id, cols, rows),
    kill: id => ipcRenderer.invoke(CH.termKill, id),
    onData: listener => subscribe(CH.termData, listener),
    onExit: listener => subscribe(CH.termExit, listener),
  },
};

contextBridge.exposeInMainWorld('orion', api);
