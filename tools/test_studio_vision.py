"""Run: python tools/test_studio_vision.py (needs FFmpeg)."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from PIL import Image

import studio_vision
import video_studio

with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp)
    Image.new("RGB", (540, 960), (200, 60, 40)).save(folder / "a.png")
    anims = video_studio.CHOICES["titles"]["anim"]
    timeline = {"width": 1080, "height": 1920, "fps": 30, "tracks": {
        "video": [{"src": "a.png", "start": 0, "out": 4, "transition": "flash"},
                  {"src": "a.png", "start": 4, "out": 2, "transition": "slide-right"}],
        "titles": [{"text": "Hello there\nsecond line", "start": i * 0.6, "duration": 1.5, "anim": a, "y": 0.5}
                   for i, a in enumerate(anims)]
        + [{"text": "a very long headline that will never fit on a phone screen at this size", "size": 90,
            "y": 0.95, "start": 0, "duration": 1}]}}
    out = studio_vision.review(folder, timeline, lambda src: folder / src)
    assert (folder / out["preview"]).stat().st_size > 1000 and (folder / out["sheet"]).is_file(), out
    said = " ".join(x["text"] for x in out["issues"])
    for expected in ("off the side", "captions and buttons", "words on screen", "no sound"):
        assert expected in said, (expected, said)
    assert "blank" not in said, said
    assert not any("preview" in m["src"] or "sheet" in m["src"] for m in video_studio.media(folder, folder / ".up"))

    black = {"tracks": {"titles": [{"text": " ", "duration": 1}]}}
    assert any("blank" in x["text"] for x in studio_vision.review(folder, black, None)["issues"])
    print("OK studio vision")
