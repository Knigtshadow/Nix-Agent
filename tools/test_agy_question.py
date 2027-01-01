"""A headless Antigravity turn answers its own ask_question; Orion reads the question back from the log."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))
from antigravity_exact_engine import asked_questions  # noqa: E402

ASK = {"questions": json.dumps([{"question": "Blue or green?", "options": ["Blue", "Green"]}])}


def log(*rows):
    f = Path(tempfile.mkdtemp()) / "transcript.jsonl"
    f.write_text("\n".join(r if isinstance(r, str) else json.dumps(r) for r in rows), encoding="utf-8")
    return f


USER = {"type": "USER_INPUT"}
CALL = {"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "ask_question", "args": ASK}]}


class AskedQuestions(unittest.TestCase):
    def test_this_turns_question(self):
        self.assertEqual(asked_questions(log(USER, CALL))[0]["options"], ["Blue", "Green"])

    def test_an_earlier_turns_question_is_not_repeated(self):
        self.assertEqual(asked_questions(log(USER, CALL, USER, {"type": "PLANNER_RESPONSE"})), [])

    def test_missing_or_broken_log(self):
        self.assertEqual(asked_questions(Path("nowhere.jsonl")), [])
        bad = {"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "ask_question", "args": {"questions": "[oops"}}]}
        self.assertEqual(asked_questions(log(USER, "not json", bad)), [])


if __name__ == "__main__":
    unittest.main()
