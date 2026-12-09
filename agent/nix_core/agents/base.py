"""Agent contract + the RunContext every step receives."""
from __future__ import annotations
import threading
from pathlib import Path
from ..llm import LLMUnavailable, LLMError
from ..dag import Step


class Cancelled(Exception):
    pass


class RunContext:
    def __init__(self, engine, run_id, agent, goal, options, intent, workspace: Path, tools):
        self.engine, self.run_id, self.agent, self.goal = engine, run_id, agent, goal
        self.options, self.intent, self.workspace, self.tools = options, intent, workspace, tools
        self.cfg, self.router, self.store = engine.cfg, engine.router, engine.store
        self.results: dict = {}
        self.outputs: dict = {}         # raw step return values (engine-owned; results is agent-owned)
        self.artifacts: list[dict] = []
        self.skills: list = []          # matched Skill objects
        self.lessons: list[dict] = []   # retrieved memory rows
        self.failures: list[dict] = []  # distilled Symptom->Cause->Fix records to persist
        self.llm_calls = 0
        self.cancel = threading.Event()
        self._lock = threading.Lock()

    # ---- events / artifacts ----
    def emit(self, kind, **data):
        self.engine.emit(self.run_id, kind, **data)

    def log(self, msg, level="info"):
        self.emit("log", level=level, message=msg)

    def check_cancel(self):
        if self.cancel.is_set():
            raise Cancelled()

    def artifact(self, rel: str, kind: str, title: str):
        with self._lock:
            self.artifacts.append({"path": rel, "kind": kind, "title": title})
        self.emit("artifact", path=rel, type=kind, title=title)

    def save(self, rel: str, content: str, kind: str, title: str):
        self.tools.write_file(rel, content)
        self.artifact(rel, kind, title)

    # ---- model helpers (never raise on missing model; return None => use offline path) ----
    def _system(self, role: str) -> str:
        parts = [role]
        if self.skills:
            parts.append("\n## Relevant skills (follow them)\n" + "\n\n".join(f"### {s.name}\n{s.body[:1800]}" for s in self.skills))
        if self.lessons:
            parts.append("\n## Lessons from past runs (avoid repeating mistakes)\n" +
                         "\n".join(f"- {l['title']}: {l['body'][:300]}" for l in self.lessons[:4]))
        return "\n".join(parts)

    def ask_json(self, role: str, prompt: str, tier="fast", temperature=0.7):
        self.check_cancel()
        try:
            out = self.router.json(self._system(role), prompt, tier=tier, temperature=temperature)
            self.llm_calls += 1
            return out
        except (LLMUnavailable, LLMError, ValueError) as e:
            self.emit("llm_fallback", reason=str(e)[:200])
            return None

    def ask_text(self, role: str, prompt: str, tier="smart", temperature=0.4):
        self.check_cancel()
        try:
            out = self.router.generate(self._system(role), prompt, tier=tier, temperature=temperature)
            self.llm_calls += 1
            return out
        except (LLMUnavailable, LLMError) as e:
            self.emit("llm_fallback", reason=str(e)[:200])
            return None


class BaseAgent:
    name = "base"
    title = "Base agent"
    domain = "general"
    description = ""
    status = "ready"
    capabilities: list[str] = []

    def build_steps(self, ctx: RunContext) -> list[Step]:
        raise NotImplementedError

    def summarize(self, ctx: RunContext) -> str:
        return ctx.results.get("summary") or f"{self.title} finished."

    def info(self) -> dict:
        return {"name": self.name, "title": self.title, "domain": self.domain, "status": self.status,
                "description": self.description, "capabilities": self.capabilities}
