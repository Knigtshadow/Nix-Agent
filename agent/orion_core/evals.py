"""Eval harness: golden tasks + deterministic graders. Run with a real model (`run.py eval`) to measure an agent version
before promoting prompts/skills; the same harness runs with a scripted model in tests."""
from __future__ import annotations
import json, shutil, subprocess, sys, time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


@dataclass
class EvalTask:
    name: str
    goal: str
    agent: str = "atelier"
    options: dict = field(default_factory=dict)
    checks: list[Callable] = field(default_factory=list)       # (workspace: Path, run: dict) -> (bool, message)


def file_exists(name):
    return lambda ws, run: ((ws / name).is_file(), f"{name} exists")


def video_spec(name, w, h, min_seconds=0.5):
    def chk(ws, run):
        p = ws / name
        if not p.is_file() or not shutil.which("ffprobe"):
            return False, f"{name} missing or ffprobe unavailable"
        j = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(p)]))
        v = next(s for s in j["streams"] if s["codec_type"] == "video")
        ok = (v["width"], v["height"]) == (w, h) and float(j["format"]["duration"]) >= min_seconds
        return ok, f"{name} is {v['width']}x{v['height']}, {float(j['format']['duration']):.1f}s (want {w}x{h}, >= {min_seconds}s)"
    return chk


def tests_pass():
    def chk(ws, run):
        r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", ".", "-t", ".", "-p", "test*.py"], cwd=ws, capture_output=True, text=True, timeout=120)
        return r.returncode == 0, "project tests pass" if r.returncode == 0 else r.stderr[-200:]
    return chk


DEFAULT_TASKS = [
    EvalTask("motion-logo-reveal", "Make a 2-second vertical neon logo reveal that says ORION with a bounce, rendered to out.mp4 at 1080x1920.", checks=[video_spec("out.mp4", 1080, 1920, 1.5)]),
    EvalTask("python-cli-with-tests", "Write a Python CLI that converts a CSV file to JSON, in the workspace root as csv2json.py, with unit tests in test_csv2json.py that pass.", checks=[file_exists("csv2json.py"), tests_pass()]),
    EvalTask("threejs-orbit-scene", "Build a 6 second 3D scene: a gold torus on a dark floor with a slow camera orbit. Produce scene.html and scene_blender.py.", checks=[file_exists("scene.html"), file_exists("scene_blender.py")]),
]


def run_all(engine, tasks: list[EvalTask] | None = None, timeout=900) -> dict:
    tasks = tasks or DEFAULT_TASKS; results = []
    for t in tasks:
        t0 = time.time(); rid = engine.start(t.goal, t.agent, {**t.options, "learn": False}); run = engine.wait(rid, timeout); ws = engine.run_workspace(rid)
        checks = []
        for c in t.checks:
            try:
                ok, msg = c(ws, run)
            except Exception as e:
                ok, msg = False, f"grader error: {e}"
            checks.append({"ok": ok, "msg": msg})
        results.append({"task": t.name, "run": rid, "status": run["status"], "seconds": round(time.time() - t0, 1),
                        "passed": run["status"] == "done" and all(c["ok"] for c in checks), "checks": checks})
    return {"total": len(results), "passed": sum(r["passed"] for r in results), "results": results}
