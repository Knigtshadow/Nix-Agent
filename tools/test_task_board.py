"""Task queue: order, statuses, output files, stop."""
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from task_board import TaskBoard, sse_events  # noqa: E402


def wait(check):
    for _ in range(200):
        if check():
            return
        time.sleep(0.02)
    raise AssertionError("timed out")


class BoardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.gate = threading.Event()
        self.stopped = []

    def tearDown(self):
        self.gate.set()
        time.sleep(0.05)
        self.tmp.cleanup()

    def board(self, events):
        def stream(body, headers):
            for event, data in events:
                if event == "wait":
                    self.gate.wait(5)
                else:
                    yield event, data
        return TaskBoard(Path(self.tmp.name) / "b.json", stream, lambda cid, h: self.stopped.append(cid))

    def test_approval_then_done_with_files(self):
        board = self.board([("start", {"conversation_id": "c"}),
                            ("tool", {"name": "write_file", "args": {"path": "a.txt"}}),
                            ("approval", {"name": "run_command"}), ("wait", {}),
                            ("delta", {"text": "ok"}), ("done", {"ok": True})])
        board.add("first\nmore", "m", "default")
        wait(lambda: board.list()[0]["status"] == "needs_approval")
        board.answered("c")
        self.assertEqual(board.list()[0]["status"], "running")
        self.gate.set()
        wait(lambda: board.list()[0]["status"] == "done")
        task = board.list()[0]
        self.assertEqual((task["title"], task["files"], task["conversation_id"]), ("first", ["a.txt"], "c"))

    def test_one_at_a_time_and_stop(self):
        board = self.board([("start", {"conversation_id": "c"}), ("wait", {}), ("done", {"ok": True})])
        first, second = board.add("a", "m", "default"), board.add("b", "m", "default")
        wait(lambda: board._find(first["id"])["conversation_id"] == "c")
        self.assertEqual(board._find(second["id"])["status"], "queued")
        self.assertTrue(board.stop(first["id"]))
        self.assertEqual(self.stopped, ["c"])
        self.assertTrue(board.stop(second["id"]))

    def test_error_marks_failed(self):
        board = self.board([("error", {"message": "boom"}), ("done", {"ok": False})])
        board.add("x", "m", "default")
        wait(lambda: board.list()[0]["status"] == "failed")
        self.assertEqual(board.list()[0]["detail"], "boom")

    def test_renders_made_by_tools_are_outputs(self):
        video = Path(self.tmp.name) / "v.mp4"
        video.write_bytes(b"x")
        args = {"Arguments": {"output": str(video), "other": str(video.with_name("never.mp4"))}}
        board = self.board([("tool", {"name": "call_mcp_tool", "args": args}), ("done", {"ok": True})])
        board.add("x", "m", "default")
        wait(lambda: board.list()[0]["status"] == "done")
        self.assertEqual(board.list()[0]["files"], [str(video)])

    def test_reel_phases_wait_for_ok(self):
        board = self.board([("done", {"ok": True})])
        one, two, three = board.add_reel("a cafe", "m", "default", Path(self.tmp.name) / "reels")
        self.assertEqual((two["status"], three["status"]), ("held", "held"))
        self.assertFalse(board.release(three["id"]))
        wait(lambda: board._find(one["id"])["status"] == "done")
        self.assertFalse(board.release(three["id"]))
        self.assertTrue(board.release(two["id"]))
        wait(lambda: board._find(two["id"])["status"] == "done")
        self.assertTrue(board.stop(three["id"]))

    def test_a_failed_comparison_is_reported_and_the_reel_still_delivered(self):
        folder = Path(self.tmp.name) / "reels"

        def stream(body, headers):
            job = next(folder.iterdir())
            for name in ("template.mp4", "final.mp4"):
                (job / name).write_bytes(b"not a video")
            yield "done", {"ok": True}

        board = TaskBoard(Path(self.tmp.name) / "b.json", stream, lambda cid, h: None)
        one = board.add_reel("a cafe", "m", "default", folder)[0]
        wait(lambda: board._find(one["id"])["status"] == "done")
        task = board._find(one["id"])
        self.assertIn("comparison skipped", task["detail"])
        self.assertEqual(len(task["files"]), 2)

    def test_swarm_runs_parts_together_then_combines(self):
        seen, together = [], threading.Barrier(2, timeout=5)

        def stream(body, headers):
            seen.append(body["message"])
            if "parallel" in body["message"] and "Combine" not in body["message"]:
                together.wait()  # only passes when both agents run at once
                part = body["message"].rsplit(": ", 1)[1]
                yield "delta", {"text": f"found {part}"}
            yield "done", {"ok": True}

        board = TaskBoard(Path(self.tmp.name) / "b.json", stream, lambda cid, h: None)
        self.assertRaises(ValueError, board.add_swarm, "only one", "m", "plan")
        board.add_swarm("alpha\nbeta", "m", "plan")
        wait(lambda: len(board.list()) == 3 and all(t["status"] == "done" for t in board.list()))
        self.assertIn("found alpha", seen[-1])
        self.assertIn("found beta", seen[-1])
        self.assertEqual(board.list()[0]["title"], "Swarm result (2/2 agents)")

    def test_review_revises_twice_then_hands_over(self):
        folder = Path(self.tmp.name) / "reels"

        def stream(body, headers):
            job = next(folder.iterdir())
            if "Review a finished" in body["message"]:
                yield "delta", {"text": "PROBLEM 2.7s: texts overlap\n"}
            else:
                clip = job / "final.mp4"
                writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"mp4v"), 10, (108, 192))
                for i in range(20):
                    writer.write(np.full((192, 108, 3), i * 9, np.uint8))
                writer.release()
            yield "done", {"ok": True}

        board = TaskBoard(Path(self.tmp.name) / "b.json", stream, lambda cid, h: None)
        one, two, three = board.add_reel("a cafe", "gemini-4-hydrogen-high", "default", folder)
        for task in (one, two, three):
            wait(lambda: task is one or board.release(task["id"]))
            wait(lambda: board._find(task["id"])["status"] == "done")
        wait(lambda: any("over to you" in t["detail"] for t in board.list()))
        titles = [t["title"].split(":")[0] for t in board.list()]
        self.assertEqual((titles.count("Review"), titles.count("Revision 1"), titles.count("Revision 2")), (3, 1, 1))
        review = next(t for t in board.list() if t["title"].startswith("Review"))
        self.assertEqual(review["model"], "gemini-4-neon-low")
        self.assertTrue(board.send_back(three["id"], "make the logo bigger"))
        self.assertFalse(board.send_back(three["id"], "  "))

    def test_token_usage_is_recorded(self):
        board = self.board([("usage", {"input_tokens": 900, "output_tokens": 100}), ("done", {"ok": True})])
        board.add("x", "m", "default")
        wait(lambda: board.list()[0]["status"] == "done")
        self.assertEqual(board.list()[0]["tokens"], 1000)

    def test_reads_server_sent_events(self):
        lines = [b"event: start\n", b'data: {"a": 1}\n', b"\n", b": keep\n"]
        self.assertEqual(list(sse_events(lines)), [("start", {"a": 1})])


if __name__ == "__main__":
    unittest.main()
