"""Deterministic ADK Workflow Agents: SequentialAgent, ParallelAgent, LoopAgent."""

from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .base import AgentContext, AgentResult, BaseAgent


class SequentialAgent(BaseAgent):
    """Runs child agents in strict order, stopping on fatal error if stop_on_error=True."""

    def __init__(
        self,
        agents: List[BaseAgent],
        name: str = "SequentialAgent",
        stop_on_error: bool = True,
        checkpoint: bool = False,
    ) -> None:
        super().__init__(name=name, model_tier="orchestrator")
        self.agents = list(agents)
        self.stop_on_error = stop_on_error
        self.checkpoint = checkpoint

    def execute(self, ctx: AgentContext) -> AgentResult:
        results: List[AgentResult] = []
        written: List[str] = []
        artifacts: List[Dict[str, Any]] = []
        issues: List[str] = []

        for ag in self.agents:
            if not ctx.wait_if_paused() or ctx.is_cancelled():
                return AgentResult(
                    ok=False,
                    agent=self.name,
                    summary=f"Cancelled before stage {ag.name}.",
                    outputs={"stages": [r.to_dict() for r in results]},
                    artifacts=artifacts,
                    written_files=list(dict.fromkeys(written)),
                    issues=issues + ["Task cancelled"],
                )

            res = ag.run(ctx)
            results.append(res)
            written.extend(res.written_files)
            artifacts.extend(res.artifacts)
            issues.extend(res.issues)
            if self.checkpoint:
                ctx.save_checkpoint()
            if not res.ok and self.stop_on_error:
                return AgentResult(
                    ok=False,
                    agent=self.name,
                    summary=f"Stopped at {ag.name}: {res.summary}",
                    outputs={"stages": [r.to_dict() for r in results]},
                    artifacts=artifacts,
                    written_files=list(dict.fromkeys(written)),
                    issues=issues,
                )

        ok = all(r.ok for r in results)
        return AgentResult(
            ok=ok,
            agent=self.name,
            summary=f"Completed {len(results)} sequential stage(s).",
            outputs={"stages": [r.to_dict() for r in results]},
            artifacts=artifacts,
            written_files=list(dict.fromkeys(written)),
            issues=issues,
        )


class ParallelAgent(BaseAgent):
    """Thread-safe fan-out agent that executes independent subagents concurrently and tracks per-branch status."""

    def __init__(
        self,
        agents: List[BaseAgent],
        name: str = "ParallelAgent",
        max_workers: int = 4,
    ) -> None:
        super().__init__(name=name, model_tier="executor")
        self.agents = list(agents)
        self.max_workers = max(1, min(max_workers, max(1, len(agents))))
        self._branch_lock = threading.RLock()

    def execute_subset(
        self,
        ctx: AgentContext,
        only_names: Optional[Set[str]] = None,
        cached_results: Optional[Dict[str, AgentResult]] = None,
    ) -> AgentResult:
        """Execute all branches or only a targeted subset of failed branches, merging cached successes."""
        if not self.agents:
            return AgentResult(ok=True, agent=self.name, summary="No parallel subagents scheduled.")

        if not ctx.wait_if_paused() or ctx.is_cancelled():
            return AgentResult(
                ok=False,
                agent=self.name,
                summary=f"{self.name} cancelled before branch dispatch.",
                issues=["Task cancelled"],
            )

        cached = dict(cached_results or {})
        to_run: List[BaseAgent] = []
        branch_results: Dict[str, AgentResult] = {}
        branch_status: Dict[str, Dict[str, Any]] = {}

        for ag in self.agents:
            if only_names is not None and ag.name not in only_names and ag.name in cached:
                prev = cached[ag.name]
                branch_results[ag.name] = prev
                branch_status[ag.name] = {
                    "status": "done" if prev.ok else "failed",
                    "ok": prev.ok,
                    "reused": True,
                    "issues": list(prev.issues),
                    "elapsed_sec": prev.elapsed_sec,
                }
            else:
                to_run.append(ag)
                branch_status[ag.name] = {
                    "status": "running",
                    "ok": False,
                    "reused": False,
                    "issues": [],
                    "elapsed_sec": 0.0,
                }

        ctx.set_state("branch_status", {k: dict(v) for k, v in branch_status.items()})

        def _run_branch(ag: BaseAgent) -> Tuple[str, AgentResult]:
            if not ctx.wait_if_paused() or ctx.is_cancelled():
                res = AgentResult(
                    ok=False,
                    agent=ag.name,
                    summary=f"{ag.name} cancelled.",
                    issues=["Task cancelled"],
                )
                return (ag.name, res)
            res = ag.run(ctx)
            return (ag.name, res)

        if to_run:
            workers = max(1, min(self.max_workers, len(to_run)))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futs = {pool.submit(_run_branch, ag): ag for ag in to_run}
                for fut in as_completed(futs):
                    bname, res = fut.result()
                    with self._branch_lock:
                        branch_results[bname] = res
                        st_lbl = "cancelled" if ("Task cancelled" in res.issues) else ("done" if res.ok else "failed")
                        branch_status[bname] = {
                            "status": st_lbl,
                            "ok": res.ok,
                            "reused": False,
                            "issues": list(res.issues),
                            "elapsed_sec": res.elapsed_sec,
                        }
                        ctx.set_state("branch_status", {k: dict(v) for k, v in branch_status.items()})

        # Preserve deterministic ordering matching self.agents
        ordered_results: List[AgentResult] = [branch_results[ag.name] for ag in self.agents if ag.name in branch_results]
        written: List[str] = []
        artifacts: List[Dict[str, Any]] = []
        issues: List[str] = []
        for r in ordered_results:
            written.extend(r.written_files)
            artifacts.extend(r.artifacts)
            if not r.ok:
                issues.extend(r.issues or [r.summary])

        ok = all(r.ok for r in ordered_results)
        return AgentResult(
            ok=ok,
            agent=self.name,
            summary=f"Executed {len(ordered_results)} parallel subagent(s) ({sum(1 for r in ordered_results if r.ok)}/{len(ordered_results)} ok).",
            outputs={
                "branches": [r.to_dict() for r in ordered_results],
                "branch_status": branch_status,
                "_branch_results": branch_results,
            },
            artifacts=artifacts,
            written_files=list(dict.fromkeys(written)),
            issues=list(dict.fromkeys(issues)),
        )

    def execute(self, ctx: AgentContext) -> AgentResult:
        return self.execute_subset(ctx)


class LoopAgent(BaseAgent):
    """Self-healing loop: worker -> verifier + critic, with partial-branch retry, escalation, and stagnation breaker."""

    def __init__(
        self,
        worker: BaseAgent,
        verifier: Optional[Callable[[AgentContext, AgentResult], List[str]]] = None,
        max_iterations: int = 3,
        name: str = "LoopAgent",
        critic: Optional[BaseAgent] = None,
        stagnation_limit: int = 2,
    ) -> None:
        super().__init__(name=name, model_tier="orchestrator")
        self.worker = worker
        self.verifier = verifier
        self.critic = critic
        self.max_iterations = max(1, int(max_iterations))
        self.stagnation_limit = max(2, int(stagnation_limit))

    @staticmethod
    def _escalation_for(iteration: int, ctx: AgentContext) -> Tuple[str, str]:
        if iteration <= 1:
            return ("Medium", ctx.executor_model)
        if iteration == 2:
            return ("High", ctx.executor_model)
        return ("High", ctx.orchestrator_model)

    def execute(self, ctx: AgentContext) -> AgentResult:
        last_res = AgentResult(ok=False, agent=self.name, summary="Loop did not run.")
        all_written: List[str] = []
        all_artifacts: List[Dict[str, Any]] = []
        orig_executor_model = ctx.executor_model
        escalation_history: List[Dict[str, Any]] = []
        succeeded_branches: Dict[str, AgentResult] = {}
        retry_branch_names: Optional[Set[str]] = None
        prev_issue_sig: Optional[Tuple[str, ...]] = None
        stagnant_streak = 0

        try:
            for iteration in range(1, self.max_iterations + 1):
                if not ctx.wait_if_paused() or ctx.is_cancelled():
                    return AgentResult(
                        ok=False,
                        agent=self.name,
                        summary=f"Loop cancelled at iteration {iteration}.",
                        outputs={"iterations": iteration, "escalation_history": escalation_history},
                        artifacts=all_artifacts,
                        written_files=list(dict.fromkeys(all_written)),
                        issues=["Task cancelled"],
                    )

                iter_effort, iter_model = self._escalation_for(iteration, ctx)
                ctx.executor_model = iter_model
                ctx.set_state("loop_iteration", iteration)
                ctx.set_state("effort", iter_effort)
                escalation_history.append({
                    "iteration": iteration,
                    "effort": iter_effort,
                    "model": iter_model,
                    "retry_branches": sorted(retry_branch_names) if retry_branch_names is not None else "all",
                })
                ctx.set_state("escalation_history", list(escalation_history))
                ctx.emit(
                    "verify",
                    self.name,
                    f"Iteration {iteration}/{self.max_iterations} (effort={iter_effort}, model={iter_model})",
                    {"iteration": iteration, "effort": iter_effort, "model": iter_model},
                )

                # Partial-branch retry when worker is ParallelAgent
                if isinstance(self.worker, ParallelAgent) and retry_branch_names is not None:
                    last_res = self.worker.execute_subset(
                        ctx,
                        only_names=retry_branch_names,
                        cached_results=succeeded_branches,
                    )
                else:
                    last_res = self.worker.run(ctx)

                # Track per-branch successes for partial retries
                raw_branches = last_res.outputs.pop("_branch_results", None)
                if isinstance(raw_branches, dict):
                    for bname, bres in raw_branches.items():
                        if isinstance(bres, AgentResult) and bres.ok:
                            succeeded_branches[bname] = bres

                all_written.extend(last_res.written_files)
                all_artifacts.extend(last_res.artifacts)

                verify_issues = list(last_res.issues)
                if self.verifier:
                    try:
                        extra = self.verifier(ctx, last_res) or []
                        verify_issues.extend(extra)
                    except Exception as exc:
                        verify_issues.append(f"Verifier exception: {exc}")

                # Run CriticSubagent INSIDE the verification loop so defects trigger self-healing
                critic_res: Optional[AgentResult] = None
                if self.critic is not None and not ctx.is_cancelled():
                    critic_res = self.critic.run(ctx)
                    if not critic_res.ok or critic_res.issues:
                        verify_issues.extend(critic_res.issues or [critic_res.summary])

                verify_issues = list(dict.fromkeys(i for i in verify_issues if i))
                ctx.set_state("last_verify_issues", verify_issues)
                if verify_issues:
                    ctx.set_state("had_verify_issues", True)
                    ctx.set_state("healed_from_issues", list(verify_issues))

                if last_res.ok and not verify_issues:
                    ctx.emit("verify", self.name, f"Verification passed on iteration {iteration}.")
                    return AgentResult(
                        ok=True,
                        agent=self.name,
                        summary=f"Verified PASS in {iteration} iteration(s).",
                        outputs={
                            "iterations": iteration,
                            "last_output": last_res.to_dict(),
                            "escalation_history": escalation_history,
                            "critic": critic_res.to_dict() if critic_res else None,
                        },
                        artifacts=all_artifacts,
                        written_files=list(dict.fromkeys(all_written)),
                        issues=[],
                    )

                # Stagnation detection: halt early if identical issues repeat consecutively
                issue_sig = tuple(sorted(verify_issues))
                if issue_sig and issue_sig == prev_issue_sig:
                    stagnant_streak += 1
                else:
                    prev_issue_sig = issue_sig
                    stagnant_streak = 1

                if stagnant_streak >= self.stagnation_limit:
                    ctx.emit(
                        "verify",
                        self.name,
                        f"Stagnation detected on iteration {iteration} ({len(verify_issues)} repeated issue(s)); stopping early.",
                        {"issues": verify_issues, "stagnant_streak": stagnant_streak},
                    )
                    return AgentResult(
                        ok=False,
                        agent=self.name,
                        summary=f"Stopped early due to stagnation after {iteration} iteration(s).",
                        outputs={
                            "iterations": iteration,
                            "stagnated": True,
                            "last_output": last_res.to_dict(),
                            "escalation_history": escalation_history,
                        },
                        artifacts=all_artifacts,
                        written_files=list(dict.fromkeys(all_written)),
                        issues=verify_issues,
                    )

                # Compute partial-branch retry set for ParallelAgent
                if isinstance(self.worker, ParallelAgent) and isinstance(raw_branches, dict):
                    failed_names = {
                        bname for bname, bres in raw_branches.items()
                        if isinstance(bres, AgentResult) and not bres.ok
                    }
                    # Also attribute verifier/critic file issues to the owning branch
                    if not failed_names and verify_issues:
                        for bname, bres in raw_branches.items():
                            if not isinstance(bres, AgentResult):
                                continue
                            for fpath in bres.written_files:
                                fname = os.path.basename(fpath)
                                if any(fpath in iss or (fname and fname in iss) for iss in verify_issues):
                                    failed_names.add(bname)
                                    succeeded_branches.pop(bname, None)
                    retry_branch_names = failed_names if failed_names else {ag.name for ag in self.worker.agents}
                    for fn in retry_branch_names:
                        succeeded_branches.pop(fn, None)
                else:
                    retry_branch_names = None

                ctx.emit(
                    "verify",
                    self.name,
                    f"Iteration {iteration} reported {len(verify_issues)} issue(s); self-healing...",
                    {"issues": verify_issues, "retry_branches": sorted(retry_branch_names) if retry_branch_names else "all"},
                )

            return AgentResult(
                ok=False,
                agent=self.name,
                summary=f"Reached max iterations ({self.max_iterations}) with unresolved issues.",
                outputs={
                    "iterations": self.max_iterations,
                    "last_output": last_res.to_dict(),
                    "escalation_history": escalation_history,
                },
                artifacts=all_artifacts,
                written_files=list(dict.fromkeys(all_written)),
                issues=ctx.get_state("last_verify_issues", last_res.issues),
            )
        finally:
            ctx.executor_model = orig_executor_model
