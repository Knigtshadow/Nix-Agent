"""Execution engine: intake -> plan (DAG) -> policy gate -> parallel resilient execution -> reflect & learn."""
from __future__ import annotations
import json, os, queue, secrets, shutil, threading, time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path

from . import config as _config, intent as _intent
from .agents import REGISTRY, resolve_agent
from .agents.base import RunContext, Cancelled
from .dag import validate, layers
from .llm import LLMRouter, LLMError
from .memory import Store
from .skills import SkillsEngine
from .tools import ToolRuntime
from .policy import PolicyError, Policy

TRANSIENT = (LLMError, TimeoutError, ConnectionError)
FINAL = {"done", "failed", "cancelled"}


class Engine:
    def __init__(self, cfg: dict | None = None, router: LLMRouter | None = None):
        self.cfg = cfg or _config.load()
        self.data = Path(self.cfg["data_dir"]); (self.data / "runs").mkdir(parents=True, exist_ok=True)
        self.store = Store(self.data / "orion.db")
        self.router = router or LLMRouter(self.cfg)
        self.skills = SkillsEngine(self.cfg["skills_dir"])
        self.contexts: dict[str, RunContext] = {}
        self.subs: dict[str, list[queue.Queue]] = {}
        self.approvals: dict[tuple, dict] = {}
        self._lock = threading.Lock()

    # ---------- events ----------
    def emit(self, run_id, kind, **data):
        data = _scrub(data)                                  # keys/tokens never reach the event log or the UI
        seq = self.store.add_event(run_id, kind, data)
        with self._lock:
            subs = list(self.subs.get(run_id, []))
        for q in subs:
            q.put({"seq": seq, "ts": time.time(), "kind": kind, "data": data})

    def subscribe(self, run_id) -> queue.Queue:
        q: queue.Queue = queue.Queue()
        with self._lock:
            self.subs.setdefault(run_id, []).append(q)
        return q

    def unsubscribe(self, run_id, q):
        with self._lock:
            if q in self.subs.get(run_id, []):
                self.subs[run_id].remove(q)

    # ---------- durability ----------
    def recover(self) -> list[str]:
        """Call once at startup: runs that were mid-flight when the process died become 'interrupted' (resumable)."""
        ids = []
        for r in self.store.list_runs(500):
            if r["status"] in ("running", "queued") and r["id"] not in self.contexts:
                self.store.update_run(r["id"], status="interrupted", summary="Interrupted by a restart; resume to continue.")
                self.emit(r["id"], "interrupted", message="process restarted")
                ids.append(r["id"])
        return ids

    def resume(self, run_id) -> bool:
        r = self.store.get_run(run_id)
        if not r or r["status"] not in ("interrupted", "failed", "cancelled") or r["agent"] != "atelier":
            return False                                     # only SDK runs have a resumable session
        opts = {**r["options"], "resumed": True}
        self.store.update_run(run_id, status="queued")
        threading.Thread(target=self._run, args=(run_id, r["goal"], r["agent"], opts), daemon=True, name=run_id).start()
        return True

    def record_outcome(self, run_id, score: float, metrics: dict | None = None) -> dict:
        """Real-world feedback (e.g. retention/views normalised to -1..1) reinforces the memories this run relied on."""
        r = self.store.get_run(run_id)
        if not r:
            raise ValueError("unknown run")
        used = (r["result"].get("results") or {}).get("used_memory") or []
        score = max(-1.0, min(1.0, float(score)))
        for mid in used:
            self.store.feedback(mid, 3 * score)
        self.store.remember("outcome", r["goal"][:150], f"score={score} metrics={json.dumps(metrics or {})}", ["outcome", r["agent"]], {"run": run_id, "score": score, "metrics": metrics or {}})
        return {"reinforced": len(used), "score": score}

    # ---------- public API ----------
    def start(self, goal: str, agent: str = "auto", options: dict | None = None) -> str:
        goal = (goal or "").strip()
        if not goal:
            raise ValueError("goal is required")
        if len(goal) > 20000:
            raise ValueError("goal too long")
        options = dict(options or {})
        run_id = f"r_{int(time.time()):x}{secrets.token_hex(3)}"
        self.store.create_run(run_id, agent, goal, options)
        threading.Thread(target=self._run, args=(run_id, goal, agent, options), daemon=True, name=run_id).start()
        return run_id

    def cancel(self, run_id) -> bool:
        ctx = self.contexts.get(run_id)
        if ctx:
            ctx.cancel.set()
            for k, v in list(self.approvals.items()):
                if k[0] == run_id:
                    v["decision"] = "reject"; v["event"].set()
            return True
        return False

    def approve(self, run_id, step_id, decision: bool) -> bool:
        a = self.approvals.get((run_id, step_id))
        if not a:
            return False
        a["decision"] = "approve" if decision else "reject"; a["event"].set()
        return True

    def run_workspace(self, run_id) -> Path:
        if not run_id.replace("_", "").isalnum():
            raise ValueError("bad run id")
        return self.data / "runs" / run_id

    def wait(self, run_id, timeout=300):
        end = time.time() + timeout
        while time.time() < end:
            r = self.store.get_run(run_id)
            if r and r["status"] in FINAL:
                return r
            time.sleep(0.05)
        raise TimeoutError(run_id)

    # ---------- run lifecycle ----------
    def _run(self, run_id, goal, agent_name, options):
        ws = self.run_workspace(run_id)
        tools = ToolRuntime(ws, self.cfg)
        status, summary = "failed", ""
        ctx = None
        try:
            self.store.update_run(run_id, status="running")
            self.emit(run_id, "run_start", goal=goal, agent=agent_name)
            # --- Phase 1: intake, intent, memory & skill routing ---
            intent = _intent.analyze(goal, self.router, options)
            agent = resolve_agent(agent_name, intent)
            ctx = RunContext(self, run_id, agent, goal, options, intent, ws, tools)
            self.contexts[run_id] = ctx
            matches = self.skills.match(goal + " " + " ".join(str(intent.get(k) or "") for k in ("format", "style", "stack", "domain")),
                                        top_k=3, stats=self.store.skill_stats())
            ctx.skills = [s for _, s in matches]
            ctx.skill_scores = {s.name: sc for sc, s in matches}
            ctx.lessons = self.store.search(goal, kinds=("failure", "episode", "lesson"), limit=4)
            self.emit(run_id, "intent", **intent, agent=agent.name, skills=[s.name for s in ctx.skills],
                      lessons=[{"title": l["title"], "kind": l["kind"]} for l in ctx.lessons],
                      llm_mode="online" if self.router.available() else "offline")
            # --- Phase 2: DAG plan ---
            steps = agent.build_steps(ctx)
            validate(steps)
            self.emit(run_id, "plan", steps=[{"id": s.id, "title": s.title, "deps": list(s.deps),
                                              "approval": s.needs_approval} for s in steps])
            # --- Phase 3: resilient execution ---
            failed = self._execute(ctx, steps)
            status = "failed" if failed else "done"
            summary = agent.summarize(ctx)
        except Cancelled:
            status, summary = "cancelled", "Cancelled by user."
        except Exception as e:                         # engine-level failure
            status, summary = "failed", f"{type(e).__name__}: {e}"
            self.emit(run_id, "error", message=summary)
        finally:
            try:
                if ctx:
                    self._reflect(ctx, status, summary)
                files = tools.list_files()
                self.store.update_run(run_id, status=status, summary=summary[:2000],
                                      result={"artifacts": ctx.artifacts if ctx else [], "files": files,
                                              "results": _jsonable(ctx.results) if ctx else {},
                                              "intent": ctx.intent if ctx else {}})
            finally:
                self.emit(run_id, "run_done", status=status, summary=summary[:500])
                self.contexts.pop(run_id, None)

    def _execute(self, ctx: RunContext, steps) -> list[str]:
        done, failed, skipped = set(), [], set()
        by_id = {s.id: s for s in steps}
        with ThreadPoolExecutor(max_workers=self.cfg["max_parallel_steps"]) as pool:
            for layer in layers(steps):
                ctx.check_cancel()
                futs = {}
                for s in layer:
                    if any(d in failed or d in skipped for d in s.deps):
                        skipped.add(s.id); self.emit(ctx.run_id, "step_skipped", id=s.id, reason="dependency failed")
                        continue
                    futs[pool.submit(self._run_step, ctx, s)] = s
                while futs:
                    fin, _ = wait(list(futs), return_when=FIRST_COMPLETED)
                    for f in fin:
                        s = futs.pop(f)
                        try:
                            f.result(); done.add(s.id)
                        except Cancelled:
                            raise
                        except Exception:
                            (skipped if s.optional else failed).append(s.id) if not s.optional else skipped.add(s.id)
        return failed

    def _run_step(self, ctx: RunContext, step):
        rid = ctx.run_id
        if step.needs_approval and self.cfg["require_approval"]:
            ev = {"event": threading.Event(), "decision": None}
            self.approvals[(rid, step.id)] = ev
            self.emit(rid, "approval_required", id=step.id, title=step.title)
            if not ev["event"].wait(self.cfg["approval_timeout_sec"]) or ev["decision"] != "approve":
                self.emit(rid, "step_failed", id=step.id, error="not approved")
                raise PermissionError("step not approved")
        attempts = self.cfg["max_step_retries"] + 1
        for n in range(attempts):
            ctx.check_cancel()
            t0 = time.time()
            self.emit(rid, "step_start", id=step.id, title=step.title, attempt=n + 1)
            try:
                out = step.fn(ctx)
                ctx.outputs[step.id] = out
                self.emit(rid, "step_done", id=step.id, seconds=round(time.time() - t0, 2),
                          preview=_preview(out))
                return
            except Cancelled:
                raise
            except (PolicyError, ValueError, KeyError, TypeError) as e:       # deterministic: don't retry
                self.emit(rid, "step_failed", id=step.id, error=f"{type(e).__name__}: {e}"[:400], retry=False)
                raise
            except Exception as e:
                transient = isinstance(e, TRANSIENT) or isinstance(e, OSError)
                self.emit(rid, "step_failed", id=step.id, error=f"{type(e).__name__}: {e}"[:400], retry=transient and n + 1 < attempts)
                if not transient or n + 1 >= attempts:
                    raise
                time.sleep(min(0.5 * 2 ** n, 8))

    # ---------- Phase 6: reflect & learn ----------
    def _reflect(self, ctx: RunContext, status: str, summary: str):
        if ctx.options.get("learn", True) is False:
            return
        ok = status == "done"
        tags = [ctx.agent.name, ctx.intent.get("domain", ""), ctx.intent.get("format") or ctx.intent.get("stack") or ""]
        self.store.remember("episode", ctx.goal[:150], f"[{status}] {summary}", [t for t in tags if t],
                            {"run": ctx.run_id, "artifacts": len(ctx.artifacts)})
        for f in ctx.failures:
            self.store.record_failure(f["symptom"], f["cause"], f["fix"], [ctx.agent.name])
        for s in ctx.skills:
            self.store.bump_skill(s.name, ok)
        best = max(ctx.skill_scores.values(), default=0) if hasattr(ctx, "skill_scores") else 0
        if ok and best < 4 and ctx.options.get("learn_skills", True):
            self._draft_skill(ctx)

    def _draft_skill(self, ctx: RunContext):
        """Skill-seeking: no strong skill matched -> author a DRAFT skill for human promotion."""
        words = [w for w in ctx.goal.lower().split() if len(w) > 3][:3] or ["task"]
        name = f"{ctx.agent.name}-{'-'.join(w.strip('.,!?') for w in words)}"
        body = ctx.ask_text("Write a concise, reusable skill (checklist + rules + pitfalls, max 25 lines, Markdown) "
                            "distilled from this successful task so a future agent does it better.",
                            f"Task: {ctx.goal}\nOutcome: {ctx.results.get('summary', '')}", tier="fast")
        if not body:
            body = (f"# Draft skill (auto-generated, review before promoting)\nTask pattern: {ctx.goal}\n"
                    f"Agent: {ctx.agent.name}\nWhat worked: steps {', '.join(ctx.results.keys())}.\n")
        self.skills.draft(name, ctx.goal[:120], [t for t in (ctx.intent.get("format"), ctx.intent.get("stack"), ctx.agent.name) if t], body)
        ctx.emit("skill_drafted", name=name)


def _scrub(o, depth=0):
    if depth > 6:
        return o
    if isinstance(o, str):
        return Policy.scrub(o)
    if isinstance(o, dict):
        return {k: _scrub(v, depth + 1) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_scrub(v, depth + 1) for v in o]
    return o


def _preview(o):
    s = str(o)
    return s[:160] + ("..." if len(s) > 160 else "")


def _jsonable(d):
    import json
    try:
        json.dumps(d); return d
    except TypeError:
        return json.loads(json.dumps(d, default=str))
