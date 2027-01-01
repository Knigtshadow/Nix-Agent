"""Storyboard -> score, layer cut-out, timeline and a real export."""
import os
import sys
import tempfile
import types
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
from PIL import Image, ImageDraw

import media_tools
import storyboard
import studio_routes
import video_studio

with tempfile.TemporaryDirectory(prefix="orion board ") as folder:
    folder = Path(folder)
    frame = Image.new("RGB", (540, 960), (20, 30, 60))
    ImageDraw.Draw(frame).ellipse((170, 380, 370, 580), fill=(240, 200, 40))
    frame.save(folder / "frame.png")
    made = storyboard.cut(folder / "frame.png", [{"name": "sun", "box": [0.25, 0.35, 0.75, 0.65], "key": True}], folder / "layers")
    layer = Image.open(made[0])
    assert layer.getpixel((0, 0))[3] == 0 and layer.getpixel((layer.width // 2, layer.height // 2))[3] == 255

    shot = {"image": "frame.png", "seconds": 2, "on_screen": "Stop scrolling", "purpose": "hook", "motion": "zoom-in",
            "script": "Look", "elements": [{"name": "sun", "src": "layers/sun.png", "shadow": 0.5, "anim": a, "delay": 0.2}
                                            for a in video_studio.CHOICES["elements"]["anim"]]}
    board = {"format": "reel", "shots": [shot, {**shot, "purpose": "cta", "on_screen": "Follow"}],
             "review": {"taste": {"score": 7, "evidence": "compared"}, "brand_fit": {"score": 9}}}
    result = storyboard.score(folder, board)
    assert 0 < result["measured"] <= 100 and list(result["judged"]) == ["taste"], result  # no evidence, no score
    assert storyboard.score(folder, {})["measured"] == 0
    assert sum(c["of"] for c in result["checks"]) == 100

    ctx = types.SimpleNamespace(run_folder=lambda: folder, uploads=folder / ".up", resolve=lambda s: (folder / s).resolve())
    assert studio_routes.post("/api/studio/storyboard", {"storyboard": board}, ctx)[1] == 200
    out, code = studio_routes.post("/api/studio/storyboard/build", {"storyboard": board}, ctx)
    tracks = out["timeline"]["tracks"]
    assert code == 200 and len(tracks["video"]) == 2 and len(tracks["elements"]) == 12 and len(tracks["titles"]) == 2

    # chat attachments stay out of the studio's media; studio imports stay in
    (folder / ".up").mkdir()
    for name in ("1_screenshot.png", "2_studio-logo.png"):
        frame.save(folder / ".up" / name)
    names = [m["name"] for m in video_studio.media(folder, folder / ".up")]
    assert "2_studio-logo.png" in names and "1_screenshot.png" not in names, names

    if media_tools.find("ffmpeg"):
        small = {**out["timeline"], "width": 270, "height": 480}
        made, code = studio_routes.post("/api/studio/render", {"timeline": small}, ctx)
        assert code == 200, made
print("OK storyboard")
