"""A made reference video: two cuts, a beat, and a rebuild that matches or does not."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
import media_tools
import studios
import video_breakdown

if not media_tools.find("ffmpeg"):
    print("SKIP video breakdown (no FFmpeg)")
    raise SystemExit(0)

with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    clip = folder / "reference.mp4"
    parts = []
    for colour in ("red", "blue", "green"):
        parts += ["-f", "lavfi", "-i", f"color=c={colour}:s=320x568:r=30:d=2"]
    media_tools.run("ffmpeg", "-v", "error", *parts, "-f", "lavfi", "-i",
                    "aevalsrc='if(lt(mod(t,0.5),0.05),sin(2*PI*880*t),0)':d=6",
                    "-filter_complex", "[0][1][2]concat=n=3[v]", "-map", "[v]", "-map", "3:a",
                    "-pix_fmt", "yuv420p", str(clip))
    report, sheets = video_breakdown.breakdown(clip, folder / "out", transcript=False)
    assert report["shot_count"] == 3, report["shots"]
    assert all(abs(a["start"] - b) < 0.15 for a, b in zip(report["shots"], (0, 2, 4)))
    assert report["sound"]["bpm"] == 120, report["sound"]
    assert Path(sheets[0]).is_file() and (folder / "out" / "breakdown.json").is_file()

    same, sheet = video_breakdown.frames(clip, folder / "out", 0, 6, 6, compare=clip)
    assert same["mean_difference"] < 0.02 and Path(sheet).is_file()
    other = folder / "other.mp4"
    media_tools.run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=white:s=320x568:r=30:d=6",
                    "-pix_fmt", "yuv420p", str(other))
    assert video_breakdown.frames(clip, folder / "out", 0, 6, 6, compare=other)[0]["mean_difference"] > 0.5

assert "Reverse engineer a video" in studios.brief("recreate this reel for my shop")
assert "Reverse engineer a video" not in studios.brief("fix the login bug")
print("OK video breakdown")
