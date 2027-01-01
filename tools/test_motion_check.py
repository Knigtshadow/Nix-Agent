import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_tools  # noqa: E402
import motion_check  # noqa: E402
from motion_check import check_comp, check_video, cover  # noqa: E402

FPS = 10


def panel(i, size=(270, 480)):
    """A full layout: a headline bar and a card that both move."""
    frame = np.full((size[1], size[0], 3), 30, np.uint8)
    cv2.rectangle(frame, (20, 60), (250, 110), (240, 240, 240), -1)
    cv2.rectangle(frame, (20 + i % 9, 150), (240 + i % 9, 400), (40, 200, 240), -1)
    return frame


def sparse(i, size=(270, 480)):
    """A small word on a gradient, with grain and loose particles."""
    frame = np.repeat(np.linspace(15, 60, size[1])[:, None], size[0], 1)
    frame = np.repeat(frame[:, :, None], 3, 2) + np.random.default_rng(i).normal(0, 4, (size[1], size[0], 3))
    frame = np.clip(frame, 0, 255).astype(np.uint8)
    cv2.putText(frame, "FIRE", (90 + i % 5, 200), cv2.FONT_HERSHEY_SIMPLEX, 1, (235, 235, 235), 4)
    for n in range(6):
        cv2.circle(frame, (20 + n * 45, (n * 83 + i * 3) % size[1]), 2, (60, 160, 250), -1)
    return frame


def codes(found, level=None):
    return {p["code"] for p in found if level in (None, p["level"])}


class VideoTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="motion-check-")
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def clip(self, draw, seconds=5, sound="sine=frequency=440", volume="-10dB"):
        silent, out = self.folder / "silent.mp4", self.folder / "clip.mp4"
        writer = cv2.VideoWriter(str(silent), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (270, 480))
        for i in range(int(seconds * FPS)):
            writer.write(draw(i))
        writer.release()
        if not sound:
            return silent
        media_tools.run("ffmpeg", "-v", "error", "-y", "-i", str(silent), "-f", "lavfi", "-t", str(seconds), "-i", sound,
                        "-af", f"volume={volume}", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", str(out))
        return out

    def test_good_clip_has_no_problems(self):
        # FFmpeg's sine source peaks at -18 dB, so +7 dB lands near -14 LUFS
        self.assertEqual(check_video(self.clip(panel, volume="7dB"), {"width": 270, "height": 480, "seconds": 5, "fps": FPS}), [])

    def test_sparse_silent_clip_is_rejected_for_both(self):
        found = check_video(self.clip(sparse, sound=None))
        self.assertLessEqual({"no_sound", "empty_frame"}, codes(found, "reject"))
        self.assertNotIn("still", codes(found))

    def test_short_bare_moment_is_not_a_reject(self):
        found = check_video(self.clip(lambda i: sparse(i) if 20 <= i < 45 else panel(i), 8, volume="7dB"))
        self.assertEqual([(p["code"], p["level"]) for p in found], [("empty_frame", "warn")])
        self.assertAlmostEqual(found[0]["at"], 2, delta=.3)

    def test_blank_and_late_openings(self):
        black = np.zeros((480, 270, 3), np.uint8)
        self.assertIn("blank_opening", codes(check_video(self.clip(lambda i: black if i < 2 else panel(i), 2)), "reject"))
        dot = cv2.circle(black.copy(), (135, 240), 4, (255, 255, 255), -1)
        self.assertIn("late_subject", codes(check_video(self.clip(lambda i: dot if i < 8 else panel(i), 2)), "reject"))

    def test_stillness(self):
        found = check_video(self.clip(lambda i: panel(i if i < 5 or i > 42 else 5), 6))
        still = [p for p in found if p["code"] == "still"]
        self.assertEqual([p["level"] for p in still], ["reject"])
        self.assertAlmostEqual(still[0]["at"], .5, delta=.3)
        ending = check_video(self.clip(lambda i: panel(min(i, 10)), 6))
        self.assertEqual([p["level"] for p in ending if p["code"] == "still"], ["warn"])
        self.assertNotIn("still", codes(check_video(self.clip(lambda i: panel(i if i < 5 or i > 30 else 5), 5))))

    def test_sound_level_clipping_and_silence(self):
        self.assertIn("too_quiet", codes(check_video(self.clip(panel, volume="-12dB")), "reject"))
        self.assertIn("clipping", codes(check_video(self.clip(panel, volume="40dB")), "reject"))
        self.assertIn("no_sound", codes(check_video(self.clip(panel, sound="anullsrc")), "reject"))
        self.assertNotIn("no_sound", codes(check_video(self.clip(panel, sound=None), {"sound": False})))

    def test_format(self):
        found = check_video(self.clip(panel, 2), {"size": (1080, 1920), "seconds": [7, 60], "fps": 30})
        self.assertLessEqual({"wrong_size", "wrong_length", "wrong_fps"}, codes(found, "reject"))

    def test_unreadable(self):
        self.assertEqual(codes(check_video(self.folder / "missing.mp4")), {"unreadable"})
        (self.folder / "bad.mp4").write_text("not a video")
        self.assertEqual(codes(check_video(self.folder / "bad.mp4")), {"unreadable"})

    def test_cover_ignores_gradient_grain_and_specks(self):
        frame = sparse(1)
        frame[165:210] = frame[100:145]   # the word is painted out
        self.assertLess(cover(frame), .02)
        self.assertGreater(cover(panel(0)), .5)

    def test_command_line(self):
        path = self.folder / "comp.json"
        path.write_text(json.dumps({"layers": []}), encoding="utf-8")
        done = subprocess.run([sys.executable, "-B", motion_check.__file__, str(path)], capture_output=True, check=True)
        self.assertIn("no_sound", codes(json.loads(done.stdout.decode("utf-8"))))


class CompTests(unittest.TestCase):
    def comp(self, *layers, width=1080, height=1920, seconds=4, **more):
        sound = {"type": "audio", "id": "music", "src": "a.mp3"}
        return {"width": width, "height": height, "seconds": seconds, "background": "#101010", "layers": [*layers, sound], **more}

    def text(self, **more):
        return {"type": "text", "id": "title", "text": "Fresh coffee", "size": 120, "y": 800, "loop": "float", **more}

    def of(self, *layers, **more):
        return {p["code"]: p for p in check_comp(self.comp(*layers, **more))}

    def test_clean_composition(self):
        self.assertEqual(self.of(self.text()), {})
        self.assertEqual(self.of(self.text(text="أسعار الذهب 2027")), {})

    def test_small_text_counts_scale_and_frame(self):
        small = self.of(self.text(size=30))["small_text"]
        self.assertEqual((small["level"], small["layer"]), ("reject", "title"))
        self.assertIn("small_text", self.of(self.text(size=70, scale=50)))
        self.assertNotIn("small_text", self.of(self.text(size=30, scale=200)))
        self.assertNotIn("small_text", self.of(self.text(size=30, x=360, y=500), width=720, height=1280))
        self.assertIn("small_text", self.of(self.text(size=60, x=1920, y=1080), width=3840, height=2160))
        parent = {"type": "null", "id": "group", "scale": 30}
        self.assertIn("small_text", self.of(self.text(x=0, y=0, parent="group"), parent))

    def test_label_under_a_headline_is_a_warning(self):
        label = self.text(id="label", size=30, y=1000)
        self.assertEqual(self.of(self.text(), label)["small_text"]["level"], "warn")
        self.assertEqual(self.of(self.text(), {**label, "size": 20})["small_text"]["level"], "reject")

    def test_position(self):
        self.assertEqual(self.of(self.text(x=100))["cut_off"]["level"], "reject")
        self.assertIn("cut_off", self.of(self.text(size=300)))
        self.assertIn("under_buttons", self.of(self.text(y=1800)))
        self.assertIn("under_buttons", self.of(self.text(x=860, y=1300, size=90, text="Order it")))
        self.assertNotIn("under_buttons", self.of(self.text(x=960, y=990), width=1920, height=1080))
        flying = self.text(keys={"x": [[0, -900], [.5, 540]]})
        self.assertNotIn("cut_off", self.of(flying))

    def test_covered(self):
        card = {"type": "shape", "id": "card", "width": 900, "height": 400, "y": 800, "color": "#333333"}
        self.assertEqual(self.of(card, self.text())["covered"]["layer"], "title")
        self.assertNotIn("covered", self.of(self.text(), card))
        self.assertNotIn("covered", self.of({**card, "opacity": 40}, self.text()))
        self.assertNotIn("covered", self.of({**card, "end": .5}, self.text()))

    def test_contrast(self):
        self.assertEqual(self.of(self.text(color="#202020"))["low_contrast"]["level"], "reject")
        self.assertIn("low_contrast", self.of(self.text(opacity=30, color="#707070")))
        paper = {"type": "solid", "id": "paper", "color": "#ffffff"}
        self.assertIn("low_contrast", self.of(self.text(), paper))
        self.assertNotIn("low_contrast", self.of(self.text(color="#202020"), paper))
        photo = {"type": "image", "id": "photo", "src": "photo.jpg"}   # unknown colours are not guessed
        self.assertNotIn("low_contrast", self.of(self.text(color="#202020"), photo))

    def test_reading_time(self):
        self.assertEqual(self.of(self.text(text="one two three four five", size=60, end=1))["too_fast"]["level"], "reject")
        self.assertEqual(self.of(self.text(text="NOW", end=.3), {"type": "solid", "color": "#222222", "loop": "float"})["too_fast"]["level"], "warn")
        rows = [self.text(id=f"r{i}", text=f"{i} small oak roasted beans", size=60, y=400 + i * 120, end=2) for i in range(4)]
        self.assertEqual(self.of(*rows)["too_many_words"]["level"], "warn")

    def test_sound(self):
        comp = self.comp(self.text())
        comp["layers"][-1]["volume"] = 0
        self.assertEqual(codes(check_comp(comp), "reject"), {"no_sound"})
        comp["layers"][-1] = {"type": "video", "src": "clip.mp4"}
        self.assertEqual({p["code"]: p["level"] for p in check_comp(comp)}["no_sound"], "warn")

    def test_nothing_moves(self):
        still = self.text(loop="none")
        self.assertEqual(self.of(still)["still"]["level"], "reject")
        self.assertNotIn("still", self.of(still, seconds=2))
        self.assertEqual(self.of({**still, "anim": "rise", "by": "word"}, seconds=6)["still"]["level"], "warn")
        self.assertNotIn("still", self.of({**still, "keys": {"scale": [[0, 100], [4, 110]]}}))
        self.assertNotIn("still", self.of({**still, "fx": [{"type": "lightsweep"}]}))
        self.assertIn("still", self.of({**still, "fx": [{"type": "glow"}]}))

    def test_bad_input_and_speed(self):
        self.assertEqual(codes(check_comp({"layers": "x"})), {"unreadable"})
        self.assertEqual(codes(check_comp(None)), {"unreadable"})
        loop = [self.text(id="a", parent="b"), self.text(id="b", parent="a")]
        self.assertIsInstance(check_comp(self.comp(*loop)), list)
        many = [self.text(id=f"t{i}", y=300 + i * 9) for i in range(120)]
        began = time.monotonic()
        check_comp(self.comp(*many, seconds=15))
        self.assertLess(time.monotonic() - began, 30)


if __name__ == "__main__":
    unittest.main()
