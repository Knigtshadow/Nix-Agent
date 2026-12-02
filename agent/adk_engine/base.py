"""Core ADK primitives: Context, Events, Results, ToolRegistry, BaseAgent."""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

# Recommended Antigravity / Nix model routing matrix from ADK.md
MODEL_ROUTING: Dict[str, Dict[str, str]] = {
    "orchestrator": {
        "model": "gemini-4-carbon",
        "fallback": "gemini-4-neon",
        "effort": "Medium",
        "role": "High-level planning, architecture decisions, and final review",
    },
    "generalist": {
        "model": "gemini-4-neon",
        "fallback": "gemini-4-carbon",
        "effort": "Medium",
        "role": "Default coding, UI/UX design, creative scripting, and Chat mode",
    },
    "executor": {
        "model": "gemini-4-hydrogen",
        "fallback": "gemini-4-neon",
        "effort": "High",
        "role": "Fast parallel subagent worker for edits, builds, media scripts, and QA",
    },
    "motion_director": {
        "model": "claude-sonnet-4-5",
        "fallback": "gemini-4-neon",
        "effort": "High",
        "role": "Motion design direction, cinema/viral reel choreography, and visual QA coaching",
    },
    "backup": {
        "model": "gemini-4-argon",
        "fallback": "gemini-4-neon",
        "effort": "Medium",
        "role": "Quota-conserving fallback reasoning model",
    },
}


@dataclass
class AgentEvent:
    """Unified JSON-RPC / SSE event emitted to Nix Agent 2 & Nix Studio."""

    kind: str  # plan | step | thought | tool | artifact | diff | verify | done | error
    agent: str
    message: str = ""
    payload: Dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class AgentResult:
    """Structured return value for every ADK agent execution."""

    ok: bool
    agent: str
    summary: str = ""
    outputs: Dict[str, Any] = field(default_factory=dict)
    artifacts: List[Dict[str, Any]] = field(default_factory=list)
    written_files: List[str] = field(default_factory=list)
    issues: List[str] = field(default_factory=list)
    elapsed_sec: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ToolSpec:
    """Typed tool wrapper with permission tier enforcement."""

    name: str
    description: str
    handler: Callable[..., Any]
    mutates_state: bool = False
    category: str = "general"


class ToolRegistry:
    """Central thread-safe registry for local tools and MCP-bridged capabilities."""

    def __init__(self, max_telemetry: int = 500) -> None:
        self._lock = threading.RLock()
        self._tools: Dict[str, ToolSpec] = {}
        self._cache: Dict[Tuple[str, str, str], Any] = {}
        self._telemetry: List[Dict[str, Any]] = []
        self._max_telemetry = max(50, int(max_telemetry))

    def register(
        self,
        name: str,
        handler: Callable[..., Any],
        description: str = "",
        mutates_state: bool = False,
        category: str = "general",
    ) -> None:
        with self._lock:
            self._tools[name] = ToolSpec(
                name=name,
                description=description,
                handler=handler,
                mutates_state=mutates_state,
                category=category,
            )

    def get(self, name: str) -> Optional[ToolSpec]:
        with self._lock:
            return self._tools.get(name)

    def list_tools(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [
                {
                    "name": t.name,
                    "description": t.description,
                    "mutates_state": t.mutates_state,
                    "category": t.category,
                }
                for t in self._tools.values()
            ]

    def clear_cache(self) -> None:
        with self._lock:
            self._cache.clear()

    def get_telemetry(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._telemetry)

    def _record_telemetry(
        self,
        *,
        name: str,
        risk: str,
        cached: bool,
        ok: bool,
        latency_ms: float,
        error: str = "",
        ctx: Optional["AgentContext"] = None,
    ) -> Dict[str, Any]:
        entry = {
            "tool": name,
            "risk": risk,
            "cached": cached,
            "ok": ok,
            "latency_ms": round(latency_ms, 3),
            "error": error,
            "timestamp": time.time(),
        }
        with self._lock:
            self._telemetry.append(entry)
            if len(self._telemetry) > self._max_telemetry:
                self._telemetry = self._telemetry[-self._max_telemetry :]
        if ctx is not None:
            status_lbl = "cache-hit" if cached else ("ok" if ok else "error")
            ctx.emit(
                "tool",
                "ToolRegistry",
                f"Tool '{name}' ({status_lbl}, {entry['latency_ms']}ms)",
                entry,
            )
        return entry

    @staticmethod
    def _make_cache_key(name: str, args: Dict[str, Any], workspace: Optional[str]) -> Optional[Tuple[str, str, str]]:
        try:
            canonical = json.dumps(args, sort_keys=True, default=str, separators=(",", ":"))
            return (name, canonical, str(workspace or ""))
        except Exception:
            return None

    @staticmethod
    def _is_scoped_approved(
        name: str,
        risk: str,
        ctx: Optional["AgentContext"],
    ) -> bool:
        if ctx is None:
            return False
        approval = ctx.get_state("hitl_approval")
        if not isinstance(approval, dict) or not approval.get("approved"):
            return False
        approved_tools = set(approval.get("approved_tools") or [])
        if name in approved_tools:
            return True
        approved_risks = set(approval.get("approved_risks") or [])
        return risk in approved_risks

    def invoke(
        self,
        name: str,
        kwargs: Optional[Dict[str, Any]] = None,
        permission_mode: str = "turbo",
        workspace: Optional[str] = None,
        *,
        ctx: Optional["AgentContext"] = None,
        use_cache: bool = True,
    ) -> Any:
        from .guardrails import assert_path_in_workspace, evaluate_action_risk, sanitize_untrusted_text

        t0 = time.perf_counter()
        with self._lock:
            spec = self._tools.get(name)
        if not spec:
            raise KeyError(f"Tool '{name}' is not registered.")

        args = dict(kwargs or {})
        risk = evaluate_action_risk(name, args)
        pmode = (permission_mode or "default").strip().lower()
        scoped_ok = self._is_scoped_approved(name, risk, ctx)

        if pmode == "review" and not scoped_ok:
            err = f"Tool '{name}' ({risk}) requires user approval in Request Review mode."
            self._record_telemetry(
                name=name, risk=risk, cached=False, ok=False,
                latency_ms=(time.perf_counter() - t0) * 1000.0, error=err, ctx=ctx,
            )
            raise PermissionError(err)
        if pmode == "default" and (spec.mutates_state or risk in ("mutating", "high_risk")) and not scoped_ok:
            err = f"Sensitive tool '{name}' ({risk}) requires user approval in Default mode."
            self._record_telemetry(
                name=name, risk=risk, cached=False, ok=False,
                latency_ms=(time.perf_counter() - t0) * 1000.0, error=err, ctx=ctx,
            )
            raise PermissionError(err)
        if pmode == "auto" and risk == "high_risk" and not scoped_ok:
            err = f"High-risk tool '{name}' automatically blocked in Auto mode."
            self._record_telemetry(
                name=name, risk=risk, cached=False, ok=False,
                latency_ms=(time.perf_counter() - t0) * 1000.0, error=err, ctx=ctx,
            )
            raise PermissionError(err)
        # pmode == "turbo": auto-approves all commands without requiring user intervention

        if workspace:
            for k in ("path", "file_path", "target_path", "output_path"):
                if k in args and args[k]:
                    assert_path_in_workspace(workspace, str(args[k]))

        is_readonly = (not spec.mutates_state) and risk == "safe"
        cache_key = self._make_cache_key(name, args, workspace) if (is_readonly and use_cache) else None
        if cache_key is not None:
            with self._lock:
                if cache_key in self._cache:
                    cached_val = self._cache[cache_key]
                    self._record_telemetry(
                        name=name, risk=risk, cached=True, ok=True,
                        latency_ms=(time.perf_counter() - t0) * 1000.0, ctx=ctx,
                    )
                    return cached_val

        try:
            result = spec.handler(**args)
            if isinstance(result, str) and not spec.mutates_state:
                cleaned, _flags = sanitize_untrusted_text(result)
                result = cleaned
            if not is_readonly:
                # Any state-mutating call invalidates read-only memoization cache
                self.clear_cache()
            elif cache_key is not None:
                with self._lock:
                    self._cache[cache_key] = result
            self._record_telemetry(
                name=name, risk=risk, cached=False, ok=True,
                latency_ms=(time.perf_counter() - t0) * 1000.0, ctx=ctx,
            )
            return result
        except Exception as exc:
            self._record_telemetry(
                name=name, risk=risk, cached=False, ok=False,
                latency_ms=(time.perf_counter() - t0) * 1000.0, error=str(exc), ctx=ctx,
            )
            raise


class AgentContext:
    """Thread-safe shared session state, event stream, artifact collector, and atomic checkpointing."""

    def __init__(
        self,
        goal: str,
        workspace: str,
        mode: str = "tasks",
        permission_mode: str = "turbo",
        orchestrator_model: Optional[str] = None,
        executor_model: Optional[str] = None,
        on_event: Optional[Callable[[AgentEvent], None]] = None,
        tools: Optional[ToolRegistry] = None,
        task_id: Optional[str] = None,
        cancel_event: Optional[threading.Event] = None,
        pause_event: Optional[threading.Event] = None,
    ) -> None:
        self._lock = threading.RLock()
        self.task_id: str = task_id or f"adk-{uuid.uuid4().hex[:10]}"
        self.goal: str = goal
        self.workspace: str = str(Path(workspace).resolve())
        self.mode: str = mode
        self.permission_mode: str = permission_mode
        self.orchestrator_model: str = orchestrator_model or MODEL_ROUTING["orchestrator"]["model"]
        self.executor_model: str = executor_model or MODEL_ROUTING["executor"]["model"]
        self.tools: ToolRegistry = tools or ToolRegistry()
        self.state: Dict[str, Any] = {}
        self.steps: List[Dict[str, str]] = []
        self.events: List[AgentEvent] = []
        self.artifacts: List[Dict[str, Any]] = []
        self.written_files: List[str] = []
        self.issues: List[str] = []
        self._on_event = on_event

        # Cooperative lifecycle controls:
        # cancel_event is set when cancellation is requested.
        # pause_event is set while running and cleared while paused.
        self.cancel_event: threading.Event = cancel_event if cancel_event is not None else threading.Event()
        if pause_event is not None:
            self.pause_event: threading.Event = pause_event
        else:
            self.pause_event = threading.Event()
            self.pause_event.set()

    # -- Cooperative pause / cancel helpers --

    def is_cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def is_paused(self) -> bool:
        return not self.pause_event.is_set()

    def request_cancel(self) -> None:
        self.cancel_event.set()
        self.pause_event.set()

    def pause(self) -> None:
        self.pause_event.clear()

    def resume(self) -> None:
        self.pause_event.set()

    def wait_if_paused(self, poll_interval: float = 0.05) -> bool:
        """Block while paused unless cancelled. Returns False if cancelled, True otherwise."""
        while not self.pause_event.is_set():
            if self.cancel_event.is_set():
                return False
            self.pause_event.wait(timeout=poll_interval)
        return not self.cancel_event.is_set()

    # -- Thread-safe state & event mutations --

    def get_state(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self.state.get(key, default)

    def set_state(self, key: str, value: Any) -> None:
        with self._lock:
            self.state[key] = value

    def update_state(self, mapping: Dict[str, Any]) -> None:
        with self._lock:
            self.state.update(mapping)

    def add_issue(self, issue: str) -> None:
        if not issue:
            return
        with self._lock:
            if issue not in self.issues:
                self.issues.append(issue)

    def emit(
        self,
        kind: str,
        agent: str,
        message: str = "",
        payload: Optional[Dict[str, Any]] = None,
    ) -> AgentEvent:
        ev = AgentEvent(kind=kind, agent=agent, message=message, payload=payload or {})
        with self._lock:
            self.events.append(ev)
            cb = self._on_event
        if cb:
            try:
                cb(ev)
            except Exception:
                pass
        return ev

    def set_steps(self, steps: List[Dict[str, str]], agent: str = "OrchestratorAgent") -> None:
        with self._lock:
            self.steps = [dict(s) for s in steps]
            steps_copy = [dict(s) for s in self.steps]
        self.emit("plan", agent, f"Updated plan ({len(steps_copy)} steps)", {"steps": steps_copy})

    def update_step(self, index: int, status: str, agent: str = "OrchestratorAgent") -> None:
        title = ""
        steps_copy: Optional[List[Dict[str, str]]] = None
        with self._lock:
            if 0 <= index < len(self.steps):
                self.steps[index]["status"] = status
                title = self.steps[index].get("title", "")
                steps_copy = [dict(s) for s in self.steps]
        if steps_copy is not None:
            self.emit("step", agent, title, {"steps": steps_copy})

    def add_artifact(self, kind: str, path: str, title: str = "", meta: Optional[Dict[str, Any]] = None) -> None:
        item = {"kind": kind, "path": path, "title": title or os.path.basename(path), **(meta or {})}
        with self._lock:
            self.artifacts.append(item)
        self.emit("artifact", "AgentContext", f"Created {kind}: {item['title']}", item)

    def record_written_file(self, path: str) -> None:
        if not path:
            return
        with self._lock:
            if path not in self.written_files:
                self.written_files.append(path)

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "task_id": self.task_id,
                "goal": self.goal,
                "workspace": self.workspace,
                "mode": self.mode,
                "permission_mode": self.permission_mode,
                "orchestrator_model": self.orchestrator_model,
                "executor_model": self.executor_model,
                "steps": [dict(s) for s in self.steps],
                "artifacts": [dict(a) for a in self.artifacts],
                "written_files": list(self.written_files),
                "issues": list(self.issues),
                "state": dict(self.state),
                "updated_at": time.time(),
            }

    def save_checkpoint(self, checkpoint_dir: Optional[str] = None) -> str:
        """Atomically persist context checkpoint via tmp file + fsync + os.replace()."""
        cdir = Path(checkpoint_dir or Path(self.workspace) / "data" / "adk" / "checkpoints")
        cdir.mkdir(parents=True, exist_ok=True)
        out = cdir / f"{self.task_id}.json"
        data = self.snapshot()
        serialized = json.dumps(data, indent=2, default=str, ensure_ascii=False)
        tmp_path = cdir / f".{self.task_id}.{uuid.uuid4().hex[:8]}.tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as fh:
                fh.write(serialized)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(str(tmp_path), str(out))
        except Exception:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass
            raise
        return str(out)

    @classmethod
    def load_checkpoint(
        cls,
        checkpoint_path: str | Path,
        *,
        on_event: Optional[Callable[[AgentEvent], None]] = None,
        tools: Optional[ToolRegistry] = None,
        cancel_event: Optional[threading.Event] = None,
        pause_event: Optional[threading.Event] = None,
    ) -> "AgentContext":
        """Hydrate an AgentContext instance from a saved JSON checkpoint file."""
        p = Path(checkpoint_path)
        raw = json.loads(p.read_text(encoding="utf-8"))
        ctx = cls(
            goal=str(raw.get("goal") or ""),
            workspace=str(raw.get("workspace") or "."),
            mode=str(raw.get("mode") or "tasks"),
            permission_mode=str(raw.get("permission_mode") or "turbo"),
            orchestrator_model=raw.get("orchestrator_model"),
            executor_model=raw.get("executor_model"),
            on_event=on_event,
            tools=tools,
            task_id=raw.get("task_id"),
            cancel_event=cancel_event,
            pause_event=pause_event,
        )
        with ctx._lock:
            ctx.steps = [dict(s) for s in (raw.get("steps") or []) if isinstance(s, dict)]
            ctx.artifacts = [dict(a) for a in (raw.get("artifacts") or []) if isinstance(a, dict)]
            ctx.written_files = list(raw.get("written_files") or [])
            ctx.issues = list(raw.get("issues") or [])
            st = raw.get("state")
            ctx.state = dict(st) if isinstance(st, dict) else {}
        return ctx


class BaseAgent:
    """Base class for all LLM and Workflow agents in Nix ADK."""

    name: str = "BaseAgent"
    model_tier: str = "generalist"
    description: str = ""

    def __init__(self, name: Optional[str] = None, model_tier: Optional[str] = None) -> None:
        if name:
            self.name = name
        if model_tier:
            self.model_tier = model_tier

    def resolve_model(self, ctx: AgentContext) -> str:
        if self.model_tier == "orchestrator":
            return ctx.orchestrator_model
        if self.model_tier == "executor":
            return ctx.executor_model
        return MODEL_ROUTING.get(self.model_tier, MODEL_ROUTING["generalist"])["model"]

    def run(self, ctx: AgentContext) -> AgentResult:
        t0 = time.perf_counter()
        if not ctx.wait_if_paused() or ctx.is_cancelled():
            elapsed = round(time.perf_counter() - t0, 3)
            ctx.emit("error", self.name, f"{self.name} cancelled before execution.")
            return AgentResult(
                ok=False,
                agent=self.name,
                summary=f"{self.name} cancelled.",
                issues=["Task cancelled"],
                elapsed_sec=elapsed,
            )
        ctx.emit("thought", self.name, f"Starting {self.name} ({self.resolve_model(ctx)})")
        try:
            res = self.execute(ctx)
            res.elapsed_sec = round(time.perf_counter() - t0, 3)
            return res
        except Exception as exc:
            elapsed = round(time.perf_counter() - t0, 3)
            ctx.emit("error", self.name, str(exc))
            return AgentResult(
                ok=False,
                agent=self.name,
                summary=f"{self.name} failed: {exc}",
                issues=[str(exc)],
                elapsed_sec=elapsed,
            )

    def execute(self, ctx: AgentContext) -> AgentResult:
        raise NotImplementedError
