"""Run the benchmark tasks through a running Orion server, one engine after the other.

Start the "orion-bench" entry of .claude/launch.json first: it serves port 8097 with
data/benchmarks/work as its whole workspace, so the agents work in a scratch folder.

    python tools/bench/run.py                      all engines, all tasks
    python tools/bench/run.py native fix_bug       one engine, one task
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(Path(__file__).parent), str(ROOT / "tools")]

from task_board import chat_stream  # noqa: E402
from tasks import TASKS, Task  # noqa: E402

BASE = "http://127.0.0.1:8097"
HOME = ROOT / "data" / "benchmarks"
WORK = HOME / "work"
LIMIT = 300  # seconds for one task
ENGINES = {
    "native": {"engine": "orion_native", "model": "upstage/solar-mini-4-5:free"},
    "claude_sdk": {"engine": "claude_agent_sdk", "model": "claude-agent-sdk-local"},
    "antigravity": {"engine": "auto", "model": "gemini-4-neon-medium"},
}
EXPECTED = {"native": "orion_native", "claude_sdk": "claude_agent_sdk", "antigravity": "antigravity_exact"}


def sign_in() -> dict:
    """The page's own session cookie, as a browser on this computer gets it."""
    with urllib.request.urlopen(BASE + "/", timeout=15) as page:
        return {"Cookie": (page.headers.get("Set-Cookie") or "").split(";")[0]}


def stop(cid: str, headers: dict) -> None:
    request = urllib.request.Request(BASE + "/api/stop", json.dumps({"conversation_id": cid}).encode(),
                                     {"Content-Type": "application/json", **headers})
    urllib.request.urlopen(request, timeout=30).read()


def attempt(engine: str, task: Task, headers: dict, keep: Path) -> dict:
    folder = WORK / engine / task.name
    shutil.rmtree(folder, ignore_errors=True)
    for name, text in task.files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    row = {"engine": engine, "task": task.name, "passed": False, "why": "", "model": "", "seconds": 0.0, "turns": 0,
           "tools": 0, "input_tokens": 0, "output_tokens": 0}
    body = {**ENGINES[engine], "message": task.prompt.format(dir=f"{engine}/{task.name}"), "perm_mode": "turbo", "effort": "Medium"}
    reply, cid, trouble, over = "", "", "", threading.Event()
    started = time.time()

    def expire() -> None:
        over.set()
        if cid:
            stop(cid, headers)

    clock = threading.Timer(LIMIT, expire)
    clock.start()
    try:
        for kind, data in chat_stream(BASE, body, headers):
            if kind == "start":
                cid = data.get("conversation_id") or cid
                row["model"] = data.get("model") or ""
                if data.get("engine") != EXPECTED[engine]:
                    trouble = f"ran on {data.get('engine')}"
            elif kind == "model_fallback":
                row["model"] = data.get("model") or row["model"]
            elif kind == "delta":
                reply += data.get("text") or ""
            elif kind == "usage":
                row["input_tokens"] = max(row["input_tokens"], data.get("total_prompt") or data.get("input_tokens") or 0)
                row["output_tokens"] = max(row["output_tokens"], data.get("total_completion") or data.get("output_tokens") or 0)
            elif kind == "done":
                row["turns"], row["tools"] = data.get("turns") or 0, data.get("tools") or 0
            elif kind in ("approval", "question"):
                trouble = f"stopped to ask ({kind})"
                stop(cid, headers)
            elif kind == "error":
                trouble = str(data.get("message") or "error")[:200]
    except OSError as exc:
        trouble = trouble or f"connection: {exc}"
    finally:
        clock.cancel()
    row["seconds"] = round(time.time() - started, 1)
    trouble = f"no result within {LIMIT} s" if over.is_set() else trouble
    try:
        row["why"] = trouble or task.check(folder, reply)
    except (OSError, UnicodeDecodeError) as exc:
        row["why"] = f"check: {exc}"
    row["passed"], row["conversation"] = not row["why"], cid
    kept = keep / engine / task.name
    shutil.copytree(folder, kept, ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    (kept / "_reply.md").write_text(reply, encoding="utf-8")
    shutil.rmtree(folder, ignore_errors=True)  # the next engine must not find this answer
    return row


def main(args: list[str]) -> int:
    engines = [a for a in args if a in ENGINES] or list(ENGINES)
    tasks = [t for t in TASKS if t.name in args] or TASKS
    unknown = set(args) - set(ENGINES) - {t.name for t in TASKS}
    if unknown:
        print("unknown:", ", ".join(sorted(unknown)))
        return 2
    headers = sign_in()
    keep = HOME / f"{time.strftime('%Y%m%d-%H%M%S')}-{'-'.join(engines)}"
    keep.mkdir(parents=True)
    rows = []
    for engine in engines:
        failures = 0
        for task in tasks:
            row = attempt(engine, task, headers, keep)
            rows.append(row)
            print(f"{engine:12} {task.name:12} {'PASS' if row['passed'] else 'FAIL'} {row['seconds']:6}s "
                  f"turns={row['turns']} tools={row['tools']} {row['model']} {row['why']}", flush=True)
            (keep / "results.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
            blocked = re.search(r"quota|rate.?limit|sign.?in|unauthori|429|401|ran on ", row["why"], re.I)
            failures = failures + 1 if blocked else 0
            if failures == 2:
                print(f"{engine}: skipped the rest, it is not usable now")
                break
    for engine in engines:
        mine = [r for r in rows if r["engine"] == engine]
        print(f"{engine:12} {sum(r['passed'] for r in mine)}/{len(mine)} passed, {sum(r['seconds'] for r in mine):.0f}s")
    print(keep)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
