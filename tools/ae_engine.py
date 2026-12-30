"""Drives the installed After Effects from scripts, so the agent gets real AE effects without its window.

    python ae_engine.py catalog                      list every effect this After Effects can apply
    python ae_engine.py find glow                    search that list
    python ae_engine.py describe "ADBE Glo2"         an effect's settings
    python ae_engine.py render scene.json out.mp4    build the scene in After Effects and render it

Scene: {"width":1080,"height":1920,"fps":30,"seconds":6,"background":"#101014","layers":[layer]}
(the first layer is at the bottom). A layer:
    {"type":"solid"|"text"|"image"|"video"|"adjustment", "src", "text", "size", "color",
     "start":0, "end":6, "position":[x,y], "scale":100, "rotation":0, "opacity":100, "blend":"add"|"screen"|"multiply",
     "keys": {"position":[[seconds,[x,y]],...], "scale":[...], "rotation":[...], "opacity":[...]},
     "effects":[{"match":"ADBE Glo2", "set":{"Glow Radius":60}, "keys":{"Glow Intensity":[[0,0],[1,2]]}}],
     "motionBlur":true}
Positions are pixels; keyframes are eased.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import studios
except ImportError:  # imported as tools.ae_engine
    from tools import studios

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "data" / "ae_catalog.json"
_HERE = Path(__file__).resolve().parent / "ae"
_QUIET = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _support() -> Path:
    folder = studios.after_effects_folder()
    if not folder or not (folder / "AfterFX.com").is_file():
        raise ValueError("After Effects was not found. Set ORION_AE_SUPPORT_FILES to its 'Support Files' folder.")
    return folder


def _running() -> bool:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq AfterFX.exe"], capture_output=True, creationflags=_QUIET)
    return b"AfterFX.exe" in out.stdout


def script(job: str, args: dict, timeout: int = 600) -> dict:
    """Run tools/ae/<job>.jsx inside a windowless After Effects and return the JSON it writes."""
    exe = _support() / "AfterFX.com"
    if _running():   # a script would run inside the user's open project
        raise ValueError("After Effects is already open. Close it first, so your project is not touched.")
    with tempfile.TemporaryDirectory(prefix="orion-ae-") as work:
        result = Path(work) / "result.json"
        args = {**args, "result": result.as_posix()}
        run = Path(work) / "run.jsx"
        job_file = (_HERE / f"{job}.jsx").as_posix()
        # loaded with evalFile so that even a syntax error comes back as a message
        run.write_text(f"var ARGS = {json.dumps(args)};\n" + (_HERE / "common.jsx").read_text(encoding="utf-8")
                       + f"try {{ $.evalFile(new File({json.dumps(job_file)})); }}\n"
                       + "catch (e) { orionWrite({ error: e.toString() + ' (line ' + e.line + ')' }); app.quit(); }\n",
                       encoding="utf-8")
        try:
            subprocess.run([str(exe), "-noui", "-r", str(run)], capture_output=True, timeout=timeout, creationflags=_QUIET)
        except subprocess.TimeoutExpired as exc:
            raise ValueError(f"After Effects did not answer in {timeout}s. It may be waiting on a sign-in or "
                             "licence dialog: open it once by hand, then close it.") from exc
        if not result.is_file():
            raise ValueError("After Effects ran no result. In After Effects, turn on Settings > Scripting & "
                             "Expressions > 'Allow Scripts to Write Files and Access Network'.")
        out = json.loads(result.read_text(encoding="utf-8-sig"))
    if out.get("error"):
        raise ValueError(f"After Effects: {out['error']}")
    return out


def catalog(refresh: bool = False) -> list[dict]:
    if not refresh and CATALOG.is_file():
        return json.loads(CATALOG.read_text(encoding="utf-8"))
    effects = script("catalog", {})["effects"]
    CATALOG.parent.mkdir(parents=True, exist_ok=True)
    CATALOG.write_text(json.dumps(effects, indent=1), encoding="utf-8")
    return effects


def find(words: str) -> list[dict]:
    wanted = words.lower().split()
    return [e for e in catalog() if all(w in f"{e['name']} {e['category']} {e['match']}".lower() for w in wanted)]


def render(scene: dict, out: Path, folder: Path | None = None) -> dict:
    folder = folder or Path.cwd()
    scene = json.loads(json.dumps(scene))
    for layer in scene.get("layers") or []:
        if layer.get("src"):
            src = (folder / layer["src"]).resolve()
            if not src.is_file():
                raise ValueError(f"file not found: {layer['src']}")
            layer["src"] = src.as_posix()
    out = (folder / out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    project = out.with_suffix(".aep")
    built = script("build", {"scene": scene, "project": project.as_posix()})
    with tempfile.TemporaryDirectory(prefix="orion-aerender-") as work:
        # aerender names the file after the user's output module (usually H.264), so take whatever it made
        proc = subprocess.run([str(_support() / "aerender.exe"), "-project", str(project), "-comp", "orion",
                               "-output", str(Path(work) / "render.mp4")],
                              capture_output=True, timeout=3600, creationflags=_QUIET)
        made = sorted(Path(work).glob("render*"))
        if proc.returncode or not made:
            raise ValueError("aerender failed: " + proc.stdout.decode("utf-8", "replace")[-600:])
        import media_tools

        media_tools.run("ffmpeg", "-v", "error", "-y", "-i", str(made[0]), "-c:v", "libx264", "-crf", "18",
                        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out), timeout=900)
    return {"video": str(out), "project": str(project), "skipped": built.get("skipped", [])}


def from_timeline(timeline: dict) -> tuple[dict, list[str]]:
    """The studio timeline as an After Effects scene, and what does not carry over."""
    width, height, tracks = timeline["width"], timeline["height"], timeline["tracks"]
    layers, lost = [], set()
    unit = min(width, height) / 1080

    def add(clip, layer, length):
        layers.append({**layer, "start": clip["start"], "end": clip["start"] + length, "effects": clip.get("ae", [])})

    for clip in sorted(tracks["video"], key=lambda c: c["start"]):
        add(clip, {"type": "video", "src": clip["src"], "in": clip["in"], "fit": True}, (clip["out"] - clip["in"]) / clip["speed"])
        lost |= {name for name in ("look", "motion", "transition") if clip[name] != "none"}
        lost |= {"speed"} if clip["speed"] != 1 else set()
    for clip in tracks["elements"]:
        add(clip, {"type": "image", "src": clip["src"], "widthPx": clip["width"] * width,
                   "position": [clip["x"] * width, clip["y"] * height]}, clip["duration"])
        lost |= {"element animation"} if clip["anim"] != "none" else set()
    for clip in tracks["titles"]:
        add(clip, {"type": "text", "text": clip["text"].replace("\n", "\r"), "size": clip["size"] * unit,
                   "color": clip["color"], "position": [clip["x"] * width, clip["y"] * height]}, clip["duration"])
        lost |= {"title animation"} if clip["anim"] != "none" else set()
    if tracks["audio"]:
        lost.add("the audio track")
    seconds = max((layer["end"] for layer in layers), default=0)
    if seconds <= 0:
        raise ValueError("the timeline is empty")
    scene = {"width": width, "height": height, "fps": timeline["fps"], "seconds": seconds,
             "background": "#000000", "layers": layers}
    return scene, sorted(lost)


def main(argv: list[str]) -> int:
    try:
        match argv:
            case ["catalog"]:
                out = {"effects": len(catalog(refresh=True)), "file": str(CATALOG)}
            case ["find", *words]:
                out = find(" ".join(words))[:60]
            case ["describe", name]:
                out = script("describe", {"match": name})
            case ["render", scene, target]:
                out = render(json.loads(Path(scene).read_text(encoding="utf-8-sig")), Path(target))
            case _:
                print(__doc__)
                return 2
    except (ValueError, OSError) as exc:
        print(f"error: {exc}")
        return 1
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    raise SystemExit(main(sys.argv[1:]))
