"""A swarm must survive another program briefly holding its state file open."""
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agent"))
import swarm_engine  # noqa: E402


class SaveWhileRead(unittest.TestCase):
    def test_waits_for_a_reader(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "state.json"
            path.write_text("{}", encoding="utf-8")
            held = open(path, encoding="utf-8")
            threading.Timer(0.2, held.close).start()
            swarm_engine._atomic_write_json(path, {"n": 1})
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"n": 1})
            self.assertEqual([p.name for p in Path(d).iterdir()], ["state.json"])

    def test_gives_up_on_a_file_that_stays_locked(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "state.json"
            start = time.time()
            with mock.patch.object(swarm_engine.os, "replace", side_effect=PermissionError("locked")):
                with self.assertRaises(PermissionError):
                    swarm_engine._atomic_write_json(path, {})
            self.assertLess(time.time() - start, 5)
            self.assertEqual(list(Path(d).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
