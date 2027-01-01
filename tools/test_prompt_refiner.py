import unittest
from unittest import mock

import prompt_refiner as p

VIDEO = "\n".join(f"## {en}\ntext" for en, _ in p._SECTIONS["video"])


def writer(*answers):
    left, seen = list(answers), []

    def write(messages):
        seen.append(messages)
        said = left.pop(0)
        if isinstance(said, Exception):
            raise said
        return said

    write.seen = seen
    return write


class Refine(unittest.TestCase):
    def setUp(self):
        for name, value in (("kind_of", "video"), ("_direction", "")):
            patch = mock.patch.object(p, name, lambda *a, v=value: v)
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_good_first_answer_is_used_as_it_is(self):
        w = writer(VIDEO + "\n[fill in: bakery name]")
        got = p.refine("a video for my bakery", writers=(w,))
        self.assertTrue(got["ok"])
        self.assertEqual((got["fill"], len(w.seen)), (["bakery name"], 1))

    def test_an_invented_price_is_sent_back_and_then_taken_out(self):
        w = writer(VIDEO + "\nonly $12 today", VIDEO + "\nonly $12 today")
        got = p.refine("a video for my bakery", writers=(w,))
        self.assertIn("$12", w.seen[1][-1]["content"])
        self.assertNotIn("$12", got["text"])
        self.assertIn("price or discount", got["fill"])

    def test_the_users_own_figures_are_not_called_invented(self):
        self.assertEqual(p.faults("ad, 30% off, $12", VIDEO + " 30% off and $12", "video", False), [])
        self.assertEqual(p.made_up("frame 1080x1920, 0-3s, 2027-01-01, opacity 60%", ""), [])

    def test_what_the_draft_says_is_never_lost(self):
        draft = 'ad that says "Walk In" with logo.svg for 20 seconds'
        got = p.refine(draft, writers=(writer(VIDEO, VIDEO),))
        self.assertIn(draft, got["text"])

    def test_the_language_stays(self):
        self.assertIn("write it in the language of the draft", p.faults("فيديو لمحل الورد", VIDEO, "video", False))
        arabic = "\n".join(f"## {ar}\nنص" for _, ar in p._SECTIONS["video"])
        self.assertEqual(p.faults("فيديو لمحل الورد", arabic + "\n[اكتب هنا: اسم المحل]", "video", False), [])
        self.assertEqual(p._FILL.findall("[اكتب هنا: اسم المحل]"), ["اسم المحل"])

    def test_thursday_is_not_today(self):
        arabic = "\n".join(f"## {ar}\nنص" for _, ar in p._SECTIONS["video"])
        self.assertIn("الخميس", p.faults("افتتاح المحل يوم الخميس", arabic + "\nافتتاح اليوم الخميس", "video", False)[0])
        self.assertEqual(p.faults("افتتاح المحل يوم الخميس", arabic + "\nيوم الخميس", "video", False), [])
        self.assertEqual(p.faults("a video for my bakery", VIDEO + "\nVisit us today", "video", False), [])

    def test_the_next_writer_answers_when_the_first_is_gone(self):
        got = p.refine("a video for my bakery", writers=(writer(OSError("gone")), writer(VIDEO)))
        self.assertTrue(got["ok"])

    def test_no_writer_gives_plain_words_and_no_text(self):
        got = p.refine("a video for my bakery", writers=(writer(OSError("gone")), writer("", "")))
        self.assertFalse(got["ok"])
        self.assertNotIn("text", got)
        self.assertIn("unchanged", got["error"])

    def test_a_follow_up_stays_one_sentence(self):
        w = writer("Make the podcast intro slower and bluer.")
        got = p.refine("make it slower and bluer", "User: an intro for my podcast", (w,))
        self.assertEqual(got["text"], "Make the podcast intro slower and bluer.")
        self.assertNotIn("##", w.seen[0][0]["content"])

    def test_broken_readers_do_not_stop_it(self):
        mock.patch.stopall()
        with mock.patch.dict("sys.modules", {"unified_brain_router": None}):
            self.assertEqual(p.kind_of("anything"), "other")


if __name__ == "__main__":
    unittest.main()
