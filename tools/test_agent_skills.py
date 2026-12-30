"""The agent can find and open installed skills, and reads the person behind a request."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))
import agent_skills
import human_context


class Skills(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "SKILL.md"
        self.path.write_text("# Reels\nStep one.", encoding="utf-8")
        self.skills = [
            {"name": "reel_studio", "description": "vertical social reels in After Effects", "path": str(self.path)},
            {"name": "chemistry", "description": "molecules and reactions", "path": str(self.path)},
        ]

    def tearDown(self):
        self.tmp.cleanup()

    def test_shortlist_names_only_the_relevant_skill(self):
        text = agent_skills.shortlist("a social reel for my coffee shop", self.skills)
        self.assertIn("reel_studio", text)
        self.assertNotIn("chemistry", text)

    def test_read_returns_the_instructions(self):
        self.assertIn("Step one.", agent_skills.read("Reel_Studio", self.skills))

    def test_unknown_name_is_an_error_not_a_file_read(self):
        self.assertTrue(agent_skills.read(str(self.path), self.skills).startswith("tool error"))


class People(unittest.TestCase):
    def test_saved_preferences_are_recalled(self):
        mems = [{"key": "user/style", "content": "short reports"}, {"key": "arch/x", "content": "port"}]
        text = human_context.block(lambda q, limit: mems)
        self.assertIn("short reports", text)
        self.assertNotIn("arch/x", text)

    def test_memory_failure_keeps_the_guide(self):
        def broken(q, limit):
            raise RuntimeError("db locked")

        self.assertEqual(human_context.block(broken), human_context.GUIDE)

    def test_folded_description_is_read(self):
        from agent.plugins_engine import _parse_frontmatter

        meta = _parse_frontmatter("---\nname: x\ndescription: >-\n  First part\n  and the rest.\nlicense: MIT\n---\nbody")
        self.assertEqual((meta["description"], meta["license"]), ("First part and the rest.", "MIT"))


if __name__ == "__main__":
    unittest.main()
