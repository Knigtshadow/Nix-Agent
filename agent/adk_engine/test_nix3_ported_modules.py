"""Unit tests for the hardened Nix Agent 3 modules ported into Nix-Agent-2."""
from __future__ import annotations

import sys
import tempfile
import threading
import unittest
from pathlib import Path

_ROOT = str(Path(__file__).resolve().parents[2])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from agent.adk_engine.intent_analyzer import analyze_intent, heuristic_intent
from agent.adk_engine.creative_qa_gate import check_plan, get_baseline, run_qa_loop
from agent.adk_engine.hardened_policy_ext import (
    HardenedPolicyError,
    check_command_strict,
    constant_time_token_match,
    detect_gpu_encoder,
    is_localhost_origin,
    is_windows_or_posix_abs,
)
from agent.adk_engine.draft_skills_guard import DraftSkillsManager
from agent.adk_engine.hardened_dag import DagStep, ParallelDagRunner, ThreadSafeRunContext


class TestPortedModules(unittest.TestCase):
    def test_intent_assumptions_and_ektifa_detection(self):
        res = heuristic_intent("make an ektifa reel about gold trading")
        self.assertEqual(res["domain"], "creative")
        self.assertEqual(res["brand"], "ektifa")
        self.assertEqual(res["format"], "reel")
        self.assertTrue(len(res["assumptions"]) >= 1)

    def test_qa_gate_ektifa_zero_green_and_logo_zone(self):
        plan = {
            "meta": {"format": "reel", "style": "hype", "duration": 6.0, "brand": "ektifa"},
            "baseline": get_baseline("ektifa"),
            "shots": [
                {
                    "n": 1, "start": 0.0, "end": 6.0, "beat": "hook",
                    "overlays": [
                        {"id": "t1", "kind": "text", "text": "HOOK", "x": 50, "y": 80, "w": 400, "h": 120, "color": "#00FF00"},
                        {"id": "g1", "kind": "graphic", "text": "arrow", "x": 50, "y": 260, "w": 150, "h": 150},
                    ],
                }
            ],
        }
        passed, remaining, log = run_qa_loop(plan, preset="ektifa")
        self.assertTrue(passed, f"Remaining QA issues: {remaining}")
        self.assertTrue(any("Ektifa Gold" in entry for entry in log))
        self.assertEqual(plan["shots"][0]["overlays"][0]["color"], "#F2B90F")

    def test_policy_blocks_flag_prefix_and_windows_paths(self):
        ws = Path("/tmp/fake_ws")
        for bad in [
            ["python3", "-u", "-c", "import os"],
            ["python.exe", "-B", "-c", "print(1)"],
            ["node", "--no-warnings", "-e", "process.exit(1)"],
            ["git", "-C", "/etc", "status"],
            ["python3", "C:\\Windows\\System32\\evil.py"],
            ["python3", "\\\\server\\share\\evil.py"],
        ]:
            with self.assertRaises(HardenedPolicyError, msg=f"Should block {bad}"):
                check_command_strict(bad, ws)
        self.assertEqual(check_command_strict(["python3", "-m", "unittest"], ws), "allow")
        self.assertTrue(is_windows_or_posix_abs("D:\\AI projects\\Nix-Agent-2"))
        self.assertTrue(constant_time_token_match("secret123", "secret123"))
        self.assertFalse(constant_time_token_match("secret123", "wrong"))
        self.assertTrue(is_localhost_origin("http://127.0.0.1:8081"))
        self.assertFalse(is_localhost_origin("https://evil.example.com"))
        enc = detect_gpu_encoder()
        self.assertIn("encoder", enc)

    def test_draft_skills_isolation_and_promotion(self):
        with tempfile.TemporaryDirectory() as td:
            mgr = DraftSkillsManager(td)
            rec = mgr.save_draft("ektifa-gold-hook", "Gold trading hook rules", ["ektifa", "reel"], "# Rules\n- Hook in 2s")
            self.assertEqual(rec.status, "draft")
            self.assertEqual(mgr.match("ektifa reel"), [])
            self.assertTrue(mgr.promote("ektifa-gold-hook"))
            matches = mgr.match("ektifa reel")
            self.assertEqual(len(matches), 1)
            self.assertEqual(matches[0][1].name, "ektifa-gold-hook")

    def test_parallel_dag_thread_safety_and_approval_cleanup(self):
        events = []
        ctx = ThreadSafeRunContext(
            "run_1", "test goal", active_model="gemini-2.5-pro", provider="gemini",
            hardware_profile={"encoder": "h264_nvenc"}, emit_fn=lambda k, d: events.append((k, d)),
        )
        self.assertIn("gemini-2.5-pro", ctx.runtime_identity_prompt())

        def make_step(idx):
            def _fn(c):
                c.bump_llm_calls()
                c.set_result(f"k{idx}", idx)
                return idx
            return _fn

        steps = [DagStep(f"s{i}", f"Step {i}", make_step(i)) for i in range(6)]
        steps.append(DagStep("final", "Final", lambda c: sum(c.snapshot_results().values()), deps=tuple(f"s{i}" for i in range(6)), needs_approval=True))

        runner = ParallelDagRunner(max_workers=4, require_approval=True, approval_timeout_sec=5.0)

        def approver():
            import time
            for _ in range(50):
                if runner.approve("run_1", "final", True):
                    return
                time.sleep(0.02)

        t = threading.Thread(target=approver, daemon=True)
        t.start()
        res = runner.execute(ctx, steps)
        t.join(timeout=2)
        self.assertTrue(res["ok"])
        self.assertEqual(ctx.bump_llm_calls(0), 6)
        self.assertEqual(len(runner._approvals), 0)  # verified no leak
        self.assertTrue(any(d.get("active_model") == "gemini-2.5-pro" for _, d in events))


if __name__ == "__main__":
    unittest.main()
