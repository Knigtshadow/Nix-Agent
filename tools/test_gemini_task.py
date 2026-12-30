import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gemini_task import once_more_unless_sent  # noqa: E402


class COMError(Exception):
    pass


def failing_first(calls, error):
    def run():
        calls.append(1)
        if len(calls) == 1:
            raise error
        return "ok"
    return run


class RetryTests(unittest.TestCase):
    def test_retries_a_com_error_before_sending(self):
        calls = []
        self.assertEqual(once_more_unless_sent(failing_first(calls, COMError()), [], 0), "ok")

    def test_never_retries_after_the_prompt_was_sent(self):
        calls = []
        self.assertRaises(COMError, once_more_unless_sent, failing_first(calls, COMError()), [True], 0)
        self.assertEqual(len(calls), 1)

    def test_other_errors_are_not_retried(self):
        calls = []
        self.assertRaises(ValueError, once_more_unless_sent, failing_first(calls, ValueError()), [], 0)


if __name__ == "__main__":
    unittest.main()
