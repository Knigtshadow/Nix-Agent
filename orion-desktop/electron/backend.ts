/* The one Orion server every window on this PC shares: attach to it, or start tools/server.py hidden
   and leave it running. No Electron imports, so it can be tested with plain Node. */
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { get } from 'node:http';
import { join } from 'node:path';

const PAGE_MARK = '<title>Orion</title>';
const PAGE_LIMIT = 16 * 1024;
const START_TRIES = 50;
const START_DELAY_MS = 400;

/** The shared server's port: 8082 unless ORION_PORT says otherwise. */
export function orionPort(env: NodeJS.ProcessEnv = process.env): number {
  const port = Number(env['ORION_PORT']);
  return Number.isInteger(port) && port > 0 && port < 65536 ? port : 8082;
}

export const hasServer = (root: string): boolean => existsSync(join(root, 'tools', 'server.py'));

/** True only when the server on this port answers with the Orion page. */
export function isOrion(port: number, timeoutMs = 2000): Promise<boolean> {
  return new Promise(resolve => {
    let page = '';
    const finish = (): void => { clearTimeout(timer); resolve(page.includes(PAGE_MARK)); request.destroy(); };
    const timer = setTimeout(() => finish(), timeoutMs);
    const request = get({ host: '127.0.0.1', port, path: '/', agent: false }, response => {
      response.setEncoding('utf8');
      response.on('data', (chunk: string) => {
        page += chunk;
        if (page.length >= PAGE_LIMIT || page.includes(PAGE_MARK)) finish();
      });
      response.on('end', finish);
      response.on('error', finish);
    });
    request.on('error', finish);
  });
}

export function serverEnv(root: string, port: number, base: NodeJS.ProcessEnv = process.env): NodeJS.ProcessEnv {
  return {
    ...base,
    ORION_HOST: '127.0.0.1',
    ORION_PORT: String(port),
    ORION_WORKSPACE: root,
    PYTHONUTF8: '1',
    PYTHONIOENCODING: 'utf-8',
    ORION_ENGINE_PROXY: base['ORION_ENGINE_PROXY'] ?? 'http://127.0.0.1:8645',
  };
}

/** Starts the server detached, so it outlives this app, and resolves with its process id once the page answers.
    If another Orion window starts one at the same moment, ours exits (the port is exclusive) and we use theirs. */
export async function startServer(root: string, port: number, tries = START_TRIES): Promise<number | undefined> {
  const child = spawn(process.platform === 'win32' ? 'pythonw' : 'python3', [join(root, 'tools', 'server.py')], {
    cwd: root, env: serverEnv(root, port), windowsHide: true, stdio: 'ignore', detached: true,
  });
  child.unref();
  let failure: string | undefined;
  let exited = false;
  child.on('error', error => { failure = error.message; });
  child.on('exit', () => { exited = true; });
  for (let i = 0; i < tries; i++) {
    await new Promise(done => setTimeout(done, START_DELAY_MS));
    if (failure !== undefined) throw new Error(`Could not start Python: ${failure}`);
    if (await isOrion(port)) return child.pid;
  }
  throw new Error(exited
    ? `The Orion server stopped while starting on port ${port}. Run "python tools\\server.py" in ${root} to see why.`
    : `The server did not answer on port ${port}.`);
}
