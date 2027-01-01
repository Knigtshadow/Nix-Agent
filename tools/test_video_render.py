"""Export a two-clip timeline with a title and sound, then read the result back."""
import os
import sys
import tempfile
import types
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
import media_tools
import studio_routes
import video_studio

if not media_tools.find("ffmpeg"):
    print("SKIP video render (no FFmpeg)")
    raise SystemExit(0)

with tempfile.TemporaryDirectory(prefix="orion render 'test ") as folder:
    folder = Path(folder)
    media_tools.run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=320x240:r=30:d=3", "-f", "lavfi",
                    "-i", "sine=f=440:d=3", "-pix_fmt", "yuv420p", "-shortest", str(folder / "a.mp4"))
    media_tools.run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=64x64:d=1", "-frames:v", "1",
                    str(folder / "b.png"))
    timeline = video_studio.empty()
    timeline.update(width=640, height=360)
    timeline["tracks"]["video"] = [
        {"id": "a", "src": "a.mp4", "start": 0, "in": 0, "out": 3, "speed": 1.5, "brightness": 1.1, "fadeIn": 0.3},
        {"id": "b", "src": "b.png", "start": 2, "in": 0, "out": 1}]
    timeline["tracks"]["titles"] = [{"id": "t", "text": "Hello: 100% 'quoted'\nمرحبا", "start": 0.5, "duration": 2}]
    ctx = types.SimpleNamespace(run_folder=lambda: folder, uploads=folder / "none",
                                resolve=lambda src: (folder / src).resolve())
    out, code = studio_routes.post("/api/studio/render", {"timeline": timeline}, ctx)
    assert code == 200, out
    made = folder / out["path"]
    info = media_tools.run("ffprobe", "-v", "error", "-show_entries", "format=duration:stream=width,height,codec_type",
                           "-of", "compact=p=0", str(made)).decode()
    assert "width=640|height=360" in info and "audio" in info and "duration=3.0" in info, info

    def pixel(t):
        raw = media_tools.run("ffmpeg", "-v", "error", "-ss", str(t), "-i", str(made), "-frames:v", "1",
                              "-vf", "crop=2:2:320:20", "-f", "rawvideo", "-pix_fmt", "rgb24", "-")
        return tuple(raw[:3])

    assert pixel(1.0)[0] > 200 and pixel(1.0)[2] < 60, pixel(1.0)  # red clip
    assert pixel(2.5)[2] > 200 and pixel(2.5)[0] < 60, pixel(2.5)  # blue still

    # every effect, motion, transition and text animation must get through FFmpeg
    import video_render
    for key, allowed in video_studio.CHOICES["video"].items():
        for value in allowed[1:]:
            fx = video_studio.empty()
            fx.update(width=320, height=180)
            fx["tracks"]["video"] = [{"src": "b.png", "out": 1, key: value, "vignette": 0.6, "grain": 0.5}]
            fx["tracks"]["titles"] = [{"text": "Go", "duration": 1, "anim": video_studio.CHOICES["titles"]["anim"][allowed.index(value) % 3 + 1]}]
            out, code = studio_routes.post("/api/studio/render", {"timeline": fx}, ctx)
            assert code == 200, (key, value, out)
    assert set(video_render.LOOKS) == set(video_studio.CHOICES["video"]["look"][1:])
    script = (Path(__file__).parents[1] / "Frontend/js/videostudio.js").read_text(encoding="utf-8")
    for name, values in video_render.LOOKS.items():
        row = script.split(f"    {name}: [")[1].split("]")[0]
        assert [float(v) for v in row.split(",")] == [float(v) for v in values], name

    timeline["tracks"]["video"][0]["src"] = "../secret.txt"
    assert studio_routes.post("/api/studio/render", {"timeline": timeline}, ctx)[1] == 400
print("OK video render")
