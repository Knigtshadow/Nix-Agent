"""Studio tools: workspace guard, knowledge routing and a real Blender check run when Blender exists."""
import asyncio
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import claude_agent_engine as engine  # noqa: E402
from motion_studio import runner  # noqa: E402


def call(name, args, workspace):
    engine._DEPS["workspace"] = str(workspace)
    tool = {t.name: t for t in engine._build_studio_tools()}[name]
    return asyncio.run(tool.handler(args))["content"][0]["text"]


class MotionStudioTests(unittest.TestCase):
    def test_routing_words(self):
        for text in ("make a 3D scene", "animate the logo", "اعمل فيديو موشن"):
            self.assertIn("motion_studio", engine.studios.wanted(text), text)
        for text in ("make a reel for my cafe", "build it in After Effects", "اعمل ريلز"):
            self.assertIn("reel_studio", engine.studios.wanted(text), text)
        self.assertEqual(engine.studios.wanted("fix the login page"), [])
        self.assertIn("blender_film", engine.studios.brief("blender scene"))
        self.assertIn("get-bridge-status", engine.studios.brief("make a reel in After Effects"))

    def test_paths_outside_workspace_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine._DEPS["workspace"] = tmp
            with self.assertRaises(ValueError):
                engine._inside_workspace("../x.py")

    def test_a_film_job_is_sent_to_the_studio(self):
        import video_gates

        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(video_gates.wrong_maker(Path(tmp)), "")
            video_gates.begin(Path(tmp), "Make a 7 second 3D promo reel for a coffee roastery: beans fall into a bowl")
            said = call("blender_film", {"spec_path": "film.json", "mode": "check"}, tmp)
            self.assertIn("studio_blender", said)
            video_gates.begin(Path(tmp), "what is in film.json?")
            self.assertEqual(video_gates.wrong_maker(Path(tmp)), "")

    def test_check_mode_renders_example(self):
        try:
            runner.find_blender()
        except RuntimeError:
            self.skipTest("Blender not installed")
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(TOOLS / "motion_studio" / "example_film.json", Path(tmp) / "film.json")
            report = json.loads(call("blender_film", {"spec_path": "film.json", "mode": "check"}, tmp))
            self.assertTrue(report["ok"], report)
            self.assertEqual(report["warnings"], [])


if __name__ == "__main__":
    unittest.main()
