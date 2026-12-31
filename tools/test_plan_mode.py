"""/plan promises "do NOT edit files yet", so the run has to be read-only, not only be asked to be."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.agent_engine import parse_slash_command  # noqa: E402


class PlanModeTest(unittest.TestCase):
    def test_plan_command_is_read_only(self):
        self.assertTrue(parse_slash_command("/plan add a login page", workspace=ROOT)["spec"].get("read_only"))

    def test_building_commands_stay_writable(self):
        self.assertFalse(parse_slash_command("/goal add a login page", workspace=ROOT)["spec"].get("read_only"))


if __name__ == "__main__":
    unittest.main()
