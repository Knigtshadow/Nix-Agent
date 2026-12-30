import { randomUUID } from 'node:crypto';
import { existsSync } from 'node:fs';
import { join } from 'node:path';
import type { ShellKind } from './shared/ipc';

interface Pty {
  onData(cb: (data: string) => void): void;
  onExit(cb: (e: { exitCode: number }) => void): void;
  write(data: string): void;
  resize(cols: number, rows: number): void;
  kill(): void;
}

interface PtyModule {
  spawn(file: string, args: string[], options: { cwd: string; cols: number; rows: number; env: NodeJS.ProcessEnv }): Pty;
}

export function shellCommand(kind: ShellKind): { file: string; args: string[] } {
  if (kind === 'powershell') return { file: 'powershell.exe', args: ['-NoLogo'] };
  const roots = [process.env['ProgramFiles'], process.env['ProgramFiles(x86)'], process.env['LOCALAPPDATA'] && join(process.env['LOCALAPPDATA'], 'Programs')];
  const found = roots.filter((r): r is string => !!r).map(r => join(r, 'Git', 'bin', 'bash.exe')).find(existsSync);
  if (!found) throw new Error('Git Bash is not installed.');
  return { file: found, args: ['--login', '-i'] };
}

export const clampSize = (n: unknown, fallback: number): number =>
  typeof n === 'number' && Number.isInteger(n) && n > 0 && n <= 1000 ? n : fallback;

export class TerminalManager {
  private readonly live = new Map<string, Pty>();
  private readonly emitData: (id: string, data: string) => void;
  private readonly emitExit: (id: string, code: number) => void;

  constructor(emitData: (id: string, data: string) => void, emitExit: (id: string, code: number) => void) {
    this.emitData = emitData;
    this.emitExit = emitExit;
  }

  create(kind: ShellKind, cwd: string, cols: number, rows: number): string {
    let pty: PtyModule;
    try {
      pty = require('node-pty') as PtyModule;
    } catch {
      throw new Error('The terminal needs node-pty. Run "npm install" then "npm run rebuild".');
    }
    const { file, args } = shellCommand(kind);
    const proc = pty.spawn(file, args, { cwd, cols, rows, env: process.env });
    const id = randomUUID();
    this.live.set(id, proc);
    proc.onData(data => this.emitData(id, data));
    proc.onExit(({ exitCode }) => { this.live.delete(id); this.emitExit(id, exitCode); });
    return id;
  }

  write(id: string, data: string): void { this.live.get(id)?.write(data); }
  resize(id: string, cols: number, rows: number): void { this.live.get(id)?.resize(cols, rows); }
  kill(id: string): void { this.live.get(id)?.kill(); this.live.delete(id); }
  killAll(): void { for (const id of [...this.live.keys()]) this.kill(id); }
}
