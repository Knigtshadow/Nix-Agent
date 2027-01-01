"""ADK 2.0 + Claude Code Brain Router: DAG Planning, ThreadSafeBlackboard, Self-Healing Execution.

Provides:
- `DagNode`: typed DAG task node with dependencies, effort, and status tracking.
- `ThreadSafeBlackboard`: RLock-protected shared state with atomic JSON checkpointing
  and cooperative `cancel_event` / `pause_event`.
- `plan_dag_with_llm()`: structured JSON DAG decomposition for any language (including
  Arabic and English), with deterministic multilingual heuristic fallback when offline.
- `run_self_healing_dag()`: topological wave execution with Critic inside the retry loop,
  partial-branch retry only, effort/model escalation (`Medium -> High -> orchestrator_model`),
  and stagnation breaking.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .auto_selector import auto_select_plan
from .base import MODEL_ROUTING, AgentContext, AgentResult, BaseAgent
from .llm_bridge import LLMResponse, call_adk_llm_structured


@dataclass
class DagNode:
    """Single executable unit inside a planned ADK task DAG."""

    id: str
    domain: str
    title: str
    instruction: str
    depends_on: List[str] = field(default_factory=list)
    effort: str = "Medium"
    model_tier: str = "executor"
    status: str = "pending"  # pending | running | done | failed | skipped | cancelled
    attempts: int = 0
    last_error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DagNode":
        return cls(
            id=str(data.get("id") or f"node-{uuid.uuid4().hex[:6]}"),
            domain=str(data.get("domain") or "code").strip().lower(),
            title=str(data.get("title") or data.get("id") or "Task Node"),
            instruction=str(data.get("instruction") or data.get("title") or ""),
            depends_on=[str(d) for d in (data.get("depends_on") or []) if d],
            effort=str(data.get("effort") or "Medium"),
            model_tier=str(data.get("model_tier") or "executor"),
            status=str(data.get("status") or "pending"),
            attempts=int(data.get("attempts") or 0),
            last_error=str(data.get("last_error") or ""),
        )


class ThreadSafeBlackboard:
    """RLock-protected shared blackboard with atomic JSON checkpointing and lifecycle events."""

    def __init__(
        self,
        initial_state: Optional[Dict[str, Any]] = None,
        *,
        cancel_event: Optional[threading.Event] = None,
        pause_event: Optional[threading.Event] = None,
    ) -> None:
        self._lock = threading.RLock()
        self._data: Dict[str, Any] = dict(initial_state or {})
        self._node_status: Dict[str, str] = {}
        self._node_results: Dict[str, Dict[str, Any]] = {}
        self.cancel_event: threading.Event = cancel_event if cancel_event is not None else threading.Event()
        if pause_event is not None:
            self.pause_event: threading.Event = pause_event
        else:
            self.pause_event = threading.Event()
            self.pause_event.set()

    def is_cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def is_paused(self) -> bool:
        return not self.pause_event.is_set()

    def cancel(self) -> None:
        self.cancel_event.set()
        self.pause_event.set()

    def pause(self) -> None:
        self.pause_event.clear()

    def resume(self) -> None:
        self.pause_event.set()

    def wait_if_paused(self, poll_interval: float = 0.05) -> bool:
        while not self.pause_event.is_set():
            if self.cancel_event.is_set():
                return False
            self.pause_event.wait(timeout=poll_interval)
        return not self.cancel_event.is_set()

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = value

    def update(self, mapping: Dict[str, Any]) -> None:
        with self._lock:
            self._data.update(mapping)

    def delete(self, key: str) -> None:
        with self._lock:
            self._data.pop(key, None)

    def append_list(self, key: str, item: Any) -> None:
        with self._lock:
            lst = self._data.setdefault(key, [])
            if isinstance(lst, list):
                lst.append(item)

    def set_node_status(
        self,
        node_id: str,
        status: str,
        result_dict: Optional[Dict[str, Any]] = None,
    ) -> None:
        with self._lock:
            self._node_status[node_id] = status
            if result_dict is not None:
                self._node_results[node_id] = dict(result_dict)

    def get_node_statuses(self) -> Dict[str, str]:
        with self._lock:
            return dict(self._node_status)

    def get_node_results(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            return {k: dict(v) for k, v in self._node_results.items()}

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "data": dict(self._data),
                "node_status": dict(self._node_status),
                "node_results": {k: dict(v) for k, v in self._node_results.items()},
                "updated_at": time.time(),
            }

    def save_checkpoint(self, path: str | Path) -> str:
        """Atomically persist blackboard state via temp file + fsync + os.replace()."""
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.snapshot(), indent=2, default=str, ensure_ascii=False)
        tmp = out.parent / f".{out.name}.{uuid.uuid4().hex[:8]}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(str(tmp), str(out))
        except Exception:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            raise
        return str(out)

    @classmethod
    def load_checkpoint(
        cls,
        path: str | Path,
        *,
        cancel_event: Optional[threading.Event] = None,
        pause_event: Optional[threading.Event] = None,
    ) -> "ThreadSafeBlackboard":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        bb = cls(
            initial_state=raw.get("data") if isinstance(raw.get("data"), dict) else {},
            cancel_event=cancel_event,
            pause_event=pause_event,
        )
        with bb._lock:
            if isinstance(raw.get("node_status"), dict):
                bb._node_status = {str(k): str(v) for k, v in raw["node_status"].items()}
            if isinstance(raw.get("node_results"), dict):
                bb._node_results = {
                    str(k): dict(v) for k, v in raw["node_results"].items() if isinstance(v, dict)
                }
        return bb


_DAG_PLANNER_SYSTEM = """You are the Orion ADK 2.0 Brain Router.
Decompose the user's goal (which may be in English, Arabic, or any other language) into a minimal, valid Directed Acyclic Graph (DAG) of 1 to 6 specialist tasks.
Return ONLY valid JSON matching this schema:
{
  "nodes": [
    {
      "id": "n1",
      "domain": "research | code | design | video",
      "title": "Short clear title",
      "instruction": "Focused actionable instruction for this specialist node",
      "depends_on": [],
      "effort": "Low | Medium | High"
    }
  ]
}
Rules:
- Use ONLY domains from the allowed domain list.
- Independent tasks MUST have empty depends_on so they run in parallel.
- Dependent tasks MUST list prerequisite node IDs in depends_on (strictly acyclic).
- Keep titles concise; preserve the user's intent and language context."""


def _extract_json_blob(text: str) -> Optional[Any]:
    """Extract a JSON object or array from raw LLM text (including fenced code blocks)."""
    raw = (text or "").strip()
    if not raw:
        return None
    # Try fenced ```json ... ``` block first
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, flags=re.IGNORECASE)
    candidates = [m.group(1).strip()] if m else []
    candidates.append(raw)
    # Also try slicing from first { or [ to last } or ]
    for opener, closer in (("{", "}"), ("[", "]")):
        i, j = raw.find(opener), raw.rfind(closer)
        if 0 <= i < j:
            candidates.append(raw[i : j + 1])

    for cand in candidates:
        try:
            return json.loads(cand)
        except Exception:
            continue
    return None


def _sanitize_dag_nodes(
    nodes: List[DagNode],
    allowed_domains: List[str],
    fallback_goal: str,
) -> List[DagNode]:
    """Validate domains, deduplicate IDs, drop invalid/self edges, and break any cycles."""
    valid_domains = [d.lower() for d in allowed_domains] or ["code"]
    default_domain = "code" if "code" in valid_domains else valid_domains[0]

    cleaned: List[DagNode] = []
    seen_ids: Set[str] = set()
    for idx, node in enumerate(nodes[:8], start=1):
        nid = re.sub(r"[^a-zA-Z0-9_-]", "_", node.id.strip()) or f"n{idx}"
        while nid in seen_ids:
            nid = f"{nid}_{idx}"
        seen_ids.add(nid)
        dom = node.domain.strip().lower()
        if dom not in valid_domains:
            dom = default_domain
        eff = node.effort.strip().capitalize()
        if eff not in ("Low", "Medium", "High"):
            eff = "Medium"
        cleaned.append(
            DagNode(
                id=nid,
                domain=dom,
                title=node.title.strip() or f"{dom.capitalize()} task",
                instruction=node.instruction.strip() or fallback_goal,
                depends_on=list(node.depends_on),
                effort=eff,
                model_tier=node.model_tier or "executor",
            )
        )

    if not cleaned:
        return [
            DagNode(
                id="n1",
                domain=default_domain,
                title=f"Execute {default_domain} workflow",
                instruction=fallback_goal,
                depends_on=[],
                effort="Medium",
            )
        ]

    # Strip unknown or self-referencing dependencies
    id_set = {n.id for n in cleaned}
    for n in cleaned:
        n.depends_on = [d for d in dict.fromkeys(n.depends_on) if d in id_set and d != n.id]

    # Break cycles deterministically using topological ordering check
    while True:
        in_deg = {n.id: len(n.depends_on) for n in cleaned}
        children: Dict[str, List[str]] = {n.id: [] for n in cleaned}
        for n in cleaned:
            for dep in n.depends_on:
                children[dep].append(n.id)
        q = deque([nid for nid, deg in in_deg.items() if deg == 0])
        visited = 0
        while q:
            cur = q.popleft()
            visited += 1
            for ch in children[cur]:
                in_deg[ch] -= 1
                if in_deg[ch] == 0:
                    q.append(ch)
        if visited == len(cleaned):
            break
        # Remove one edge from a node still in a cycle
        for n in cleaned:
            if in_deg[n.id] > 0 and n.depends_on:
                n.depends_on.pop()
                break

    return cleaned


def _heuristic_dag_fallback(goal: str, allowed_domains: List[str]) -> List[DagNode]:
    """Deterministic multilingual (Arabic + English) fallback DAG builder when LLM is offline."""
    sel = auto_select_plan(goal)
    valid_domains = [d.lower() for d in allowed_domains] or ["code"]
    matched = [d for d in sel.domains if d in valid_domains]
    if not matched:
        matched = ["code" if "code" in valid_domains else valid_domains[0]]

    nodes: List[DagNode] = []
    # If research is present alongside build domains, make research a prerequisite wave
    has_research = "research" in matched and len(matched) > 1
    research_id = "n_research" if has_research else ""

    if has_research:
        nodes.append(
            DagNode(
                id=research_id,
                domain="research",
                title="Research & analyze requirements",
                instruction=f"Investigate workspace context and requirements for: {goal}",
                depends_on=[],
                effort=sel.effort,
            )
        )

    for idx, dom in enumerate(matched, start=1):
        if has_research and dom == "research":
            continue
        deps = [research_id] if has_research else []
        nodes.append(
            DagNode(
                id=f"n_{dom}_{idx}",
                domain=dom,
                title=f"Execute {dom} specialist workflow",
                instruction=goal,
                depends_on=deps,
                effort=sel.effort,
            )
        )

    return _sanitize_dag_nodes(nodes, valid_domains, goal)


def plan_dag_with_llm(
    goal: str,
    available_domains: Optional[List[str]] = None,
    *,
    model: Optional[str] = None,
    workspace: Optional[str] = None,
    effort: str = "Medium",
    live: Optional[bool] = None,
    llm_caller: Optional[Callable[..., Any]] = None,
) -> List[DagNode]:
    """Decompose any goal (English, Arabic, etc.) into a validated DAG of `DagNode` items."""
    allowed = [d.lower() for d in (available_domains or ["research", "code", "design", "video"])]
    target_model = model or MODEL_ROUTING["orchestrator"]["model"]
    prompt = (
        f"Allowed domains: {', '.join(allowed)}\n"
        f"User goal: {goal}\n"
        "Return ONLY the JSON object with a 'nodes' array."
    )

    raw_text = ""
    try:
        if llm_caller is not None:
            resp = llm_caller(
                prompt=prompt,
                model=target_model,
                system_instruction=_DAG_PLANNER_SYSTEM,
                workspace=workspace,
                effort=effort,
                live=live,
            )
            if isinstance(resp, LLMResponse):
                raw_text = resp.text if resp.ok else ""
            elif isinstance(resp, str):
                raw_text = resp
        else:
            resp = call_adk_llm_structured(
                prompt=prompt,
                model=target_model,
                system_instruction=_DAG_PLANNER_SYSTEM,
                workspace=workspace,
                effort=effort,
                live=live,
                tier="orchestrator",
            )
            raw_text = resp.text if resp.ok else ""
    except Exception:
        raw_text = ""

    parsed = _extract_json_blob(raw_text)
    raw_nodes: List[Dict[str, Any]] = []
    if isinstance(parsed, dict) and isinstance(parsed.get("nodes"), list):
        raw_nodes = [n for n in parsed["nodes"] if isinstance(n, dict)]
    elif isinstance(parsed, list):
        raw_nodes = [n for n in parsed if isinstance(n, dict)]

    if raw_nodes:
        dag_nodes = [DagNode.from_dict(item) for item in raw_nodes]
        return _sanitize_dag_nodes(dag_nodes, allowed, goal)

    return _heuristic_dag_fallback(goal, allowed)


def compute_topological_waves(nodes: List[DagNode]) -> List[List[DagNode]]:
    """Group DAG nodes into sequential waves where all nodes in a wave can run concurrently."""
    if not nodes:
        return []
    by_id = {n.id: n for n in nodes}
    in_deg: Dict[str, int] = {n.id: 0 for n in nodes}
    children: Dict[str, List[str]] = {n.id: [] for n in nodes}

    for n in nodes:
        for dep in n.depends_on:
            if dep in by_id and dep != n.id:
                in_deg[n.id] += 1
                children[dep].append(n.id)

    waves: List[List[DagNode]] = []
    ready = [n.id for n in nodes if in_deg[n.id] == 0]
    processed: Set[str] = set()

    while ready:
        wave_nodes = [by_id[nid] for nid in ready]
        waves.append(wave_nodes)
        next_ready: List[str] = []
        for nid in ready:
            processed.add(nid)
            for ch in children[nid]:
                in_deg[ch] -= 1
                if in_deg[ch] == 0:
                    next_ready.append(ch)
        ready = next_ready

    # Defensive fallback if any cyclic node remained
    remaining = [n for n in nodes if n.id not in processed]
    if remaining:
        waves.append(remaining)
    return waves


def _descendants_of(failed_ids: Set[str], nodes: List[DagNode]) -> Set[str]:
    """Return all node IDs in `failed_ids` plus any downstream nodes transitively depending on them."""
    children: Dict[str, List[str]] = {n.id: [] for n in nodes}
    for n in nodes:
        for dep in n.depends_on:
            if dep in children:
                children[dep].append(n.id)
    affected = set(failed_ids)
    q = deque(failed_ids)
    while q:
        cur = q.popleft()
        for ch in children.get(cur, []):
            if ch not in affected:
                affected.add(ch)
                q.append(ch)
    return affected


def _escalation_profile(iteration: int, ctx: AgentContext) -> Tuple[str, str]:
    """Effort & model escalation ladder: Medium -> High -> orchestrator_model."""
    if iteration <= 1:
        return ("Medium", ctx.executor_model)
    if iteration == 2:
        return ("High", ctx.executor_model)
    return ("High", ctx.orchestrator_model)


def run_self_healing_dag(
    nodes: List[DagNode],
    subagents: Dict[str, BaseAgent],
    ctx: AgentContext,
    *,
    verifier: Optional[Callable[[AgentContext, AgentResult], List[str]]] = None,
    critic: Optional[BaseAgent] = None,
    blackboard: Optional[ThreadSafeBlackboard] = None,
    max_iterations: int = 3,
    max_workers: int = 4,
    stagnation_limit: int = 2,
) -> AgentResult:
    """Execute a DAG in topological waves with Critic inside the retry loop and partial-branch retries."""
    t0 = time.perf_counter()
    if not nodes:
        return AgentResult(ok=True, agent="BrainRouterDAG", summary="Empty DAG completed.")

    bb = blackboard or ThreadSafeBlackboard(
        cancel_event=ctx.cancel_event,
        pause_event=ctx.pause_event,
    )
    waves = compute_topological_waves(nodes)
    node_results: Dict[str, AgentResult] = {}
    node_written: Dict[str, List[str]] = {}
    node_artifacts: Dict[str, List[Dict[str, Any]]] = {}
    max_iters = max(1, int(max_iterations))
    stag_limit = max(2, int(stagnation_limit))
    orig_executor_model = ctx.executor_model
    escalation_history: List[Dict[str, Any]] = []
    prev_issue_sig: Optional[Tuple[str, ...]] = None
    stagnant_streak = 0
    had_verify_issues = False

    # Initially all nodes need to run
    pending_retry_ids: Set[str] = {n.id for n in nodes}

    def _run_single_node(node: DagNode, iter_effort: str, iter_model: str) -> Tuple[str, AgentResult]:
        if not bb.wait_if_paused() or not ctx.wait_if_paused() or bb.is_cancelled() or ctx.is_cancelled():
            node.status = "cancelled"
            bb.set_node_status(node.id, "cancelled")
            return (
                node.id,
                AgentResult(ok=False, agent=f"{node.domain}:{node.id}", summary="Cancelled.", issues=["Task cancelled"]),
            )
        ag = subagents.get(node.domain)
        if ag is None:
            node.status = "failed"
            node.last_error = f"No subagent registered for domain '{node.domain}'"
            bb.set_node_status(node.id, "failed")
            return (
                node.id,
                AgentResult(
                    ok=False,
                    agent=f"{node.domain}:{node.id}",
                    summary=node.last_error,
                    issues=[node.last_error],
                ),
            )
        node.status = "running"
        node.attempts += 1
        node.effort = iter_effort
        bb.set_node_status(node.id, "running")
        ctx.set_state(f"dag_node_{node.id}", {"title": node.title, "effort": iter_effort, "model": iter_model, "attempt": node.attempts})
        ctx.emit(
            "thought",
            "BrainRouterDAG",
            f"Running node '{node.id}' ({node.domain}) [effort={iter_effort}, model={iter_model}, attempt={node.attempts}]",
            {"node_id": node.id, "domain": node.domain, "effort": iter_effort, "model": iter_model},
        )
        res = ag.run(ctx)
        node.status = "done" if res.ok else "failed"
        node.last_error = "" if res.ok else ("; ".join(res.issues) or res.summary)
        bb.set_node_status(node.id, node.status, res.to_dict())
        return (node.id, res)

    try:
        for iteration in range(1, max_iters + 1):
            if not bb.wait_if_paused() or not ctx.wait_if_paused() or bb.is_cancelled() or ctx.is_cancelled():
                ctx.set_state("dag_status", bb.get_node_statuses())
                return AgentResult(
                    ok=False,
                    agent="BrainRouterDAG",
                    summary=f"DAG cancelled at iteration {iteration}.",
                    outputs={
                        "iterations": iteration,
                        "node_statuses": bb.get_node_statuses(),
                        "escalation_history": escalation_history,
                    },
                    issues=["Task cancelled"],
                    elapsed_sec=round(time.perf_counter() - t0, 3),
                )

            iter_effort, iter_model = _escalation_profile(iteration, ctx)
            ctx.executor_model = iter_model
            ctx.set_state("loop_iteration", iteration)
            ctx.set_state("effort", iter_effort)
            escalation_history.append({
                "iteration": iteration,
                "effort": iter_effort,
                "model": iter_model,
                "nodes_scheduled": sorted(pending_retry_ids),
            })
            ctx.set_state("escalation_history", list(escalation_history))
            ctx.emit(
                "verify",
                "BrainRouterDAG",
                f"DAG Iteration {iteration}/{max_iters} (effort={iter_effort}, model={iter_model}, running {len(pending_retry_ids)} node(s))",
                {"iteration": iteration, "effort": iter_effort, "model": iter_model, "nodes": sorted(pending_retry_ids)},
            )

            failed_this_iter: Set[str] = set()

            for wave_idx, wave in enumerate(waves, start=1):
                if not bb.wait_if_paused() or not ctx.wait_if_paused() or bb.is_cancelled() or ctx.is_cancelled():
                    return AgentResult(
                        ok=False,
                        agent="BrainRouterDAG",
                        summary=f"DAG cancelled during wave {wave_idx}.",
                        outputs={"iterations": iteration, "node_statuses": bb.get_node_statuses()},
                        issues=["Task cancelled"],
                        elapsed_sec=round(time.perf_counter() - t0, 3),
                    )

                to_run = [n for n in wave if n.id in pending_retry_ids]
                if not to_run:
                    continue

                # Skip nodes whose prerequisite failed in an earlier wave of this iteration
                runnable: List[DagNode] = []
                for n in to_run:
                    blocked_deps = [d for d in n.depends_on if d in failed_this_iter]
                    if blocked_deps:
                        n.status = "skipped"
                        n.last_error = f"Blocked by failed dependencies: {blocked_deps}"
                        bb.set_node_status(n.id, "skipped")
                        failed_this_iter.add(n.id)
                    else:
                        runnable.append(n)

                if not runnable:
                    continue

                workers = max(1, min(max_workers, len(runnable)))
                if workers == 1:
                    nid, r = _run_single_node(runnable[0], iter_effort, iter_model)
                    node_results[nid] = r
                    node_written[nid] = list(r.written_files)
                    node_artifacts[nid] = list(r.artifacts)
                    if not r.ok:
                        failed_this_iter.add(nid)
                else:
                    with ThreadPoolExecutor(max_workers=workers) as pool:
                        futs = {pool.submit(_run_single_node, n, iter_effort, iter_model): n for n in runnable}
                        for fut in as_completed(futs):
                            nid, r = fut.result()
                            node_results[nid] = r
                            node_written[nid] = list(r.written_files)
                            node_artifacts[nid] = list(r.artifacts)
                            if not r.ok:
                                failed_this_iter.add(nid)

            # Aggregate current DAG outputs across all nodes
            all_written: List[str] = []
            all_artifacts: List[Dict[str, Any]] = []
            verify_issues: List[str] = []
            for n in nodes:
                r = node_results.get(n.id)
                if r:
                    all_written.extend(node_written.get(n.id, []))
                    all_artifacts.extend(node_artifacts.get(n.id, []))
                    if not r.ok:
                        verify_issues.extend(r.issues or [r.summary])
                elif n.id in failed_this_iter:
                    verify_issues.append(n.last_error or f"Node {n.id} failed")

            agg_res = AgentResult(
                ok=len(failed_this_iter) == 0,
                agent="BrainRouterDAG",
                summary=f"Executed {len(nodes)} DAG node(s).",
                outputs={"nodes": {nid: r.to_dict() for nid, r in node_results.items()}},
                artifacts=all_artifacts,
                written_files=list(dict.fromkeys(all_written)),
                issues=list(verify_issues),
            )

            # Run Verifier INSIDE the self-healing loop
            if verifier is not None:
                try:
                    extra = verifier(ctx, agg_res) or []
                    verify_issues.extend(extra)
                except Exception as exc:
                    verify_issues.append(f"Verifier exception: {exc}")

            # Run Critic INSIDE the self-healing loop
            critic_res: Optional[AgentResult] = None
            if critic is not None and not ctx.is_cancelled():
                critic_res = critic.run(ctx)
                if not critic_res.ok or critic_res.issues:
                    verify_issues.extend(critic_res.issues or [critic_res.summary])

            verify_issues = list(dict.fromkeys(i for i in verify_issues if i))
            ctx.set_state("last_verify_issues", verify_issues)
            ctx.set_state("dag_status", bb.get_node_statuses())
            if verify_issues:
                had_verify_issues = True
                ctx.set_state("had_verify_issues", True)
                ctx.set_state("healed_from_issues", list(verify_issues))

            # Atomic checkpoint after each iteration
            try:
                ctx.save_checkpoint()
            except Exception:
                pass

            if not failed_this_iter and not verify_issues:
                ctx.emit("verify", "BrainRouterDAG", f"DAG verified PASS in {iteration} iteration(s).")
                return AgentResult(
                    ok=True,
                    agent="BrainRouterDAG",
                    summary=f"DAG verified PASS in {iteration} iteration(s) ({len(nodes)} node(s)).",
                    outputs={
                        "iterations": iteration,
                        "nodes": {nid: r.to_dict() for nid, r in node_results.items()},
                        "node_statuses": bb.get_node_statuses(),
                        "escalation_history": escalation_history,
                        "critic": critic_res.to_dict() if critic_res else None,
                    },
                    artifacts=all_artifacts,
                    written_files=list(dict.fromkeys(all_written)),
                    issues=[],
                    elapsed_sec=round(time.perf_counter() - t0, 3),
                )

            # Stagnation breaker: stop early if the exact same issues repeat consecutively
            issue_sig = tuple(sorted(verify_issues))
            if issue_sig and issue_sig == prev_issue_sig:
                stagnant_streak += 1
            else:
                prev_issue_sig = issue_sig
                stagnant_streak = 1

            if stagnant_streak >= stag_limit:
                ctx.emit(
                    "verify",
                    "BrainRouterDAG",
                    f"Stagnation detected after {iteration} iteration(s); halting retries early.",
                    {"issues": verify_issues, "stagnant_streak": stagnant_streak},
                )
                return AgentResult(
                    ok=False,
                    agent="BrainRouterDAG",
                    summary=f"Stopped early due to stagnation after {iteration} iteration(s).",
                    outputs={
                        "iterations": iteration,
                        "stagnated": True,
                        "nodes": {nid: r.to_dict() for nid, r in node_results.items()},
                        "node_statuses": bb.get_node_statuses(),
                        "escalation_history": escalation_history,
                    },
                    artifacts=all_artifacts,
                    written_files=list(dict.fromkeys(all_written)),
                    issues=verify_issues,
                    elapsed_sec=round(time.perf_counter() - t0, 3),
                )

            # Determine partial-branch retry set for next iteration:
            # 1) Directly failed nodes + their transitive dependents.
            # 2) If all nodes returned ok but verifier/critic flagged specific files, map back to owning nodes.
            retry_roots = set(failed_this_iter)
            if not retry_roots and verify_issues:
                for nid, files in node_written.items():
                    for fpath in files:
                        fname = os.path.basename(fpath)
                        if any(fpath in iss or (fname and fname in iss) for iss in verify_issues):
                            retry_roots.add(nid)
                if not retry_roots:
                    # Global critic defect not tied to a single file: retry leaf nodes
                    dep_targets = {d for n in nodes for d in n.depends_on}
                    retry_roots = {n.id for n in nodes if n.id not in dep_targets} or {n.id for n in nodes}

            pending_retry_ids = _descendants_of(retry_roots, nodes)
            ctx.emit(
                "verify",
                "BrainRouterDAG",
                f"Iteration {iteration} found {len(verify_issues)} issue(s); retrying {len(pending_retry_ids)} node(s)...",
                {"issues": verify_issues, "retry_nodes": sorted(pending_retry_ids)},
            )

        return AgentResult(
            ok=False,
            agent="BrainRouterDAG",
            summary=f"DAG reached max iterations ({max_iters}) with unresolved issues.",
            outputs={
                "iterations": max_iters,
                "nodes": {nid: r.to_dict() for nid, r in node_results.items()},
                "node_statuses": bb.get_node_statuses(),
                "escalation_history": escalation_history,
            },
            artifacts=all_artifacts,
            written_files=list(dict.fromkeys(all_written)),
            issues=ctx.get_state("last_verify_issues", []),
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )
    finally:
        ctx.executor_model = orig_executor_model
        if had_verify_issues:
            ctx.set_state("had_verify_issues", True)
