import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from reel_compare import compare  # noqa: E402


def clip(path: Path, value: int, frames: int = 30) -> Path:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30, (108, 192))
    for _ in range(frames):
        writer.write(np.full((192, 108, 3), value, np.uint8))
    writer.release()
    return path


class CompareTests(unittest.TestCase):
    def test_template_row_sits_above_final_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            out = compare(clip(tmp / "t.mp4", 30), clip(tmp / "f.mp4", 220, 60), tmp / "c.png", samples=3)
            image = cv2.imread(str(out))
            h, w = image.shape[:2]
            self.assertGreater(w, h / 2)
            self.assertLess(image[h // 4, w // 2].mean(), 100)
            self.assertGreater(image[h * 3 // 4, w // 2].mean(), 150)

    def test_missing_video_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                compare(Path(tmp) / "no.mp4", Path(tmp) / "no2.mp4", Path(tmp) / "c.png")


if __name__ == "__main__":
    unittest.main()
