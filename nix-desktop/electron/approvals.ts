import type { Decision } from './shared/ipc';

/** Pending permission prompts. Anything unanswered, unknown or abandoned is a deny. */
export class ApprovalBroker {
  private readonly pending = new Map<string, { timer: NodeJS.Timeout; settle: (d: Decision) => void }>();
  private readonly timeoutMs: number;

  constructor(timeoutMs = 5 * 60_000) {
    this.timeoutMs = timeoutMs;
  }

  open(id: string, settle: (decision: Decision) => void): void {
    this.resolve(id, 'deny');
    const timer = setTimeout(() => this.resolve(id, 'deny'), this.timeoutMs);
    timer.unref?.();
    this.pending.set(id, { timer, settle });
  }

  /** Returns false for ids that were never issued or are already answered. */
  resolve(id: string, decision: Decision): boolean {
    const entry = this.pending.get(id);
    if (!entry) return false;
    this.pending.delete(id);
    clearTimeout(entry.timer);
    entry.settle(decision);
    return true;
  }

  denyAll(): void {
    for (const id of [...this.pending.keys()]) this.resolve(id, 'deny');
  }
}
