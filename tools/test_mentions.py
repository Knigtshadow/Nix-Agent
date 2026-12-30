""""@plugin" and "/skill" in a message reach the agent as instructions."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

import agent_skills  # noqa: E402
import claude_agent_engine as engine  # noqa: E402
import mentions  # noqa: E402


class Mentions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        listed = []
        for slug, name, logo in (("docs", "Google Docs", "logo.svg"), ("swarm", "Swarm", ""), ("empty", "Empty", "../secret.svg")):
            folder = self.root / slug
            folder.mkdir()
            (folder / "plugin.json").write_text(json.dumps({"displayName": name, "logo": logo}), encoding="utf-8")
            listed.append({"id": slug, "slug": slug, "name": slug, "description": name + " plugin", "path": str(folder), "enabled": True})
        (self.root / "docs" / "logo.svg").write_text("<svg/>", encoding="utf-8")
        (self.root / "secret.svg").write_text("<svg/>", encoding="utf-8")
        skill = self.root / "docs" / "skills" / "write"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: write\ndescription: >-\n  Draft a document\n  from notes.\n---\nStep one.", encoding="utf-8")
        listed.append({**listed[0], "id": "off", "slug": "off", "enabled": False})
        fake = mock.Mock()
        fake.list_all.return_value = {"plugins": listed, "skills": [], "rules": [], "mcp_servers": []}
        fake.list_rules.return_value = [{"id": "r1", "content": "Use tabs."}]
        patch = mock.patch.object(mentions, "_engine", lambda: fake)
        patch.start()
        self.addCleanup(patch.stop)
        mentions._cache["at"] = 0
        self.addCleanup(mentions._cache.update, at=0)

    def test_naming_a_plugin_calls_it(self):
        text = mentions.expand("please ask @google docs for a draft")
        self.assertIn("Google Docs", text)
        self.assertIn("docs:write: Draft a document from notes.", text)

    def test_swarm_gets_working_orders(self):
        self.assertIn("swarm_start", mentions.expand("@Swarm compare these"))

    def test_plain_text_calls_nothing(self):
        for text in ("hello", "mail bob@swarm.com", "see @swarming", "a/b"):
            self.assertEqual(mentions.expand(text), "", text)

    def test_a_plugin_skill_opens_by_its_full_name(self):
        self.assertIn("Step one.", mentions.expand("/docs:write my notes"))
        self.assertIn("Step one.", agent_skills.read("docs:write", mentions.plugins()[0]["skills"]))

    def test_a_rule_is_added_in_full(self):
        self.assertIn("Use tabs.", mentions.expand("go", [{"kind": "rule", "id": "r1"}, "junk"]))

    def test_only_a_plugins_own_logo_is_served(self):
        self.assertEqual(mentions.icon_file("docs").name, "logo.svg")
        for slug in ("empty", "swarm", "off", "../docs", ""):
            self.assertIsNone(mentions.icon_file(slug), slug)


class Subagents(unittest.TestCase):
    def test_every_subagent_has_a_budget_and_a_finish_line(self):
        for name, agent in engine._build_agents().items():
            self.assertTrue(0 < agent.maxTurns <= 60, name)
            self.assertIn("When to stop", agent.prompt)


if __name__ == "__main__":
    unittest.main()
