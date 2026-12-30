import unittest

import task_kind


CASES = [
    ("hi", "chat"),
    ("Good morning, how are you?", "chat"),
    ("What makes a video look cinematic?", "chat"),
    ("I liked that video", "chat"),
    ("research the best motion graphics trends this year", "research"),
    ("Fix the bug in the video player code", "code"),
    ("write a python script that renames my photos", "code"),
    ("can you build a landing page with 3d animation", "web"),
    ("make a 3D product spin in Blender", "three_d"),
    ("create kinetic motion graphics for the intro", "motion"),
    ("please make a 15 second reel about coffee", "video"),
    ("a cinematic trailer for my brand", "video"),
    ("generate a logo for Gene Guard", "image"),
    ("design a storyboard", "design"),
    ("rename the files in this folder", "files"),
    ("build a web app for booking classes", "app"),
    ("create an android application", "app"),
    ("اعمل تطبيق للمطعم", "app"),
    ("compose a 30 second music track", "audio"),
    ("write an email to my team about friday", "task"),
    ("make it better", "chat"),
    ("اعمل فيديو ريلز عن القهوة", "video"),
    ("صمم لي موقع للشركة", "web"),
    ("ما هو الموشن جرافيك؟", "chat"),
    ("عايز animation للوجو", "motion"),
]


class TaskKindTests(unittest.TestCase):
    def test_kinds(self):
        for prompt, kind in CASES:
            with self.subTest(prompt=prompt):
                self.assertEqual(task_kind.classify(prompt)["kind"], kind)

    def test_only_work_opens_a_gemini_task(self):
        self.assertEqual(task_kind.classify("hello")["gemini"], "chat")
        self.assertEqual(task_kind.classify("research cameras")["gemini"], "chat")
        self.assertEqual(task_kind.classify("make a reel")["gemini"], "task")

    def test_title_is_short_and_polite_words_go(self):
        title = task_kind.classify("please can you make " + "a very long reel " * 10)["title"]
        self.assertTrue(title.startswith("Make a very long reel"))
        self.assertLessEqual(len(title), 61)


if __name__ == "__main__":
    unittest.main()
