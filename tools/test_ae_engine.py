"""Run: python tools/test_ae_engine.py (no After Effects needed)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ae_engine
import video_studio

timeline = video_studio.clean({"width": 1080, "height": 1920, "tracks": {
    "video": [{"src": "a.mp4", "start": 0, "out": 4, "look": "warm"}],
    "titles": [{"text": "Hi\nthere", "start": 1, "duration": 2, "ae": [{"match": "ADBE Glo2"}, {"no": 1}]}]}})
assert timeline["tracks"]["titles"][0]["ae"] == [{"match": "ADBE Glo2", "set": {}}]
scene, lost = ae_engine.from_timeline(timeline)
assert scene["seconds"] == 4 and lost == ["look"], (scene, lost)
assert scene["layers"][1]["text"] == "Hi\rthere" and scene["layers"][1]["effects"][0]["match"] == "ADBE Glo2"
assert scene["layers"][0]["fit"] is True
print("OK ae engine")
