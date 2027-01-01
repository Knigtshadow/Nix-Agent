import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from recommend import recommend  # noqa: E402

MODELS = ["gemini-4-neon-low", "gemini-4-neon-medium", "gemini-4-hydrogen-high", "claude-sonnet-5-5-high"]
FREE = "upstage/solar-mini-4-5:free"


class RecommendTests(unittest.TestCase):
    def test_video_work_suggests_hydrogen_high(self):
        for text in ("make a motion graphics reel for my cafe", "اعمل لي ريل موشن جرافيك للمحل"):
            got = recommend(text, MODELS + [FREE], FREE)
            self.assertEqual((got["kind"], got["model"]), ("video", "gemini-4-hydrogen-high"))
            self.assertTrue(got["reason"])

    def test_code_work_suggests_sonnet(self):
        got = recommend("refactor this python server and fix the failing tests", MODELS, "gemini-4-neon-low")
        self.assertEqual((got["kind"], got["model"]), ("code", "claude-sonnet-5-5-high"))

    def test_quick_question_suggests_a_light_model(self):
        got = recommend("what time zone is Cairo in?", MODELS, "gemini-4-hydrogen-high")
        self.assertEqual((got["kind"], got["model"]), ("quick", "gemini-4-neon-low"))

    def test_no_card_when_not_useful(self):
        self.assertIsNone(recommend("", MODELS, FREE))
        self.assertIsNone(recommend("hi", MODELS, FREE))
        self.assertIsNone(recommend("make a reel", MODELS, "gemini-4-hydrogen-high"))
        self.assertIsNone(recommend("make a reel", [FREE], FREE))

    def test_falls_back_when_the_first_choice_is_missing(self):
        got = recommend("make a reel for my cafe", ["claude-sonnet-5-5-high", FREE], FREE)
        self.assertEqual(got["model"], "claude-sonnet-5-5-high")

    def test_image_hard_and_private_work(self):
        models = MODELS + ["gemini-desktop/neon", "claude-opus-5-5-high", "local:Qwen3.5-9B-Q4_K_M", FREE]
        for text, kind, model in (
            ("design a logo for my cafe", "image", "gemini-desktop/neon"),
            ("صمم بوستر للمحل", "image", "gemini-desktop/neon"),
            ("plan the architecture and compare the trade-offs", "hard", "claude-opus-5-5-high"),
            ("summarize this offline, it is private", "private", "local:Qwen3.5-9B-Q4_K_M"),
            ("صلح الكود ده", "code", "claude-sonnet-5-5-high"),
        ):
            got = recommend(text, models, FREE)
            self.assertEqual((got["kind"], got["model"]), (kind, model), text)

    def test_no_card_when_current_model_is_already_suitable(self):
        models = MODELS + ["claude-opus-5-5-high", "gemini-4-hydrogen-xhigh", FREE]
        self.assertIsNone(recommend("fix this bug in the server", models, "claude-opus-5-5-high"))
        self.assertIsNone(recommend("make a reel", models, "gemini-4-hydrogen-xhigh"))
        self.assertIsNone(recommend("what is a closure?", models, FREE))
        self.assertIsNone(recommend("move the logo a bit left", models + ["gemini-desktop/neon"], FREE))


if __name__ == "__main__":
    unittest.main()
