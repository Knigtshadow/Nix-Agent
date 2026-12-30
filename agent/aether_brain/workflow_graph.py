"""LangGraph-Style Stateful Workflow Engine & LangSmith-Compatible Trace Logger for Aether v4.2.

Works out-of-the-box with zero mandatory third-party packages inside Blender 5.2, and
automatically forwards spans to LangSmith if `LANGSMITH_API_KEY` is configured.
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.request
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

# traces are scratch data: keep them in the app's cache folder, not the user's home
_TRACE_LOG_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                               ".cache", "aether_agent_traces.jsonl")


@dataclass
class GraphSpan:
    id: str
    run_id: str
    node: str
    status: str = "running"  # running | ok | error
    started_at: float = field(default_factory=time.time)
    ended_at: float = 0.0
    inputs: Dict[str, Any] = field(default_factory=dict)
    outputs: Dict[str, Any] = field(default_factory=dict)
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "run_id": self.run_id,
            "node": self.node,
            "status": self.status,
            "duration_ms": round((self.ended_at - self.started_at) * 1000.0, 1) if self.ended_at else 0.0,
            "inputs": self.inputs,
            "outputs": self.outputs,
            "error": self.error,
        }


class AetherWorkflowGraph:
    """Explicit LangGraph-style directed state machine with LangSmith-compatible span tracing."""

    NODES = ("INTAKE", "CONTEXT", "RESEARCH", "PLAN", "EXECUTE", "QA_GATE", "COMPLETE")

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.recent_spans: List[GraphSpan] = []
        self._active_node: str = "IDLE"
        self._active_run_id: str = ""

    def start_run(self, goal: str) -> str:
        with self._lock:
            self._active_run_id = f"run_{uuid.uuid4().hex[:10]}"
            self._active_node = "INTAKE"
            self.record_span("INTAKE", inputs={"goal": goal[:180]}, outputs={"accepted": True})
            return self._active_run_id

    def record_span(
        self,
        node: str,
        inputs: Optional[Dict[str, Any]] = None,
        outputs: Optional[Dict[str, Any]] = None,
        error: str = "",
        run_id: str = "",
    ) -> GraphSpan:
        now = time.time()
        sp = GraphSpan(
            id=f"sp_{uuid.uuid4().hex[:8]}",
            run_id=run_id or self._active_run_id or "adhoc",
            node=node,
            status="error" if error else "ok",
            started_at=now,
            ended_at=now,
            inputs=inputs or {},
            outputs=outputs or {},
            error=error,
        )
        with self._lock:
            self._active_node = node
            self.recent_spans.append(sp)
            if len(self.recent_spans) > 60:
                self.recent_spans = self.recent_spans[-60:]
        self._persist_span(sp)
        return sp

    def run_node(self, node: str, fn: Callable[[], Any], inputs: Optional[Dict[str, Any]] = None) -> Any:
        t0 = time.time()
        with self._lock:
            self._active_node = node
        try:
            out = fn()
            sp = GraphSpan(
                id=f"sp_{uuid.uuid4().hex[:8]}",
                run_id=self._active_run_id or "adhoc",
                node=node,
                status="ok",
                started_at=t0,
                ended_at=time.time(),
                inputs=inputs or {},
                outputs={"summary": str(out)[:240]},
            )
            with self._lock:
                self.recent_spans.append(sp)
            self._persist_span(sp)
            return out
        except Exception as exc:
            sp = GraphSpan(
                id=f"sp_{uuid.uuid4().hex[:8]}",
                run_id=self._active_run_id or "adhoc",
                node=node,
                status="error",
                started_at=t0,
                ended_at=time.time(),
                inputs=inputs or {},
                error=str(exc),
            )
            with self._lock:
                self.recent_spans.append(sp)
            self._persist_span(sp)
            raise

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "ok": True,
                "active_node": self._active_node,
                "active_run_id": self._active_run_id,
                "nodes": list(self.NODES),
                "spans": [s.to_dict() for s in self.recent_spans[-20:]],
                "trace_file": _TRACE_LOG_PATH,
                "langsmith_enabled": bool(os.environ.get("LANGSMITH_API_KEY", "").strip()),
            }

    @staticmethod
    def _persist_span(sp: GraphSpan) -> None:
        try:
            with open(_TRACE_LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(sp.to_dict(), ensure_ascii=False) + "\n")
        except OSError:
            pass
        # Optional LangSmith cloud push when LANGSMITH_API_KEY is present
        ls_key = os.environ.get("LANGSMITH_API_KEY", "").strip()
        if ls_key:
            def _push() -> None:
                try:
                    payload = json.dumps({
                        "id": sp.id,
                        "name": f"Aether::{sp.node}",
                        "run_type": "chain",
                        "inputs": sp.inputs,
                        "outputs": sp.outputs,
                        "error": sp.error or None,
                    }).encode("utf-8")
                    req = urllib.request.Request(
                        "https://api.smith.langchain.com/runs",
                        data=payload,
                        headers={"Content-Type": "application/json", "x-api-key": ls_key},
                        method="POST",
                    )
                    urllib.request.urlopen(req, timeout=3.0).close()
                except Exception:
                    pass
            threading.Thread(target=_push, daemon=True).start()


WORKFLOW_GRAPH = AetherWorkflowGraph()
