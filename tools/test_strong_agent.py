#!/usr/bin/env python3
"""Tests for Orion strong agent pillars (MemoryBank, LocalWorkers, LoopAgent, UIBridge)."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
AGENT = ROOT / "agent"
for p in (str(ROOT), str(AGENT), str(TOOLS)):
    if p not in sys.path:
        sys.path.insert(0, p)

import local_workers as lw
import loop_agent as la
import memory_bank as mb
import ui_automation_bridge as uib
import gemini_cli_brain as gcli


class TestMemoryBank(unittest.TestCase):
    def test_working_declarative_and_procedural_memory(self):
        tmp = Path(tempfile.mkdtemp(prefix="orion-mb-"))
        try:
            bank = mb.MemoryBank(tmp / "mb.db")
            wm = bank.update_working_memory(
                "sess-1",
                goal="Assemble product video",
                plan_steps=[{"title": "Index assets", "status": "done"}],
                summary="Indexed 3 clips.",
            )
            self.assertEqual(wm["goal"], "Assemble product video")
            self.assertEqual(len(wm["plan"]), 1)

            bank.set_fact("video_proj", "fps", "60", tags=["media"])
            facts = bank.query_facts(namespace="video_proj", query="fps")
            self.assertEqual(facts[0]["value"], "60")

            bank.record_reflection("ffmpeg", "missing audio stream", "Use -c:a aac fallback", root_cause="No audio track")
            lessons = bank.query_reflections(domain="ffmpeg", query="audio")
            self.assertEqual(len(lessons), 1)

            ctx = bank.compile_context_block(session_id="sess-1", namespace="video_proj", query="fps audio")
            self.assertIn("<current_plan>", ctx)
            self.assertIn("<declarative_memory>", ctx)
            self.assertIn("<procedural_memory>", ctx)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestLocalWorkers(unittest.TestCase):
    def test_asset_indexer_and_specialist_router(self):
        tmp = Path(tempfile.mkdtemp(prefix="orion-lw-"))
        try:
            (tmp / "a_roll").mkdir()
            (tmp / "b_roll").mkdir()
            (tmp / "music").mkdir()
            (tmp / "a_roll" / "intro.mp4").write_bytes(b"fake-mp4-data")
            (tmp / "b_roll" / "city.mp4").write_bytes(b"fake-broll-data")
            (tmp / "music" / "theme.mp3").write_bytes(b"fake-mp3-data")
            (tmp / "app.py").write_text("print('ok')\n", encoding="utf-8")

            res = lw.delegate_specialist("asset_indexer", "index", tmp)
            self.assertEqual(res["status"], "success")
            self.assertEqual(res["data"]["total_files"], 4)
            self.assertIn("a_roll", res["data"]["assets"])
            self.assertIn("b_roll", res["data"]["assets"])
            self.assertIn("music", res["data"]["assets"])
            self.assertIn("code", res["data"]["assets"])

            media_dry = lw.delegate_specialist(
                "media_editor",
                "concat",
                tmp,
                extra={
                    "output_path": str(tmp / "final.mp4"),
                    "inputs": [str(tmp / "a_roll" / "intro.mp4"), str(tmp / "b_roll" / "city.mp4")],
                    "dry_run": True,
                },
            )
            self.assertEqual(media_dry["status"], "success")
            self.assertTrue(media_dry["data"]["dry_run"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestLoopAgentAndVerification(unittest.TestCase):
    def test_loop_agent_self_corrects_and_records_reflection(self):
        tmp = Path(tempfile.mkdtemp(prefix="orion-la-"))
        try:
            bank = mb.MemoryBank(tmp / "mb.db")
            agent = la.LoopAgent(memory_bank=bank, max_iterations=3)

            def _gen(goal: str, iteration: int, feedback: list[str]):
                target = tmp / "hello.py"
                if iteration == 1:
                    target.write_text("def broken(:\n", encoding="utf-8")
                else:
                    target.write_text("def ok():\n    return 42\n", encoding="utf-8")
                return {"iteration": iteration, "feedback_seen": feedback}

            res = agent.run(
                session_id="loop-1",
                goal="Create valid hello.py",
                target_dir=tmp,
                generator_fn=_gen,
                expected_files=["hello.py"],
            )
            self.assertTrue(res["passed"])
            self.assertEqual(res["iterations"], 2)
            lessons = bank.query_reflections(domain="loop_agent")
            self.assertTrue(len(lessons) >= 1)

            stab = la.evaluate_stability(lambda i: i >= 1, runs=3)
            self.assertTrue(stab["pass_at_k"])
            self.assertTrue(stab["pass_hat_k"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestUIBridge(unittest.TestCase):
    def test_prompt_build_dry_submit_and_ingest(self):
        tmp = Path(tempfile.mkdtemp(prefix="orion-uib-"))
        try:
            (tmp / "script.py").write_text("x = 1\n", encoding="utf-8")
            p_res = uib.build_gemini_ui_prompt("Add greet function", tmp, session_id="ui-1")
            self.assertEqual(p_res["status"], "success")
            self.assertIn("script.py", p_res["prompt"])

            sub = uib.submit_to_gemini_ui(p_res["prompt"], dry_run=True)
            self.assertEqual(sub["status"], "success")
            self.assertTrue(sub["data"]["dry_run"])

            gem_reply = '<orion_file path="greet.py">\ndef hi():\n    return "hi"\n</orion_file>'
            ing = uib.ingest_gemini_response(gem_reply, tmp, dry_run=False)
            self.assertEqual(ing["status"], "success")
            self.assertTrue((tmp / "greet.py").is_file())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestGeminiCliBrain(unittest.TestCase):
    def test_status_and_local_task_pipeline(self):
        st = gcli.gemini_cli_status()
        self.assertTrue(st["ok"])
        self.assertFalse(st["uses_antigravity"])
        self.assertFalse(st["uses_api_key"])

        tmp = Path(tempfile.mkdtemp(prefix="orion-gcli-"))
        try:
            bank = mb.MemoryBank(tmp / "mb.db")
            def _fake_gen(prompt: str, model: str, ws: Path):
                return True, '<orion_file path="demo.py">\ndef run():\n    return 123\n</orion_file>', ""

            res = gcli.run_local_gemini_task(
                session_id="gcli-1",
                goal="Create demo.py",
                project_path=tmp,
                generate_fn=_fake_gen,
                memory_bank=bank,
            )
            self.assertTrue(res["passed"])
            self.assertTrue((tmp / "demo.py").is_file())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
