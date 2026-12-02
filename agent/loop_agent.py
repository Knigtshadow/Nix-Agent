"""Generator + Verifier LoopAgent & Automated Verification Hooks (stdlib only).

Implements Google ADK's LoopAgent + Auto-Verification + Stability Evaluation:
  1. `verify_outputs`: runs deterministic checks on target storage (file
     existence/non-empty, Python/JSON syntax checks, and ffprobe stream checks).
  2. `LoopAgent`: runs Generator -> Verifier/Critic in a bounded loop, feeding
     explicit failure reasons back into the next turn and recording reflections
     into `MemoryBank` on failures.
  3. `evaluate_stability`: measures single-run capability (`pass_at_k`) vs
     multi-run consistency (`pass_hat_k`).
"""
from __future__ import annotations

import json
import py_compile
from pathlib import Path
from typing import Any, Callable

from local_workers import probe_media
from memory_bank import MemoryBank, get_memory_bank


def verify_outputs(
    target_dir: str | Path,
    *,
    expected_files: list[str] | None = None,
    media_files: list[str] | None = None,
    check_syntax_fn: Callable[[dict[str, str]], str] | None = None,
) -> dict[str, Any]:
    """Run deterministic verification hooks on generated files and media."""
    root = Path(target_dir)
    issues: list[str] = []
    checked: list[str] = []

    for rel in expected_files or []:
        p = Path(rel) if Path(rel).is_absolute() else (root / rel)
        if not p.is_file():
            issues.append(f"Missing expected file: {rel}")
            continue
        if p.stat().st_size == 0:
            issues.append(f"Empty file: {rel}")
            continue
        checked.append(str(p))

        if check_syntax_fn is not None:
            res = check_syntax_fn({"path": str(p)})
            if res.startswith(("syntax error", "check_syntax error")):
                issues.append(f"Syntax check failed for {rel}: {res}")
        elif p.suffix.lower() == ".py":
            try:
                py_compile.compile(str(p), doraise=True)
            except py_compile.PyCompileError as exc:
                issues.append(f"Python syntax error in {rel}: {exc.msg}")
        elif p.suffix.lower() == ".json":
            try:
                json.loads(p.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                issues.append(f"Invalid JSON in {rel}: {exc}")

    for mrel in media_files or []:
        mp = Path(mrel) if Path(mrel).is_absolute() else (root / mrel)
        if not mp.is_file():
            issues.append(f"Missing media file: {mrel}")
            continue
        if mp.stat().st_size == 0:
            issues.append(f"Empty media file: {mrel}")
            continue
        pr = probe_media(mp)
        if pr["status"] != "success":
            issues.append(f"Media probe failed for {mrel}: {pr.get('error')}")
            continue
        checked.append(str(mp))

    if issues:
        return {
            "status": "error",
            "passed": False,
            "issues": issues,
            "checked": checked,
            "next_hint": "Fix the listed verification issues and re-run.",
        }
    return {
        "status": "success",
        "passed": True,
        "issues": [],
        "checked": checked,
        "next_hint": "All verification hooks passed.",
    }


class LoopAgent:
    """Bounded Generator -> Verifier/Critic loop with MemoryBank reflections."""

    def __init__(self, memory_bank: MemoryBank | None = None, max_iterations: int = 3) -> None:
        self.memory = memory_bank or get_memory_bank()
        self.max_iterations = max(1, int(max_iterations))

    def run(
        self,
        *,
        session_id: str,
        goal: str,
        target_dir: str | Path,
        generator_fn: Callable[[str, int, list[str]], dict[str, Any]],
        verifier_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        expected_files: list[str] | None = None,
        media_files: list[str] | None = None,
    ) -> dict[str, Any]:
        """Execute Generator -> Verifier loop until criteria pass or max_iterations."""
        history: list[dict[str, Any]] = []
        feedback: list[str] = []

        self.memory.update_working_memory(
            session_id,
            goal=goal,
            plan_steps=[
                {"title": "Generate output", "status": "in_progress"},
                {"title": "Verify with deterministic hooks", "status": "pending"},
            ],
        )

        for iteration in range(1, self.max_iterations + 1):
            gen_res = generator_fn(goal, iteration, feedback)
            if verifier_fn is not None:
                ver_res = verifier_fn(gen_res)
            else:
                ver_res = verify_outputs(
                    target_dir,
                    expected_files=expected_files,
                    media_files=media_files,
                )

            passed = bool(ver_res.get("passed", ver_res.get("status") == "success"))
            issues = list(ver_res.get("issues") or [])
            history.append({"iteration": iteration, "generator": gen_res, "verifier": ver_res})

            if passed:
                self.memory.update_working_memory(
                    session_id,
                    plan_steps=[
                        {"title": "Generate output", "status": "done"},
                        {"title": "Verify with deterministic hooks", "status": "done"},
                    ],
                    summary=f"Completed in {iteration} iteration(s).",
                )
                return {
                    "status": "success",
                    "passed": True,
                    "iterations": iteration,
                    "result": gen_res,
                    "verification": ver_res,
                    "history": history,
                }

            feedback = issues or [str(ver_res.get("error") or "Verification failed")]
            self.memory.record_reflection(
                domain="loop_agent",
                pattern=feedback[0][:120],
                root_cause="; ".join(feedback)[:300],
                fix_recipe=f"Retry with explicit verifier feedback on iteration {iteration + 1}.",
            )

        self.memory.update_working_memory(
            session_id,
            summary=f"Failed after {self.max_iterations} iteration(s): {'; '.join(feedback)[:200]}",
        )
        return {
            "status": "error",
            "passed": False,
            "iterations": self.max_iterations,
            "issues": feedback,
            "history": history,
            "next_hint": "Inspect verification issues or adjust the goal/constraints.",
        }


def evaluate_stability(run_fn: Callable[[int], bool], runs: int = 3) -> dict[str, Any]:
    """Measure pass@k (at least one pass) and pass^k (all runs pass)."""
    k = max(1, int(runs))
    outcomes = [bool(run_fn(i + 1)) for i in range(k)]
    passed_count = sum(1 for o in outcomes if o)
    return {
        "runs": k,
        "passed_count": passed_count,
        "pass_at_k": any(outcomes),
        "pass_hat_k": all(outcomes),
        "outcomes": outcomes,
    }
