"""Anthropic-Style Harness-First Runner for Nix-Agent-2 (Planner -> Generator -> Independent Evaluator).

Implements March 2026 Harness Engineering patterns on top of Nix-Agent-2's SQLite durability:
- Explicit Sprint Contracts (`sprint_contract.json`) with measurable pass/fail criteria per milestone.
- Clean Context Resets between milestones (handing off strictly via structured `progress.json` on disk
  instead of dragging bloated chat transcripts across long autonomous runs).
- Independent Evaluator gate (prevents self-grading bias; triggers targeted repair passes on failure).
"""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .durable_store import DurableInterrupt, SqliteDurableStore
from .guardrails import PolicyGuardian
from .task_director import AntiStallObserver, compress_worker_output, select_thinking_level


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    """Atomically write UTF-8 JSON to disk so Windows/Termux crashes never truncate handoff files."""
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, ensure_ascii=False, indent=2, default=str)
    tmp_path = path.parent / f".{path.name}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as fh:
            fh.write(serialized)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        os.replace(str(tmp_path), str(path))
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


@dataclass
class SprintSpec:
    sprint_id: str
    title: str
    deliverable: str
    acceptance_criteria: List[str]
    status: str = "pending"          # "pending" | "in_progress" | "passed" | "repaired" | "failed"
    attempts: int = 0
    summary: str = ""
    evaluator_feedback: List[str] = field(default_factory=list)


class HarnessRunner:
    """Planner -> Generator -> Independent Evaluator harness with disk progress handoffs & context resets."""

    def __init__(
        self,
        workspace: str | Path,
        *,
        run_id: Optional[str] = None,
        durable_store: Optional[SqliteDurableStore] = None,
    ) -> None:
        self.workspace = Path(workspace).resolve()
        self.run_id = run_id or f"harness_{uuid.uuid4().hex[:10]}"
        self.run_dir = self.workspace / "data" / "adk" / "checkpoints" / self.run_id
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.contract_path = self.run_dir / "sprint_contract.json"
        self.progress_path = self.run_dir / "progress.json"
        self.store = durable_store or SqliteDurableStore(
            self.workspace / "data" / "adk" / "checkpoints" / "durable_runs.db"
        )
        self.guardian = PolicyGuardian(self.workspace)
        self.observer = AntiStallObserver(max_iterations=24, max_identical_calls=2)

    def save_contract(self, goal: str, sprints: List[SprintSpec]) -> Path:
        payload = {
            "run_id": self.run_id,
            "goal": goal,
            "created_at": time.time(),
            "sprints": [asdict(s) for s in sprints],
        }
        _atomic_write_json(self.contract_path, payload)
        self.store.upsert_run(self.run_id, goal, str(self.workspace), "planned", payload, engine="harness")
        return self.contract_path

    def write_progress_handoff(self, goal: str, sprints: List[SprintSpec], artifacts: List[str]) -> Dict[str, Any]:
        """Write compact disk handoff used for clean context resets between sprints."""
        handoff = {
            "run_id": self.run_id,
            "goal": goal,
            "updated_at": time.time(),
            "completed_sprints": [
                {"sprint_id": s.sprint_id, "title": s.title, "status": s.status, "summary": compress_worker_output(s.summary, 300)}
                for s in sprints if s.status in ("passed", "repaired")
            ],
            "remaining_sprints": [
                {"sprint_id": s.sprint_id, "title": s.title, "deliverable": s.deliverable}
                for s in sprints if s.status not in ("passed", "repaired")
            ],
            "artifacts": list(dict.fromkeys(artifacts)),
        }
        _atomic_write_json(self.progress_path, handoff)
        return handoff

    def run_sprints(
        self,
        goal: str,
        sprints: List[SprintSpec],
        generator_fn: Callable[[SprintSpec, Dict[str, Any]], Dict[str, Any]],
        evaluator_fn: Callable[[SprintSpec, Dict[str, Any]], Dict[str, Any]],
        *,
        max_repairs_per_sprint: int = 2,
    ) -> Dict[str, Any]:
        """
        Execute each sprint with:
          1. Clean context reset (reads ONLY compact `progress.json` handoff, zero prior chat bloat)
          2. SQLite durable step checkpointing (crash-resumable)
          3. Independent Evaluator verification + targeted repair loop
        """
        self.save_contract(goal, sprints)
        artifacts: List[str] = []
        handoff = self.write_progress_handoff(goal, sprints, artifacts)
        max_attempts = max(0, int(max_repairs_per_sprint)) + 1

        for sprint in sprints:
            sprint.status = "in_progress"
            # Check SQLite durability first (skip already-passed sprint on crash resume)
            step_key = f"sprint:{sprint.sprint_id}"
            existing = self.store.get_step(self.run_id, step_key)
            if existing and existing.status == "completed":
                sprint.status = "passed"
                sprint.summary = str(existing.output.get("summary") or "Restored from durable checkpoint.")
                artifacts.extend(existing.output.get("artifacts") or [])
                handoff = self.write_progress_handoff(goal, sprints, artifacts)
                continue

            passed = False
            last_gen: Dict[str, Any] = {}
            for attempt in range(max_attempts):
                sprint.attempts = attempt + 1
                ok_obs, obs_msg = self.observer.record_action(sprint.sprint_id, f"attempt_{attempt}_{len(sprint.evaluator_feedback)}")
                if not ok_obs:
                    sprint.evaluator_feedback.append(obs_msg)
                    break

                # Fresh context handoff passed to Generator (clean context reset!)
                fresh_ctx = {
                    "run_id": self.run_id,
                    "thinking_level": select_thinking_level(goal, is_repair_pass=(attempt > 0)),
                    "progress_handoff": handoff,
                    "prior_evaluator_feedback": list(sprint.evaluator_feedback),
                }
                try:
                    raw_gen = generator_fn(sprint, fresh_ctx)
                    last_gen = raw_gen if isinstance(raw_gen, dict) else {"output": raw_gen}
                    raw_eval = evaluator_fn(sprint, last_gen)
                    eval_res = raw_eval if isinstance(raw_eval, dict) else {"ok": bool(raw_eval)}
                except DurableInterrupt:
                    handoff = self.write_progress_handoff(goal, sprints, artifacts)
                    self.store.upsert_run(
                        self.run_id,
                        goal,
                        str(self.workspace),
                        "interrupted",
                        {"run_id": self.run_id, "sprints": [asdict(s) for s in sprints], "artifacts": list(dict.fromkeys(artifacts))},
                        engine="harness",
                    )
                    raise
                except Exception as exc:
                    sprint.evaluator_feedback.append(f"Attempt {attempt + 1} error: {exc}")
                    continue

                if eval_res.get("ok"):
                    passed = True
                    sprint.status = "repaired" if attempt > 0 else "passed"
                    sprint.summary = str(last_gen.get("summary") or eval_res.get("summary") or "Sprint passed evaluator.")
                    new_arts = [str(a) for a in (last_gen.get("artifacts") or [])]
                    artifacts.extend(new_arts)
                    self.store.run_durable_step(
                        self.run_id,
                        step_key,
                        lambda lg=last_gen, sp=sprint, na=new_arts: {"summary": sp.summary, "artifacts": na, "output": lg},
                        force_rerun=True,
                    )
                    break
                fb = str(eval_res.get("feedback") or eval_res.get("issues") or "Evaluator rejected output.")
                sprint.evaluator_feedback.append(fb)

            if not passed:
                sprint.status = "failed"
            handoff = self.write_progress_handoff(goal, sprints, artifacts)

        all_ok = all(s.status in ("passed", "repaired") for s in sprints)
        final_status = "completed" if all_ok else "failed"
        final_state = {
            "run_id": self.run_id,
            "ok": all_ok,
            "status": final_status,
            "sprints": [asdict(s) for s in sprints],
            "artifacts": list(dict.fromkeys(artifacts)),
            "progress_file": str(self.progress_path),
        }
        self.store.upsert_run(self.run_id, goal, str(self.workspace), final_status, final_state, engine="harness")
        return final_state
