"""Dual-brain training marathon for Orion Alpha + Orion Coder. Runs unattended, and continues where it was stopped.

    .cache/train-env/Scripts/python tools/dual_brain_marathon.py [ALPHA_RUN] [CODER_RUN]      (fourth second)

  Phase A: fine-tune Orion Alpha, export + quantize all 7 ONNX variants, blend int4_words_int8_layers.
  Phase B: fine-tune Orion Coder's top 4 layers, export + quantize.
  Phase C: the full security, compression and unit test suites.

Each brain goes into use only if it beats the one in use on its held-out briefs and passes the security suite (the labs'
`promote`). briefs_test and briefs_test2 choose nothing. The light readers are not trained here: `coder_brain.py train`
puts its model in use without judging it, and both still train by their own commands and after corrections.

Start it again after a crash, a closed window or a restart: finished steps are skipped, and a training that was under
way goes on from its last whole round. Time limits only catch a step that hangs.

State, one file per step, and each step's own output:  logs/dual_brain_marathon/ALPHA_RUN-CODER_RUN/
Progress:  logs/dual_brain_marathon.log        Report:  logs/dual_brain_marathon_report.json
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import motion_brain_lab as mlab  # noqa: E402

PY = ROOT / ".cache" / "train-env" / "Scripts" / "python.exe"
LOGS = ROOT / "logs"
VARIANT = "int4_words_int8_layers"
WAIT_IF_BUSY = 15   # seconds


def steps(alpha: str, coder: str) -> list[dict]:
    lab, motion, coders = "tools/motion_brain_lab.py", "data/models/motion-runs", "data/models/coder-runs"
    suites = ("test_motion_brain", "test_coder_brain", "test_unified_brain_router")
    return [
        {"label": "orion_alpha_tune", "args": [lab, "tune", alpha, "rounds=12", "lr=0.00012", "batch=16"], "timeout": 4 * 3600},
        {"label": "orion_alpha_build", "args": [lab, "build", alpha], "timeout": 1800, "needs": ["orion_alpha_tune"]},
        {"label": "orion_alpha_blend", "args": [lab, "blend", alpha, VARIANT], "timeout": 1800, "needs": ["orion_alpha_build"]},
        {"label": "orion_alpha_promote", "args": [lab, "promote", alpha, VARIANT], "timeout": 1800, "needs": ["orion_alpha_blend"], "result": f"{motion}/{alpha}/decision.json"},
        {"label": "orion_coder_deep_tune", "args": ["tools/coder_brain_lab.py", "deep_tune", coder, "12", "1100"], "timeout": 3600, "result": f"{coders}/{coder}/decision.json"},
        {"label": "security_and_compression_audit", "args": ["tools/test_dual_brain_security_compression.py"], "timeout": 600, "check": True},
        # through pytest: a suite that finds no tests then fails, where running the file by itself would say nothing and pass
        *({"label": t, "args": ["-m", "pytest", "-q", "-p", "no:cacheprovider", f"tools/{t}.py"], "timeout": 600, "check": True} for t in suites),
    ]


def log(msg: str, file: Path) -> None:
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    try:
        print(line, flush=True)
    except OSError:   # the window that started this is gone; the log file goes on
        pass


def tail(path: Path, lines: int = 12) -> list[str]:
    with path.open("rb") as f:
        f.seek(max(0, path.stat().st_size - 20_000))
        return [x for x in f.read().decode("utf-8", "replace").splitlines() if x.strip()][-lines:]


def run_step(step: dict, output: Path, python: Path, cwd: Path, file: Path) -> dict:
    """The step writes straight to its own file, not through a pipe, so it neither blocks nor breaks if this process ends."""
    env, began, code = os.environ | {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}, time.time(), None
    while True:
        with output.open("ab") as out:
            proc = subprocess.Popen([str(python), *step["args"]], cwd=str(cwd), env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
            try:
                code = proc.wait(timeout=max(1, step["timeout"] - (time.time() - began)))
            except subprocess.TimeoutExpired:
                code = None
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
        if code != mlab.BUSY or time.time() - began + WAIT_IF_BUSY > step["timeout"]:
            break
        log(f"{step['label']}: another process is at work on this run, waiting for it", file)
        time.sleep(WAIT_IF_BUSY)
    status = "done" if code == 0 else "stopped: out of time" if code is None else "failed"
    return {"status": status, "exit_code": code, "elapsed_s": round(time.time() - began, 1), "tail": tail(output)}


def run(todo: list[dict], folder: Path, file: Path, report_file: Path, python: Path = PY, cwd: Path = ROOT) -> int:
    with mlab.alone(folder):
        log(f"=== MARATHON {folder.name} (PID={os.getpid()}) ===", file)
        report: dict = {"pid": os.getpid(), "run": folder.name, "started_at": datetime.now().isoformat(), "finished_at": None, "phases": []}
        state, ran = {}, set()
        for number, step in enumerate(todo, 1):
            label, note = step["label"], folder / f"{number:02d}_{step['label']}.json"
            before, needs = mlab.get_json(note), step.get("needs", [])
            if missing := [n for n in needs if state.get(n) != "done"]:
                now = {"status": "skipped", "why": f"{', '.join(missing)} did not finish"}
                log(f"SKIP {label}: {now['why']}", file)
            elif before.get("status") == "done" and before.get("args") == step["args"] and not (ran & set(needs)) and not (step.get("check") and ran):
                now = before
                log(f"ALREADY DONE {label}", file)
            else:
                log(f"{'AGAIN' if before else 'START'} {label}: {' '.join(step['args'])}", file)
                mlab.put_json(note, {"label": label, "args": step["args"], "status": "running", "started_at": datetime.now().isoformat()})
                try:
                    now = run_step(step, note.with_suffix(".log"), python, cwd, file)
                except OSError as exc:
                    now = {"status": "failed", "error": str(exc)}
                ran.add(label)
                if now["status"] == "done" and step.get("result"):
                    now["result"] = mlab.get_json(cwd / step["result"])
                log(f"{now['status'].upper()} {label}: exit_code={now.get('exit_code')} elapsed={now.get('elapsed_s')}s {now.get('result', {}).get('status', '')}", file)
                if now["status"] != "done":
                    for line in now.get("tail", [now.get("error", "")]):
                        log(f"  | {line}", file)
            now = {"label": label, "args": step["args"]} | now
            mlab.put_json(note, now)
            state[label] = now["status"]
            report["phases"].append(now)
            mlab.put_json(report_file, report, 2)
        bad = [k for k, v in state.items() if v != "done"]
        mlab.put_json(report_file, report | {"finished_at": datetime.now().isoformat(), "unfinished": bad}, 2)
        log(f"=== {'NOT FINISHED: ' + ', '.join(bad) + '. Start it again to continue' if bad else 'MARATHON COMPLETE'} | Report: {report_file} ===", file)
        return 1 if bad else 0


def main(args: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    if len(args) > 2 or any(a.startswith("-") for a in args):
        raise SystemExit(__doc__)
    if not PY.is_file():
        raise SystemExit(f"{PY} is missing: the training environment has to be made first")
    alpha, coder = (*args, *("fourth", "second")[len(args):])
    mlab.run_folder(alpha), mlab.run_folder(coder)
    return run(steps(alpha, coder), LOGS / "dual_brain_marathon" / f"{alpha}-{coder}", LOGS / "dual_brain_marathon.log", LOGS / "dual_brain_marathon_report.json")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
