"""A full path inside the workspace is inside it; everything else stays gated."""
import pathlib, sys, unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT)]
import server


class WorkspacePaths(unittest.TestCase):
    def verdict(self, mode, name, path):
        return server.evaluate_local_permission(mode, name, {"path": str(path)})[0]

    def test_reading_by_full_path_inside_the_workspace_runs(self):
        inside = server.WORKSPACE.resolve() / "Frontend" / "css"
        for path in (inside, inside.as_posix(), str(inside).lower() if sys.platform == "win32" else inside):
            self.assertEqual(self.verdict("default", "list_dir", path), "allow")
            self.assertEqual(self.verdict("auto", "list_dir", path), "allow")

    def test_outside_paths_are_still_stopped(self):
        root = server.WORKSPACE.resolve()
        for path in (root.parent, str(root) + "-other/a.txt", "C:/Windows", "/etc/passwd", "\\\\host\\share",
                     str(root) + "/../secret.txt", "../secret.txt", "C:secret.txt"):
            self.assertEqual(self.verdict("default", "read_file", path), "ask", path)
            self.assertEqual(self.verdict("auto", "read_file", path), "deny", path)

    def test_edits_by_full_path_still_ask(self):
        self.assertEqual(self.verdict("default", "edit_file", server.WORKSPACE.resolve() / "a.txt"), "ask")


if __name__ == "__main__":
    unittest.main()
