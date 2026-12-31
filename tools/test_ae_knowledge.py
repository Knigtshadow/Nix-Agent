import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ae_knowledge import inventory, knowledge  # noqa: E402


class KnowledgeTests(unittest.TestCase):
    def test_inventory_lists_plugins_and_panels(self):
        with tempfile.TemporaryDirectory() as tmp:
            plugins, panels = Path(tmp) / "Plug-ins", Path(tmp) / "Scripts" / "ScriptUI Panels"
            (plugins / "VideoCopilot").mkdir(parents=True)
            panels.mkdir(parents=True)
            (plugins / "DeepGlow2.aex").write_bytes(b"x")
            (plugins / "helper.dll").write_bytes(b"x")
            (panels / "AE Camera Morph.jsx").write_text("x")
            (panels / "About the ScriptUI Panels folder.txt").write_text("x")
            text = inventory(Path(tmp))
            for name in ("DeepGlow2", "VideoCopilot", "AE Camera Morph"):
                self.assertIn(name, text)
            self.assertNotIn("helper", text)
            self.assertNotIn("About the", text)

    def test_missing_folder_is_reported_not_raised(self):
        self.assertIn("not found", inventory(Path("Z:/no/such/place")))

    def test_knowledge_includes_newest_lessons_within_the_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            lessons = Path(tmp) / ".orion" / "lessons" / "reel.md"
            lessons.parent.mkdir(parents=True)
            lessons.write_text("OLD\n" + "x" * 6000 + "\nNEWEST LESSON\n", encoding="utf-8")
            text = knowledge(Path(tmp), None, limit=1000)
            self.assertIn("NEWEST LESSON", text)
            self.assertNotIn("OLD", text)
            self.assertIn(str(lessons), text)  # the agent must know where to append
            self.assertLessEqual(len(text), 1600)


if __name__ == "__main__":
    unittest.main()
