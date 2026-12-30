"""Run Blender headless for the agent. Used by the blender_film and blender_script tools."""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

LIBRARY = Path(__file__).resolve().parent / "orionfilm.py"
TIMEOUTS = {"check": 180, "preview": 900, "final": 3600, "script": 1800}


def find_blender() -> str:
    override = os.environ.get("ORION_BLENDER")
    if override and Path(override).is_file():
        return override
    # Program Files first: a per-user unpacked copy can be incomplete.
    for base, pattern in (
        (os.environ.get("PROGRAMFILES", r"C:\Program Files"), "Blender Foundation/Blender */blender.exe"),
        (os.environ.get("LOCALAPPDATA", ""), "Programs/Blender Foundation/blender-*/blender.exe"),
    ):
        found = list(Path(base).glob(pattern)) if base and Path(base).is_dir() else []
        if found:
            return str(max(found, key=lambda p: [int(n) for n in re.findall(r"\d+", p.parent.name)]))
    raise RuntimeError("Blender was not found. Set ORION_BLENDER to blender.exe.")


def _run(args: list[str], cwd: Path, timeout: int, env: dict | None) -> tuple[int, str]:
    try:
        done = subprocess.run(
            [find_blender(), "--background", "--factory-startup", "--python-exit-code", "1", *args],
            cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return 1, f"Blender ran longer than {timeout}s. Render fewer or shorter shots at a time."
    return done.returncode, done.stdout + done.stderr


def _tail(text: str, lines: int = 25) -> str:
    keep = [l for l in text.splitlines() if l.strip() and not l.startswith(("Fra:", "Saved:", " Time:", "Append frame"))]
    return "\n".join(keep[-lines:])[-3000:]


def render_film(spec: Path, out_dir: Path, mode: str = "check", env: dict | None = None) -> dict:
    if mode not in ("check", "preview", "final"):
        return {"ok": False, "error": "mode must be check, preview or final"}
    if not spec.is_file():
        return {"ok": False, "error": f"no film spec at {spec.name}; write the JSON file first"}
    code, output = _run(["--python", str(LIBRARY), "--", str(spec), str(out_dir), mode],
                        spec.parent, TIMEOUTS[mode], env)
    for line in reversed(output.splitlines()):
        if line.startswith("ORIONFILM "):
            return json.loads(line.removeprefix("ORIONFILM "))
    return {"ok": False, "error": _tail(output) or f"Blender exited with {code}"}


def run_script(script: Path, args: list[str] | None = None, env: dict | None = None) -> dict:
    if not script.is_file():
        return {"ok": False, "error": f"no script at {script.name}"}
    # The script's folder is where relative outputs land; the library stays importable.
    boot = f"import sys; sys.path.insert(0, {str(LIBRARY.parent)!r})"
    code, output = _run(["--python-expr", boot, "--python", str(script), "--", *map(str, args or [])],
                        script.parent, TIMEOUTS["script"], env)
    return {"ok": code == 0, "exit_code": code, "output": _tail(output, 40)}
