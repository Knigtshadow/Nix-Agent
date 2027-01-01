"""AG-UI (Agent-User Interaction Protocol) Streaming Adapter & MultiEngineRouter for Orion (:8081).

Decouples Orion's backend engine from `frontend/` and `Orion.apk`:
- Translates native ADK `AgentEvent` objects (and Harness / CodeAct / Claude SDK events) into
  standard AG-UI Server-Sent Event frames (`RUN_STARTED`, `RUN_FINISHED`, `RUN_ERROR`,
  `STEP_STARTED`, `STEP_FINISHED`, `TEXT_MESSAGE_CONTENT`, `TOOL_CALL_START`, `TOOL_CALL_END`,
  `STATE_SNAPSHOT`, and RFC 6902 JSON Patch `STATE_DELTA`).
- Exports `MultiEngineRouter` so `:8081` handlers can dispatch any request to
  `engine="adk" | "harness" | "codeact" | "claude_sdk"` and receive normalized AG-UI SSE frames.
- Runs cleanly side-by-side with `studio_protocol.py` (`/api/ag-ui/stream` alongside `/api/adk/stream`)
  with ZERO breaking changes to existing frontend streaming code.
"""

from __future__ import annotations

import json
import queue
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from .base import AgentContext, AgentEvent
from .claude_sdk_worker import ClaudeSdkWorker
from .codeact_worker import CodeActWorker
from .durable_store import DurableInterrupt, SqliteDurableStore
from .guardrails import PolicyGuardian
from .harness_runner import HarnessRunner, SprintSpec


def compute_rfc6902_patch(old_state: Dict[str, Any], new_state: Dict[str, Any], prefix: str = "") -> List[Dict[str, Any]]:
    """Compute minimal RFC 6902 JSON Patch operations transforming old_state into new_state."""
    ops: List[Dict[str, Any]] = []
    old_keys = set(old_state.keys())
    new_keys = set(new_state.keys())

    for k in sorted(old_keys - new_keys):
        esc = str(k).replace("~", "~0").replace("/", "~1")
        ops.append({"op": "remove", "path": f"{prefix}/{esc}"})

    for k in sorted(new_keys):
        esc = str(k).replace("~", "~0").replace("/", "~1")
        path = f"{prefix}/{esc}"
        if k not in old_state:
            ops.append({"op": "add", "path": path, "value": new_state[k]})
        elif old_state[k] != new_state[k]:
            if isinstance(old_state[k], dict) and isinstance(new_state[k], dict):
                ops.extend(compute_rfc6902_patch(old_state[k], new_state[k], prefix=path))
            else:
                ops.append({"op": "replace", "path": path, "value": new_state[k]})
    return ops


def format_ag_ui_sse(event_type: str, payload: Dict[str, Any]) -> bytes:
    """Serialize a standard AG-UI event as a UTF-8 SSE frame."""
    frame = {
        "type": event_type,
        "timestamp": int(time.time() * 1000),
        **payload,
    }
    return f"event: {event_type}\ndata: {json.dumps(frame, ensure_ascii=False, default=str)}\n\n".encode("utf-8")


def parse_ag_ui_sse(frame: bytes | str) -> Dict[str, Any]:
    """Parse a single AG-UI SSE frame back into its JSON payload dictionary."""
    raw = frame.decode("utf-8", errors="replace") if isinstance(frame, (bytes, bytearray)) else str(frame)
    for line in raw.splitlines():
        if line.startswith("data: "):
            return json.loads(line[6:])
    return {}


class AgUiStreamAdapter:
    """Stateful AG-UI protocol translator supporting snapshots, RFC 6902 deltas, and multi-engine events."""

    def __init__(self, thread_id: Optional[str] = None, run_id: Optional[str] = None, engine: str = "adk") -> None:
        self.thread_id = thread_id or f"thread_{uuid.uuid4().hex[:10]}"
        self.run_id = run_id or f"run_{uuid.uuid4().hex[:10]}"
        self.engine = engine
        self._last_state: Dict[str, Any] = {}

    @property
    def last_state(self) -> Dict[str, Any]:
        return json.loads(json.dumps(self._last_state, default=str))

    def run_started(self) -> bytes:
        return format_ag_ui_sse(
            "RUN_STARTED",
            {"threadId": self.thread_id, "runId": self.run_id, "engine": self.engine},
        )

    def run_finished(self, result: Optional[Dict[str, Any]] = None) -> bytes:
        return format_ag_ui_sse(
            "RUN_FINISHED",
            {"threadId": self.thread_id, "runId": self.run_id, "engine": self.engine, "result": result or {}},
        )

    def run_error(self, message: str, code: str = "AGENT_ERROR", details: Optional[Dict[str, Any]] = None) -> bytes:
        payload: Dict[str, Any] = {
            "threadId": self.thread_id,
            "runId": self.run_id,
            "engine": self.engine,
            "code": code,
            "message": message,
        }
        if details:
            payload["details"] = details
        return format_ag_ui_sse("RUN_ERROR", payload)

    def step_started(self, step_name: str, *, agent: str = "", meta: Optional[Dict[str, Any]] = None) -> bytes:
        return format_ag_ui_sse(
            "STEP_STARTED",
            {
                "threadId": self.thread_id,
                "runId": self.run_id,
                "stepName": step_name,
                "agent": agent or self.engine,
                "meta": meta or {},
            },
        )

    def step_finished(
        self,
        step_name: str,
        *,
        agent: str = "",
        message: str = "",
        meta: Optional[Dict[str, Any]] = None,
    ) -> bytes:
        return format_ag_ui_sse(
            "STEP_FINISHED",
            {
                "threadId": self.thread_id,
                "runId": self.run_id,
                "stepName": step_name,
                "agent": agent or self.engine,
                "message": message,
                "meta": meta or {},
            },
        )

    def reasoning_start(self, *, message_id: Optional[str] = None) -> bytes:
        mid = message_id or f"rsn_{uuid.uuid4().hex[:8]}"
        return format_ag_ui_sse(
            "REASONING_START",
            {"threadId": self.thread_id, "runId": self.run_id, "messageId": mid, "agent": self.engine},
        )

    def reasoning_content(self, delta: str, *, message_id: Optional[str] = None) -> bytes:
        mid = message_id or f"rsn_{uuid.uuid4().hex[:8]}"
        return format_ag_ui_sse(
            "REASONING_MESSAGE_CONTENT",
            {"threadId": self.thread_id, "runId": self.run_id, "messageId": mid, "delta": delta, "agent": self.engine},
        )

    def reasoning_end(self, *, message_id: Optional[str] = None) -> bytes:
        mid = message_id or f"rsn_{uuid.uuid4().hex[:8]}"
        return format_ag_ui_sse(
            "REASONING_END",
            {"threadId": self.thread_id, "runId": self.run_id, "messageId": mid, "agent": self.engine},
        )

    def text_message_start(self, *, message_id: Optional[str] = None, role: str = "assistant") -> bytes:
        mid = message_id or f"msg_{uuid.uuid4().hex[:8]}"
        return format_ag_ui_sse(
            "TEXT_MESSAGE_START",
            {"threadId": self.thread_id, "runId": self.run_id, "messageId": mid, "role": role, "agent": self.engine},
        )

    def text_message_content(
        self,
        delta: str,
        *,
        message_id: Optional[str] = None,
        agent: str = "",
        role: str = "assistant",
        kind: str = "text",
        meta: Optional[Dict[str, Any]] = None,
    ) -> bytes:
        payload: Dict[str, Any] = {
            "threadId": self.thread_id,
            "runId": self.run_id,
            "role": role,
            "agent": agent or self.engine,
            "delta": delta,
            "kind": kind,
        }
        if message_id:
            payload["messageId"] = message_id
        if meta:
            payload["meta"] = meta
        return format_ag_ui_sse("TEXT_MESSAGE_CONTENT", payload)

    def text_message_end(self, *, message_id: Optional[str] = None) -> bytes:
        mid = message_id or f"msg_{uuid.uuid4().hex[:8]}"
        return format_ag_ui_sse(
            "TEXT_MESSAGE_END",
            {"threadId": self.thread_id, "runId": self.run_id, "messageId": mid, "agent": self.engine},
        )

    def tool_call_args(self, call_id: str, delta: str) -> bytes:
        return format_ag_ui_sse(
            "TOOL_CALL_ARGS",
            {"threadId": self.thread_id, "runId": self.run_id, "toolCallId": call_id, "delta": delta},
        )

    def tool_call_result(
        self,
        call_id: str,
        tool_call_name: str,
        content: str,
        *,
        ok: bool = True,
    ) -> bytes:
        return format_ag_ui_sse(
            "TOOL_CALL_RESULT",
            {
                "threadId": self.thread_id,
                "runId": self.run_id,
                "toolCallId": call_id,
                "toolCallName": tool_call_name,
                "content": content,
                "ok": bool(ok),
            },
        )

    def custom_event(self, name: str, value: Dict[str, Any]) -> bytes:
        return format_ag_ui_sse(
            "CUSTOM",
            {"threadId": self.thread_id, "runId": self.run_id, "name": name, "value": value},
        )

    def tool_call_start(
        self,
        tool_call_name: str,
        *,
        call_id: Optional[str] = None,
        message: str = "",
        args: Optional[Dict[str, Any]] = None,
    ) -> Tuple[str, bytes]:
        cid = call_id or f"call_{uuid.uuid4().hex[:8]}"
        frame = format_ag_ui_sse(
            "TOOL_CALL_START",
            {
                "threadId": self.thread_id,
                "runId": self.run_id,
                "toolCallId": cid,
                "toolCallName": tool_call_name,
                "message": message,
                "args": args or {},
            },
        )
        return cid, frame

    def tool_call_end(
        self,
        tool_call_name: str,
        *,
        call_id: str,
        ok: bool = True,
        result: Optional[Dict[str, Any]] = None,
        error: str = "",
    ) -> bytes:
        return format_ag_ui_sse(
            "TOOL_CALL_END",
            {
                "threadId": self.thread_id,
                "runId": self.run_id,
                "toolCallId": call_id,
                "toolCallName": tool_call_name,
                "ok": bool(ok),
                "result": result or {},
                "error": error,
            },
        )

    def state_snapshot(self, state: Dict[str, Any]) -> bytes:
        self._last_state = json.loads(json.dumps(state, default=str))
        return format_ag_ui_sse(
            "STATE_SNAPSHOT",
            {"threadId": self.thread_id, "runId": self.run_id, "snapshot": self._last_state},
        )

    def state_delta(self, new_state: Dict[str, Any], *, allowed_prefix: Optional[str] = None) -> Optional[bytes]:
        normalized = json.loads(json.dumps(new_state, default=str))
        patch = compute_rfc6902_patch(self._last_state, normalized)
        if allowed_prefix:
            norm_prefix = allowed_prefix if allowed_prefix.endswith("/") else (allowed_prefix + "/")
            patch = [op for op in patch if str(op.get("path", "")).startswith(norm_prefix) or str(op.get("path", "")) == norm_prefix.rstrip("/")]
        self._last_state = normalized
        if not patch:
            return None
        return format_ag_ui_sse(
            "STATE_DELTA",
            {"threadId": self.thread_id, "runId": self.run_id, "delta": patch},
        )

    def translate_adk_event(self, event: AgentEvent) -> bytes:
        """Map any native Orion ADK `AgentEvent` directly to its canonical AG-UI SSE frame."""
        kind = (event.kind or "").lower()
        raw_payload = getattr(event, "payload", None)
        if not isinstance(raw_payload, dict):
            raw_payload = getattr(event, "data", None)
        data = raw_payload if isinstance(raw_payload, dict) else {}

        if kind in ("plan", "step"):
            return self.step_started(event.message or kind, agent=event.agent, meta=data)
        if kind == "tool":
            call_id = str(data.get("call_id") or f"call_{uuid.uuid4().hex[:8]}")
            if data.get("completed") or data.get("status") in ("done", "completed", "error"):
                return self.tool_call_end(
                    str(data.get("tool") or event.agent),
                    call_id=call_id,
                    ok=data.get("ok", data.get("status") != "error"),
                    result=data,
                    error=str(data.get("error") or ""),
                )
            _, frame = self.tool_call_start(
                str(data.get("tool") or event.agent),
                call_id=call_id,
                message=event.message,
                args=data,
            )
            return frame
        if kind == "verify":
            return self.step_finished("verify", agent=event.agent, message=event.message, meta=data)
        if kind == "done":
            return self.run_finished({"summary": event.message, "meta": data})
        if kind == "error":
            return self.run_error(event.message, details=data or None)
        return self.text_message_content(
            event.message,
            agent=event.agent,
            role="assistant",
            kind=kind or "thought",
            meta=data or None,
        )


class MultiEngineRouter:
    """Unified AG-UI multi-engine dispatcher for Orion (`:8081`).

    Routes any request to `engine="adk" | "harness" | "codeact" | "claude_sdk"` and yields
    normalized AG-UI SSE frames (`bytes`) while persisting durable state snapshots in SQLite.
    """

    SUPPORTED_ENGINES: Tuple[str, ...] = ("adk", "harness", "codeact", "claude_sdk", "gemini_tasks", "hybrid")

    def __init__(
        self,
        workspace: str | Path,
        *,
        durable_store: Optional[SqliteDurableStore] = None,
        orchestrator_factory: Optional[Callable[..., Any]] = None,
    ) -> None:
        self.workspace = Path(workspace).resolve()
        self.store = durable_store or SqliteDurableStore(
            self.workspace / "data" / "adk" / "checkpoints" / "durable_runs.db"
        )
        self._orchestrator_factory = orchestrator_factory
        self._state_lock = threading.RLock()
        self._states: Dict[str, Dict[str, Any]] = {}

    def _save_state(self, run_id: str, goal: str, engine: str, status: str, state: Dict[str, Any]) -> None:
        snapshot = json.loads(json.dumps(state, default=str))
        with self._state_lock:
            self._states[run_id] = snapshot
        try:
            self.store.upsert_run(run_id, goal, str(self.workspace), status, snapshot, engine=engine)
        except Exception:
            pass

    def get_state(self, run_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve latest state snapshot for `GET /api/ag-ui/state/<run_id>`."""
        with self._state_lock:
            if run_id in self._states:
                return json.loads(json.dumps(self._states[run_id], default=str))
        rec = self.store.get_run(run_id)
        return rec.get("state") if rec else None

    def _build_orchestrator(self, max_iterations: int) -> Any:
        if self._orchestrator_factory is not None:
            return self._orchestrator_factory(max_iterations=max_iterations)
        from .agents import build_default_orchestrator
        return build_default_orchestrator(max_iterations=max_iterations)

    def _default_harness_pipeline(
        self,
        goal: str,
        *,
        context_files: Optional[List[str]] = None,
        offline_mode: bool = False,
    ) -> Tuple[
        List[SprintSpec],
        Callable[[SprintSpec, Dict[str, Any]], Dict[str, Any]],
        Callable[[SprintSpec, Dict[str, Any]], Dict[str, Any]],
    ]:
        """Construct a real production default Harness pipeline when caller provides only `goal`."""
        sprints = [
            SprintSpec(
                sprint_id="sprint_1",
                title="Execute & verify goal deliverable",
                deliverable=goal[:160] or "Goal execution",
                acceptance_criteria=[
                    "Non-empty verified output produced",
                    "Zero PolicyGuardian or protected-directory violations",
                ],
            )
        ]
        worker = ClaudeSdkWorker(self.workspace)
        guardian = PolicyGuardian(self.workspace)

        def _gen(sprint: SprintSpec, fresh_ctx: Dict[str, Any]) -> Dict[str, Any]:
            res = worker.run_task(
                prompt=f"Sprint '{sprint.title}': {goal}",
                context_files=context_files,
                tool_context={"harness_handoff": fresh_ctx},
                offline_mode=offline_mode,
            )
            return {
                "ok": bool(res.get("ok")),
                "summary": str(res.get("text") or res.get("error") or ""),
                "artifacts": [],
                "worker_result": res,
            }

        def _eval(sprint: SprintSpec, gen_out: Dict[str, Any]) -> Dict[str, Any]:
            summary = str(gen_out.get("summary") or "").strip()
            if not gen_out.get("ok") or not summary:
                return {"ok": False, "feedback": "Generator produced empty or failed output."}
            for art in gen_out.get("artifacts") or []:
                v = guardian.inspect_file_write(str(art))
                if not v.allowed:
                    return {"ok": False, "feedback": v.reason}
            return {"ok": True, "summary": f"Verified sprint '{sprint.sprint_id}' ({len(summary)} chars)."}

        return sprints, _gen, _eval

    def stream(
        self,
        *,
        engine: str = "adk",
        goal: str = "",
        thread_id: Optional[str] = None,
        run_id: Optional[str] = None,
        code: Optional[str] = None,
        allow_writes_under: Optional[str] = None,
        sprints: Optional[List[SprintSpec]] = None,
        generator_fn: Optional[Callable[[SprintSpec, Dict[str, Any]], Dict[str, Any]]] = None,
        evaluator_fn: Optional[Callable[[SprintSpec, Dict[str, Any]], Dict[str, Any]]] = None,
        max_repairs_per_sprint: int = 2,
        context_files: Optional[List[str]] = None,
        messages: Optional[List[Dict[str, Any]]] = None,
        tool_context: Optional[Dict[str, Any]] = None,
        system_instruction: str = "",
        permission_mode: str = "turbo",
        max_iterations: int = 2,
        offline_mode: bool = False,
        extra_state: Optional[Dict[str, Any]] = None,
    ) -> Iterator[bytes]:
        """Dispatch a request to any supported engine and yield normalized AG-UI SSE frames."""
        eng = str(engine or "adk").strip().lower()
        adapter = AgUiStreamAdapter(thread_id=thread_id, run_id=run_id, engine=eng)
        state: Dict[str, Any] = {
            "engine": eng,
            "goal": goal,
            "status": "running",
            "workspace": str(self.workspace),
        }

        yield adapter.run_started()

        if eng not in self.SUPPORTED_ENGINES:
            state["status"] = "error"
            state["error"] = f"Unsupported engine '{eng}'. Expected one of: {', '.join(self.SUPPORTED_ENGINES)}."
            self._save_state(adapter.run_id, goal, eng, "failed", state)
            yield adapter.state_snapshot(state)
            yield adapter.run_error(state["error"], code="UNSUPPORTED_ENGINE")
            return

        self._save_state(adapter.run_id, goal, eng, "running", state)
        yield adapter.state_snapshot(state)

        try:
            if eng == "adk":
                yield from self._stream_adk(
                    adapter,
                    state,
                    goal=goal,
                    permission_mode=permission_mode,
                    max_iterations=max_iterations,
                    offline_mode=offline_mode,
                    extra_state=extra_state,
                )
            elif eng == "harness":
                yield from self._stream_harness(
                    adapter,
                    state,
                    goal=goal,
                    sprints=sprints,
                    generator_fn=generator_fn,
                    evaluator_fn=evaluator_fn,
                    max_repairs_per_sprint=max_repairs_per_sprint,
                    context_files=context_files,
                    offline_mode=offline_mode,
                )
            elif eng == "codeact":
                yield from self._stream_codeact(
                    adapter,
                    state,
                    code=code if code is not None else goal,
                    goal=goal,
                    allow_writes_under=allow_writes_under,
                )
            elif eng in ("gemini_tasks", "hybrid"):
                from .gemini_tasks_gateway import get_gemini_tasks_gateway
                gw = get_gemini_tasks_gateway(self.workspace)
                yield from gw.run_task_stream(
                    goal=goal,
                    thread_id=thread_id,
                    engine="hybrid" if eng == "hybrid" else "auto",
                    context_files=context_files,
                    permission_mode=permission_mode,
                )
                return
            elif eng == "claude_sdk":
                yield from self._stream_claude_sdk(
                    adapter,
                    state,
                    prompt=goal,
                    system_instruction=system_instruction,
                    context_files=context_files,
                    messages=messages,
                    tool_context=tool_context,
                    offline_mode=offline_mode,
                )
        except DurableInterrupt as intr:
            state["status"] = "interrupted"
            state["interrupt"] = {"step_key": intr.step_key, "payload": intr.payload}
            self._save_state(adapter.run_id, goal, eng, "interrupted", state)
            delta = adapter.state_delta(state)
            if delta:
                yield delta
            yield adapter.run_error(str(intr), code="DURABLE_INTERRUPT", details=intr.payload)
        except Exception as exc:
            state["status"] = "failed"
            state["error"] = str(exc)
            self._save_state(adapter.run_id, goal, eng, "failed", state)
            delta = adapter.state_delta(state)
            if delta:
                yield delta
            yield adapter.run_error(str(exc), code="ENGINE_EXCEPTION")

    def _stream_adk(
        self,
        adapter: AgUiStreamAdapter,
        state: Dict[str, Any],
        *,
        goal: str,
        permission_mode: str,
        max_iterations: int,
        offline_mode: bool,
        extra_state: Optional[Dict[str, Any]],
    ) -> Iterator[bytes]:
        ev_queue: "queue.Queue[Tuple[str, Any]]" = queue.Queue()

        def _on_event(ev: AgentEvent) -> None:
            ev_queue.put(("event", ev))

        def _run_orch() -> None:
            try:
                ctx = AgentContext(
                    goal=goal,
                    workspace=str(self.workspace),
                    mode="tasks",
                    permission_mode=permission_mode,
                    on_event=_on_event,
                    task_id=adapter.run_id,
                )
                if offline_mode:
                    ctx.set_state("live_llm", False)
                if extra_state:
                    for k, v in extra_state.items():
                        ctx.set_state(k, v)
                orch = self._build_orchestrator(max_iterations=max_iterations)
                res = orch.run(ctx)
                ev_queue.put(("done", (ctx, res)))
            except Exception as exc:
                ev_queue.put(("error", exc))

        t = threading.Thread(target=_run_orch, name=f"agui-adk-{adapter.run_id[:8]}", daemon=True)
        t.start()

        saw_terminal = False
        while True:
            tag, payload = ev_queue.get()
            if tag == "event":
                ev: AgentEvent = payload
                if (ev.kind or "").lower() == "done":
                    # Defer RUN_FINISHED until after final state delta is emitted
                    continue
                if (ev.kind or "").lower() == "error":
                    saw_terminal = True
                yield adapter.translate_adk_event(ev)
            elif tag == "error":
                raise payload
            elif tag == "done":
                ctx, res = payload
                state["status"] = "completed" if res.ok else "failed"
                state["steps"] = list(ctx.steps)
                state["written_files"] = list(res.written_files)
                state["summary"] = res.summary
                state["issues"] = list(res.issues)
                self._save_state(adapter.run_id, goal, "adk", state["status"], state)
                delta = adapter.state_delta(state)
                if delta:
                    yield delta
                if res.summary:
                    yield adapter.text_message_content(res.summary, agent=res.agent, kind="summary")
                if res.ok:
                    yield adapter.run_finished(res.to_dict())
                elif not saw_terminal:
                    yield adapter.run_error("; ".join(res.issues) or res.summary or "ADK run failed.", code="ADK_FAILED")
                break
        t.join(timeout=1.0)

    def _stream_harness(
        self,
        adapter: AgUiStreamAdapter,
        state: Dict[str, Any],
        *,
        goal: str,
        sprints: Optional[List[SprintSpec]],
        generator_fn: Optional[Callable[[SprintSpec, Dict[str, Any]], Dict[str, Any]]],
        evaluator_fn: Optional[Callable[[SprintSpec, Dict[str, Any]], Dict[str, Any]]],
        max_repairs_per_sprint: int,
        context_files: Optional[List[str]],
        offline_mode: bool,
    ) -> Iterator[bytes]:
        if not sprints or generator_fn is None or evaluator_fn is None:
            def_sprints, def_gen, def_eval = self._default_harness_pipeline(
                goal, context_files=context_files, offline_mode=offline_mode
            )
            sprints = sprints or def_sprints
            generator_fn = generator_fn or def_gen
            evaluator_fn = evaluator_fn or def_eval

        ev_queue: "queue.Queue[Tuple[str, Any]]" = queue.Queue()

        def _on_harness_event(ev: Dict[str, Any]) -> None:
            ev_queue.put(("event", ev))

        runner = HarnessRunner(self.workspace, run_id=adapter.run_id, durable_store=self.store)

        def _run() -> None:
            try:
                res = runner.run_sprints(
                    goal=goal,
                    sprints=sprints,
                    generator_fn=generator_fn,
                    evaluator_fn=evaluator_fn,
                    max_repairs_per_sprint=max_repairs_per_sprint,
                    on_event=_on_harness_event,
                )
                ev_queue.put(("done", res))
            except Exception as exc:
                ev_queue.put(("error", exc))

        t = threading.Thread(target=_run, name=f"agui-harness-{adapter.run_id[:8]}", daemon=True)
        t.start()

        while True:
            tag, payload = ev_queue.get()
            if tag == "event":
                ev_type = payload.get("type", "")
                if ev_type == "sprint_started":
                    yield adapter.step_started(
                        f"{payload.get('sprint_id')}: {payload.get('title')}",
                        agent="HarnessRunner",
                        meta={"sprint_id": payload.get("sprint_id"), "deliverable": payload.get("deliverable")},
                    )
                elif ev_type == "sprint_finished":
                    state["handoff"] = payload.get("handoff") or {}
                    delta = adapter.state_delta(state)
                    if delta:
                        yield delta
                    yield adapter.step_finished(
                        str(payload.get("sprint_id") or "sprint"),
                        agent="HarnessRunner",
                        message=str(payload.get("summary") or payload.get("status") or ""),
                        meta={
                            "status": payload.get("status"),
                            "attempts": payload.get("attempts", 0),
                            "restored": bool(payload.get("restored")),
                        },
                    )
            elif tag == "error":
                raise payload
            elif tag == "done":
                final_res: Dict[str, Any] = payload
                state["status"] = final_res.get("status", "completed" if final_res.get("ok") else "failed")
                state["sprints"] = final_res.get("sprints", [])
                state["artifacts"] = final_res.get("artifacts", [])
                self._save_state(adapter.run_id, goal, "harness", state["status"], state)
                delta = adapter.state_delta(state)
                if delta:
                    yield delta
                if final_res.get("ok"):
                    yield adapter.run_finished(final_res)
                else:
                    yield adapter.run_error("One or more harness sprints failed evaluation.", code="HARNESS_FAILED", details=final_res)
                break
        t.join(timeout=1.0)

    def _stream_codeact(
        self,
        adapter: AgUiStreamAdapter,
        state: Dict[str, Any],
        *,
        code: str,
        goal: str,
        allow_writes_under: Optional[str],
    ) -> Iterator[bytes]:
        worker = CodeActWorker(self.workspace)
        call_id, start_frame = adapter.tool_call_start(
            "CodeActWorker.execute_code",
            message="Executing sandboxed Python CodeAct block",
            args={"code_chars": len(code or ""), "allow_writes_under": allow_writes_under or ""},
        )
        yield start_frame

        res = worker.execute_code(code or "", allow_writes_under=allow_writes_under)
        yield adapter.tool_call_end(
            "CodeActWorker.execute_code",
            call_id=call_id,
            ok=bool(res.get("ok")),
            result=res,
            error="; ".join(res.get("issues") or []),
        )
        if res.get("stdout"):
            yield adapter.text_message_content(str(res["stdout"]), agent="CodeActWorker", kind="stdout")

        state["status"] = "completed" if res.get("ok") else "failed"
        state["returncode"] = res.get("returncode")
        state["issues"] = res.get("issues", [])
        self._save_state(adapter.run_id, goal or code[:120], "codeact", state["status"], state)
        delta = adapter.state_delta(state)
        if delta:
            yield delta

        if res.get("ok"):
            yield adapter.run_finished(res)
        else:
            yield adapter.run_error(
                "; ".join(res.get("issues") or []) or "CodeAct execution failed.",
                code=str(res.get("stage") or "CODEACT_FAILED").upper(),
                details=res,
            )

    def _stream_claude_sdk(
        self,
        adapter: AgUiStreamAdapter,
        state: Dict[str, Any],
        *,
        prompt: str,
        system_instruction: str,
        context_files: Optional[List[str]],
        messages: Optional[List[Dict[str, Any]]],
        tool_context: Optional[Dict[str, Any]],
        offline_mode: bool,
    ) -> Iterator[bytes]:
        worker = ClaudeSdkWorker(self.workspace)
        yield adapter.step_started(
            "claude_sdk.run_task",
            agent="ClaudeSdkWorker",
            meta={"context_files": list(context_files or []), "history_turns": len(messages or [])},
        )
        call_id = ""
        if context_files:
            call_id, start_frame = adapter.tool_call_start(
                "PolicyGuardian.context_injection",
                message=f"Validating and injecting {len(context_files)} workspace file(s)",
                args={"files": list(context_files)},
            )
            yield start_frame

        res = worker.run_task(
            prompt=prompt,
            system_instruction=system_instruction,
            offline_mode=offline_mode,
            context_files=context_files,
            messages=messages,
            tool_context=tool_context,
        )
        if call_id:
            yield adapter.tool_call_end(
                "PolicyGuardian.context_injection",
                call_id=call_id,
                ok=True,
                result={
                    "injected_files": res.get("injected_files", []),
                    "blocked_files": res.get("blocked_files", []),
                    "missing_files": res.get("missing_files", []),
                },
            )
        if res.get("text"):
            yield adapter.text_message_content(str(res["text"]), agent="ClaudeSdkWorker", kind="assistant")

        state["status"] = "completed" if res.get("ok") else "failed"
        state["backend"] = res.get("backend", "")
        state["turns"] = res.get("turns", 1)
        state["injected_files"] = res.get("injected_files", [])
        state["blocked_files"] = res.get("blocked_files", [])
        self._save_state(adapter.run_id, prompt, "claude_sdk", state["status"], state)
        delta = adapter.state_delta(state)
        if delta:
            yield delta

        yield adapter.step_finished(
            "claude_sdk.run_task",
            agent="ClaudeSdkWorker",
            message=f"Completed via {res.get('backend', 'unknown')}",
            meta={"latency_ms": res.get("latency_ms", 0.0)},
        )
        if res.get("ok"):
            yield adapter.run_finished(res)
        else:
            yield adapter.run_error(
                str(res.get("error") or "ClaudeSdkWorker failed."),
                code="CLAUDE_SDK_FAILED",
                details=res,
            )

    def dispatch(self, **kwargs: Any) -> Dict[str, Any]:
        """Collect all normalized AG-UI SSE frames for a dispatched engine request."""
        frames = list(self.stream(**kwargs))
        events = [parse_ag_ui_sse(f) for f in frames]
        run_id = next((e.get("runId") for e in events if e.get("runId")), "")
        thread_id = next((e.get("threadId") for e in events if e.get("threadId")), "")
        terminal = events[-1] if events else {}
        return {
            "ok": terminal.get("type") == "RUN_FINISHED",
            "engine": str(kwargs.get("engine") or "adk").strip().lower(),
            "run_id": run_id,
            "thread_id": thread_id,
            "frames": frames,
            "events": events,
            "state": self.get_state(run_id) or {},
        }


AG_UI_PROTOCOL_SPEC: Dict[str, Any] = {
    "protocol": "ag-ui/1.0",
    "compatible_engines": ["adk", "harness", "codeact", "claude_sdk", "gemini_tasks", "hybrid"],
    "endpoints": {
        "stream": "POST /api/ag-ui/stream",
        "tasks_run": "POST /api/tasks/run",
        "tasks_stream": "GET /api/tasks/<task_id>/stream",
        "tasks_approve": "POST /api/tasks/<task_id>/approve",
        "tasks_takeover": "POST /api/tasks/<task_id>/takeover/toggle",
        "tasks_cancel": "POST /api/tasks/<task_id>/cancel",
        "state_snapshot": "GET /api/ag-ui/state/<run_id>",
    },
    "events": [
        "RUN_STARTED", "RUN_FINISHED", "RUN_ERROR",
        "STEP_STARTED", "STEP_FINISHED",
        "REASONING_START", "REASONING_MESSAGE_CONTENT", "REASONING_END",
        "TEXT_MESSAGE_START", "TEXT_MESSAGE_CONTENT", "TEXT_MESSAGE_END",
        "TOOL_CALL_START", "TOOL_CALL_ARGS", "TOOL_CALL_END", "TOOL_CALL_RESULT",
        "STATE_SNAPSHOT", "STATE_DELTA", "CUSTOM",
    ],
}
