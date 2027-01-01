/** Contract between renderer, preload, main and the agent utility process. Types only. */

export type WorkspaceMode = 'code' | 'image' | 'video' | 'film3d';
export type Decision = 'allow' | 'deny';
export type ShellKind = 'powershell' | 'gitbash';

export interface ProviderConfig {
  kind: 'cloud' | 'local';
  /** OpenAI-compatible base URL, e.g. http://127.0.0.1:11434/v1 for Ollama. */
  baseUrl: string;
  model: string;
}

export interface ChatRequest {
  chatId: string;
  text: string;
  provider: ProviderConfig;
}

export interface ApprovalRequest {
  id: string;
  chatId: string;
  tool: 'write_file' | 'edit_diff' | 'run_terminal_command' | 'mcp';
  summary: string;
  /** Full command or unified diff, shown to the user before they decide. */
  detail: string;
}

export type AgentEvent =
  | { type: 'token'; chatId: string; text: string }
  | { type: 'tool-start'; chatId: string; callId: string; tool: string; input: string }
  | { type: 'tool-end'; chatId: string; callId: string; ok: boolean; output: string }
  | { type: 'diff'; chatId: string; path: string; before: string; after: string }
  | { type: 'mode'; chatId: string; mode: WorkspaceMode }
  | { type: 'done'; chatId: string }
  | { type: 'error'; chatId: string; message: string };

/** main -> agent utility process */
export type HostCommand =
  | { type: 'chat'; request: ChatRequest; workspace: string }
  | { type: 'cancel'; chatId: string }
  | { type: 'approval'; id: string; decision: Decision };

/** agent utility process -> main */
export type HostMessage = AgentEvent | ({ type: 'approval-request' } & ApprovalRequest);

export interface Channels {
  chatSend: 'chat:send';
  chatCancel: 'chat:cancel';
  agentEvent: 'agent:event';
  approvalRequest: 'approval:request';
  approvalRespond: 'approval:respond';
  workspaceChoose: 'workspace:choose';
  termCreate: 'term:create';
  termWrite: 'term:write';
  termResize: 'term:resize';
  termKill: 'term:kill';
  termData: 'term:data';
  termExit: 'term:exit';
}

export type Unsubscribe = () => void;

export interface OrionApi {
  chat: {
    send(request: ChatRequest): Promise<void>;
    cancel(chatId: string): Promise<void>;
    onEvent(listener: (event: AgentEvent) => void): Unsubscribe;
  };
  approvals: {
    onRequest(listener: (request: ApprovalRequest) => void): Unsubscribe;
    respond(id: string, decision: Decision): Promise<boolean>;
  };
  workspace: { choose(): Promise<string | null> };
  terminal: {
    create(shell: ShellKind, cols: number, rows: number): Promise<string>;
    write(id: string, data: string): void;
    resize(id: string, cols: number, rows: number): void;
    kill(id: string): Promise<void>;
    onData(listener: (id: string, data: string) => void): Unsubscribe;
    onExit(listener: (id: string, code: number) => void): Unsubscribe;
  };
}
