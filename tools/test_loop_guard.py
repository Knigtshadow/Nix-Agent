import unittest

try:
    from tools import loop_guard
except ImportError:
    import loop_guard


def call(guard, i, name="read_file", args=None, ok=True, output="x"):
    guard.see("tool", {"id": i, "name": name, "args": args or {"path": "a"}, "status": "running"})
    return guard.see("tool_result", {"id": i, "ok": ok, "output": output})


class LoopGuardTest(unittest.TestCase):
    def test_looking_again_at_a_file_that_changed_is_not_a_loop(self):
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            picture = os.path.join(folder, "preview.jpg")
            for changing, want in ((True, False), (False, True)):
                g, hits = loop_guard.LoopGuard(), []
                for i in range(6):
                    if changing or not i:
                        with open(picture, "wb") as f:
                            f.write(b"x" * (i + 1))
                        os.utime(picture, (i + 1, i + 1))
                    hits.append(call(g, i, "read_file", {"Path": picture}, output="image"))
                self.assertEqual(any(hits), want)

    def test_same_call_and_result_stops_on_the_fourth(self):
        g = loop_guard.LoopGuard()
        self.assertEqual([call(g, i) for i in range(3)], [None] * 3)
        self.assertIn("round in circles", call(g, 3))
        self.assertIsNone(call(g, 4))   # says it once

    def test_rerunning_a_test_with_new_output_is_not_a_loop(self):
        g = loop_guard.LoopGuard()
        self.assertFalse(any(call(g, i, "run_command", output=f"{i} passed") for i in range(10)))

    def test_same_error_from_different_inputs_stops(self):
        g = loop_guard.LoopGuard()
        hits = [call(g, i, args={"path": str(i)}, ok=False, output="not found") for i in range(4)]
        self.assertIn("same error", hits[-1])

    def test_one_event_engines_and_polling(self):
        g = loop_guard.LoopGuard()
        done = {"name": "list_dir", "args": {}, "status": "done", "ok": True, "output": "y"}
        self.assertTrue([g.see("tool", {**done, "id": i}) for i in range(4)][-1])
        g = loop_guard.LoopGuard()
        self.assertFalse(any(call(g, i, "command_status", output="running") for i in range(30)))

    def test_budget(self):
        g = loop_guard.LoopGuard()
        hits = [call(g, i, "command_status") for i in range(loop_guard.BUDGET + 1)]
        self.assertIn("tool calls", hits[-1])

    def test_repeating_text_stops_but_normal_text_does_not(self):
        g = loop_guard.LoopGuard()
        self.assertFalse(any(g.see("delta", {"text": f"Line {i} says something different. "}) for i in range(200)))
        g = loop_guard.LoopGuard()
        self.assertTrue(any(g.see("delta", {"text": "I will now check the file again. "}) for _ in range(100)))


if __name__ == "__main__":
    unittest.main()
