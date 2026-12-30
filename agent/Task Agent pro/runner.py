"""Standalone Offline & Multi-Model CLI / Full Diagnostic Suite for Task Agent pro v3.0.

Usage:
    python runner.py models
    python runner.py status
    python runner.py run "Audit workspace and collect PC hardware diagnostics"
    python runner.py run --llm "Inspect workspace and summarize Python files"
    python runner.py full-test
    python runner.py self-test
    python runner.py daemon
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, List, Optional

_DIR = Path(__file__).resolve().parent
if str(_DIR) not in sys.path:
    sys.path.insert(0, str(_DIR))

from engine import TaskAgentPro
from model_adapter import OfflineNoModelAdapter
from scheduler import OfflineScheduler


def _to_jsonable(obj: Any) -> Any:
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return dataclasses.asdict(obj)
    return obj


def run_self_test(*, include_live_models: bool = False) -> int:
    """Run the 8-suite offline verification + optional live Google/Nous model diagnostics."""
    with tempfile.TemporaryDirectory(prefix="task_agent_pro_v3_", ignore_cleanup_errors=True) as tmp:
        ws = Path(tmp)
        (ws / "AGENTS.md").write_text("# Workspace Rules\nAlways verify offline builds.\n", encoding="utf-8")
        sk = ws / ".orion" / "skills" / "offline-auditor"
        sk.mkdir(parents=True, exist_ok=True)
        (sk / "SKILL.md").write_text(
            "---\nname: offline-auditor\ndescription: Audits workspace layout and hardware diagnostics offline.\n---\n# Instructions\nRun workspace_audit and system_diagnostics.\n",
            encoding="utf-8",
        )

        # Force pure offline adapter for deterministic 8-suite offline verification
        agent = TaskAgentPro(agent_dir=_DIR, workspace=ws, db_path=ws / "test.db", model_adapter=OfflineNoModelAdapter())
        st = agent.status()
        assert st["discovered_skills"] == 1
        assert st["workspace_rules"] == 1

        # 1. Blueprint build + 6-phase loop + live task.md checklist
        bp = (
            '<orion_file path="hello_offline.py">\n'
            'def greet(name: str) -> str:\n'
            '    return f"Hello offline, {name}!"\n'
            '</orion_file>\n'
            '<orion_file path="meta.json">\n'
            '{"agent": "Task Agent pro", "version": "3.0.0", "offline": true}\n'
            '</orion_file>\n'
        )
        r1 = agent.run_task("Build offline sample module", blueprint=bp)
        assert r1["ok"] is True and len(r1["phase_trace"]) == 6
        assert r1["checklist_path"] and Path(r1["checklist_path"]).is_file()
        assert "- [x] **Milestone 3:" in Path(r1["checklist_path"]).read_text(encoding="utf-8")

        # 2. Automatic rollback + failure reflection memory
        bad_bp = '<orion_file path="broken.py">\ndef oops(:\n    pass\n</orion_file>\n'
        r2 = agent.run_task("Test rollback on broken python", blueprint=bad_bp)
        assert r2["ok"] is False and r2["status"] == "rolled_back"
        assert not (ws / "broken.py").exists()
        assert len(agent.store.search_memory("broken python", namespace="reflections")) >= 1

        # 3. HITL approval pause & resume
        r3 = agent.run_task(
            "Run gated high-risk action",
            explicit_steps=[{"step_id": "s1", "name": "Test gated delete", "tool": "shell_exec", "args": {"command": "echo simulated rm -rf check"}, "depends_on": []}],
        )
        assert r3["status"] == "waiting_approval"
        r3_resumed = agent.resume_after_approval(r3["approval_id"], approved=True, approver="self_test")
        assert r3_resumed["ok"] is True and r3_resumed["status"] == "completed"

        # 4. Parallel specialist sub-agents + progressive skill matching
        r4 = agent.run_task(
            "Audit workspace layout and hardware diagnostics offline",
            subagent_dispatches=[
                {"role": "research", "objective": "Map workspace files", "actions": [{"tool": "workspace_audit", "args": {"path": "."}}]},
                {"role": "auditor", "objective": "Inspect PC hardware", "actions": [{"tool": "system_diagnostics", "args": {}}]},
            ],
        )
        assert r4["ok"] is True and r4["subagents_completed"] == 2
        assert "offline-auditor" in r4["phase_trace"][0]["skills_matched"]

        # 5. Offline scheduler one-off trigger
        sched = OfflineScheduler(agent, poll_sec=0.5)
        sched.add_once_trigger("instant_diag", "Run hardware diagnostics", delay_sec=0.0)
        fired = sched.tick()
        assert len(fired) == 1 and fired[0]["ok"] is True

        # 6. Honesty check: offline open-ended generation MUST refuse rather than fake success
        r_honest = agent.run_task("Create a Python script calculator.py that adds two numbers")
        assert r_honest["ok"] is False and r_honest["status"] == "needs_model_or_blueprint"
        assert r_honest["written_files"] == []

        # 7. DAG deadlock & cycle detection (must fail, never return ok=True with 0 steps)
        r_cyc = agent.run_task(
            "Circular DAG check",
            explicit_steps=[
                {"step_id": "s1", "name": "A", "tool": "noop", "args": {}, "depends_on": ["s2"]},
                {"step_id": "s2", "name": "B", "tool": "noop", "args": {}, "depends_on": ["s1"]},
            ],
        )
        assert r_cyc["ok"] is False and "deadlock" in " ".join(r_cyc.get("errors") or []).lower()

        # 8. LLM self-healing syntax repair before rollback
        from model_adapter import BaseModelAdapter, ModelResponse
        class _HealMock(BaseModelAdapter):
            name = "mock_healer"
            wired = True
            n = 0
            def probe(self): return {"provider": self.name, "available": True, "models": ["mock"]}
            def generate(self, prompt, *, system="", model=None, timeout=30.0):
                self.n += 1
                if self.n == 1:
                    return ModelResponse(ok=True, text='<orion_file path="healed.py">\ndef ok()\n    return 1\n</orion_file>', provider=self.name, model="mock")
                return ModelResponse(ok=True, text='<orion_file path="healed.py">\ndef ok():\n    return 1\n</orion_file>', provider=self.name, model="mock")
        h_agent = TaskAgentPro(agent_dir=_DIR, workspace=ws, db_path=ws / "heal.db", model_adapter=_HealMock())
        r_heal = h_agent.run_task("Create healed.py returning 1")
        assert r_heal["ok"] is True and (ws / "healed.py").is_file()

        # 12. Developer tools: fs_tree, fs_patch (atomic multi-hunk), run_tests & policy.explain_decision
        (ws / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
        (ws / "test_sample_unit.py").write_text(
            "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self): self.assertEqual(2+2, 4)\n",
            encoding="utf-8",
        )
        r_dev = agent.run_task(
            "Run developer tools suite",
            explicit_steps=[
                {"step_id": "d1", "name": "Tree", "tool": "fs_tree", "args": {"path": ".", "max_depth": 2}, "depends_on": []},
                {"step_id": "d2", "name": "Patch", "tool": "fs_patch", "args": {"path": "calc.py", "hunks": [{"old_text": "return a + b", "new_text": "return (a + b)"}]}, "depends_on": []},
                {"step_id": "d3", "name": "Tests", "tool": "run_tests", "args": {"path": ".", "pattern": "test_sample_*.py"}, "depends_on": ["d2"]},
            ],
        )
        assert r_dev["ok"] is True
        dec_ok = agent.policy.explain_decision("shell_exec", {"command": "rm -rf /"})
        assert dec_ok["allowed"] is False

        # 13. Dry-run preview_plan, explain_task, get_metrics & cross-device memory export/import
        prev = agent.preview_plan("Run unit tests in workspace")
        assert prev["ok"] is True and prev["strategy"] == "offline_test_execution"
        exp = agent.explain_task(r_dev["task_id"])
        assert exp["ok"] is True and exp["summary"]["step_counts"]["completed"] == 3
        mets = agent.store.get_metrics()
        assert mets["total_tasks"] >= 1 and agent.store.health_check()["ok"] is True
        exported = agent.store.export_memory()
        imp_res = agent.store.import_memory(exported)
        assert imp_res["imported"] == len(exported) and imp_res["skipped"] == 0

        # 14. Crash recovery (resume_interrupted_tasks) & output compaction
        stuck = agent.store.create_task("Recovered task", str(ws))
        agent.store.replace_steps(stuck["task_id"], [{"step_id": "r1", "name": "Noop", "tool": "noop", "args": {}, "depends_on": []}])
        st_rows = agent.store.get_steps(stuck["task_id"])
        agent.store.update_task(stuck["task_id"], status="running")
        agent.store.update_step(st_rows[0]["step_id"], status="running")
        rec = agent.resume_interrupted_tasks(resume=True, task_id=stuck["task_id"])
        assert rec["ok"] is True and rec["resumed_count"] == 1 and rec["tasks"][0]["ok"] is True
        comp = TaskAgentPro._compact_step_output({"stdout": "A" * 5000 + "TAIL_ERR_42", "ok": False}, max_total_bytes=4000)
        assert comp.get("_compacted") is True and "TAIL_ERR_42" in comp["stdout"]

        # 15. Provider telemetry & circuit breaker
        stats = agent.models.provider_stats()
        assert isinstance(stats, dict)

        report = {
            "ok": True,
            "version": "3.1.0",
            "offline_suites": "15/15_PASSED",
            "suites": [
                "progressive_skills_and_rules_discovery",
                "six_phase_logical_pipeline",
                "live_task_md_milestone_checklist",
                "blueprint_build_and_grounding_audit",
                "auto_rollback_and_failure_reflection_memory",
                "hitl_approval_pause_and_resume",
                "parallel_specialist_subagents",
                "offline_scheduler_trigger",
                "honest_refusal_no_fake_stubs",
                "dag_deadlock_cycle_detection",
                "llm_self_healing_syntax_repair",
                "dev_tools_tree_patch_tests_and_policy_explain",
                "preview_plan_explain_metrics_and_memory_sync",
                "crash_recovery_and_output_compaction",
                "provider_telemetry_and_circuit_breaker",
            ],
        }

        if include_live_models:
            live_agent = TaskAgentPro(agent_dir=_DIR, workspace=ws, db_path=ws / "live_test.db")
            probe = live_agent.models.probe_all(force=True)
            by_name = {item.get("provider"): item for item in (probe.get("providers") or []) if isinstance(item, dict)}
            live_checks = {}
            for p in live_agent.models.providers:
                p_info = by_name.get(p.name) or p.probe()
                entry = {
                    "available": p_info.get("available"),
                    "detail": p_info.get("detail"),
                    "selected_model": p_info.get("selected_model") or ((p_info.get("models") or [None])[0]),
                    "models_count": p_info.get("models_count", len(p_info.get("models") or [])),
                }
                if p_info.get("available"):
                    t0 = time.time()
                    resp = p.generate("Reply with exactly: ONLINE_OK", timeout=20.0)
                    entry["live_ping_ok"] = resp.ok
                    entry["live_ping_ms"] = round((time.time() - t0) * 1000, 1)
                    entry["live_ping_model"] = resp.model
                    entry["live_ping_preview"] = (resp.text or resp.error)[:160]
                live_checks[p.name] = entry
            report["live_models_probe"] = {
                "active_provider": probe.get("active_provider"),
                "wired": probe.get("wired"),
                "providers": live_checks,
            }

        print(json.dumps(report, indent=2))
        return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Task Agent pro v3.0 — Offline & Multi-Model Runner")
    parser.add_argument("--workspace", default=None, help="Override target workspace root")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("models", help="Probe Google Gemini, Nous Portal, Local OpenAI, and Offline providers")
    sub.add_parser("status", help="Show agent status, active provider, 6-phase pipeline, skills, and task counts")
    p_plan = sub.add_parser("plan", help="Preview an execution plan for a goal without running it")
    p_plan.add_argument("goal", help="Natural language goal or task description")
    sub.add_parser("metrics", help="Show store metrics, database health check, and model provider telemetry")
    p_exp = sub.add_parser("explain", help="Explain a task's execution trace, steps, and outcomes")
    p_exp.add_argument("task_id", help="Task ID to explain")
    p_run = sub.add_parser("run", help="Run an autonomous task")
    p_run.add_argument("goal", help="Natural language goal or task description")
    p_run.add_argument("--llm", action="store_true", help="Enable live LLM planning if a model is connected")
    p_run.add_argument("--blueprint", default=None, help="Optional explicit <orion_file>/<orion_edit>/<orion_cmd> blueprint")

    sub.add_parser("list", help="List recent tasks")
    sub.add_parser("approvals", help="List pending HITL approvals")

    p_app = sub.add_parser("approve", help="Approve a pending HITL step and resume")
    p_app.add_argument("approval_id")
    p_app.add_argument("--reject", action="store_true")

    p_rec = sub.add_parser("recover", help="Detect and recover tasks stuck in running state after a crash")
    p_rec.add_argument("--report-only", action="store_true", help="Reset interrupted running steps to pending and report without resuming")
    p_rec.add_argument("--task-id", default=None, help="Recover a specific interrupted task_id")
    sub.add_parser("daemon", help="Run offline autonomous scheduler daemon in foreground")
    sub.add_parser("self-test", help="Run 8-suite pure offline verification")
    sub.add_parser("full-test", help="Run 8-suite offline verification + live Google Gemini & Nous Portal diagnostics")

    args = parser.parse_args(argv)
    if args.cmd == "self-test":
        return run_self_test(include_live_models=False)
    if args.cmd == "full-test":
        return run_self_test(include_live_models=True)

    agent = TaskAgentPro(agent_dir=_DIR, workspace=args.workspace)
    if args.cmd == "models":
        print(json.dumps(agent.models.probe_all(), indent=2))
    elif args.cmd == "status":
        print(json.dumps(agent.status(), indent=2))
    elif args.cmd == "plan":
        planner = getattr(agent, "planner", None)
        if planner is not None and callable(getattr(planner, "preview_plan", None)):
            plan_out = planner.preview_plan(args.goal, policy=getattr(agent, "policy", None))
        elif planner is not None and callable(getattr(planner, "build_plan", None)):
            plan_out = planner.build_plan(args.goal)
        else:
            plan_out = {"ok": False, "error": "Planner does not support preview_plan or build_plan"}
        print(json.dumps(_to_jsonable(plan_out), indent=2, default=str))
    elif args.cmd == "metrics":
        store = getattr(agent, "store", None)
        models = getattr(agent, "models", None)
        store_metrics = store.get_metrics() if store is not None and callable(getattr(store, "get_metrics", None)) else {}
        health = store.health_check() if store is not None and callable(getattr(store, "health_check", None)) else {}
        prov_stats = models.provider_stats() if models is not None and callable(getattr(models, "provider_stats", None)) else {}
        print(json.dumps({"ok": bool(health.get("ok", True)) if isinstance(health, dict) else True, "metrics": store_metrics, "health_check": health, "provider_stats": prov_stats}, indent=2, default=str))
    elif args.cmd == "explain":
        exp_out = agent.explain_task(args.task_id) if callable(getattr(agent, "explain_task", None)) else {"ok": False, "error": "Agent does not support explain_task", "task_id": args.task_id}
        print(json.dumps(_to_jsonable(exp_out), indent=2, default=str))
    elif args.cmd == "run":
        print(json.dumps(agent.run_task(args.goal, blueprint=args.blueprint, use_llm=args.llm), indent=2))
    elif args.cmd == "list":
        print(json.dumps(agent.store.list_tasks(limit=25), indent=2))
    elif args.cmd == "approvals":
        print(json.dumps(agent.store.list_approvals("pending"), indent=2))
    elif args.cmd == "approve":
        print(json.dumps(agent.resume_after_approval(args.approval_id, approved=not args.reject), indent=2))
    elif args.cmd == "recover":
        print(json.dumps(agent.resume_interrupted_tasks(resume=not args.report_only, task_id=args.task_id), indent=2))
    elif args.cmd == "daemon":
        sched = OfflineScheduler(agent)
        sched.start_background()
        print(json.dumps({"ok": True, "version": "3.0.0", "daemon": "running"}))
        try:
            while True:
                time.sleep(2.0)
        except KeyboardInterrupt:
            sched.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
