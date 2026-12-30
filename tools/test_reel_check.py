import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from reel_check import flags, sheet  # noqa: E402


def clip(path: Path, parts, size=(1080, 1920)) -> Path:
    """parts: (seconds, level); level None draws a busy frame."""
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, size)
    noise = np.random.default_rng(1).integers(0, 255, (size[1] // 40, size[0] // 40, 3), np.uint8)
    busy = cv2.resize(noise, size, interpolation=cv2.INTER_NEAREST)
    for seconds, level in parts:
        for _ in range(int(seconds * 10)):
            writer.write(busy if level is None else np.full((size[1], size[0], 3), level, np.uint8))
    writer.release()
    return path


class CheckTests(unittest.TestCase):
    def test_flags_blank_screen_size_and_length(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            self.assertEqual(flags(clip(tmp / "ok.mp4", [(8, None)])), [])
            found = " | ".join(flags(clip(tmp / "bad.mp4", [(2, None), (1, 20), (1, None)], (540, 960))))
            for word in ("size is 540x960", "length is 4.0s", "blank screen from 2.0s"):
                self.assertIn(word, found)
            self.assertIn("cannot read", flags(tmp / "missing.mp4")[0])

    def test_sheet_has_extra_frames_at_cuts(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            plain = cv2.imread(str(sheet(clip(tmp / "a.mp4", [(8, 40)]), tmp / "a.png")))
            cut = cv2.imread(str(sheet(clip(tmp / "b.mp4", [(2, 20), (2, 220), (2, 20), (2, 220)]), tmp / "b.png")))
            self.assertEqual(plain.shape[1], 1350)
            self.assertGreater(cut.shape[0], plain.shape[0])


if __name__ == "__main__":
    unittest.main()
