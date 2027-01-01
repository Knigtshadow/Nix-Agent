"""The audit log stays one chain when several Orion processes write to it."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.security_kernel import SecurityKernel  # noqa: E402

WRITER = """
import sys
sys.path.insert(0, sys.argv[1])
from agent.security_kernel import SecurityKernel
k = SecurityKernel(sys.argv[2])
for i in range(40):
    k.audit("ping", cid=sys.argv[3], detail={"i": i})
"""


class AuditChain(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def lines(self, kernel):
        return kernel.audit_path.read_text(encoding="utf-8").splitlines()

    def test_two_kernels_share_one_chain(self):
        a, b = SecurityKernel(self.dir), SecurityKernel(self.dir)
        for kernel in (a, b, a, a, b):
            kernel.audit("ping")
        self.assertEqual(a.verify_audit_chain(), {"ok": True, "entries": 5, "tampered": False, "forked": False})

    def test_two_processes_share_one_chain(self):
        jobs = [subprocess.Popen([sys.executable, "-c", WRITER, str(ROOT), self.dir, name]) for name in "ab"]
        self.assertEqual([j.wait(60) for j in jobs], [0, 0])
        found = SecurityKernel(self.dir).verify_audit_chain()
        self.assertTrue(found["ok"], found)
        self.assertEqual(found["entries"], 80)

    def test_an_entry_longer_than_the_first_tail_read(self):
        a, b = SecurityKernel(self.dir), SecurityKernel(self.dir)
        a.audit("big", detail={"text": "x" * 200_000})
        b.audit("next")
        self.assertTrue(a.verify_audit_chain()["ok"])

    def forked_log(self):
        """What two older versions running side by side left behind."""
        k = SecurityKernel(self.dir)
        k.audit("one")
        first = self.lines(k)
        k.audit("two")
        second = self.lines(k)[1]
        k.audit_path.write_text(first[0] + "\n", encoding="utf-8")
        k.audit("three")
        k.audit_path.write_text("\n".join([first[0], second, self.lines(k)[1]]) + "\n", encoding="utf-8")
        return k

    def test_a_fork_is_not_called_tampering(self):
        found = self.forked_log().verify_audit_chain()
        self.assertEqual((found["ok"], found["forked"], found["tampered"]), (False, True, False))

    def test_a_removed_entry_is_tampering(self):
        k = SecurityKernel(self.dir)
        for name in ("one", "two", "three"):
            k.audit(name)
        kept = self.lines(k)
        k.audit_path.write_text(f"{kept[0]}\n{kept[2]}\n", encoding="utf-8")
        self.assertTrue(k.verify_audit_chain()["tampered"])

    def test_rotation_keeps_the_old_log_and_names_it(self):
        k = self.forked_log()
        before = k.audit_path.read_bytes()
        archive = k.rotate_audit_log("forked")
        self.assertEqual(archive.read_bytes(), before)
        self.assertTrue(k.verify_audit_chain()["ok"])
        first = json.loads(self.lines(k)[0])
        self.assertEqual(first["event"], "audit_log_rotated")
        self.assertEqual(first["detail"]["archive"], archive.name)


if __name__ == "__main__":
    unittest.main()
