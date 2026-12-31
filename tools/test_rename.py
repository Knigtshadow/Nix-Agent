"""The cleanup lists delete folders, so they may only name the old app, never Orion."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "setup"))
import setup as installer  # noqa: E402


class CleanupTargets(unittest.TestCase):
    def test_installer(self):
        for path in installer.OLD_APP_DIRS + installer.OLD_APP_FILES:
            if path.is_relative_to(ROOT):
                path = path.relative_to(ROOT)
            self.assertNotIn("orion", str(path).lower())

    def test_server(self):
        source = (ROOT / "tools" / "server.py").read_text(encoding="utf-8")
        targets = re.search(r"for old_p in \((.*?)\n\s*\):", source, re.S).group(1)
        self.assertIn("nix-agent", targets)
        self.assertNotIn("orion", targets.lower())


if __name__ == "__main__":
    unittest.main()
