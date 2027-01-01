"""A queue of agent tasks. Each task runs as a normal chat, so history, live steps and
approval pop-ups work the same way; the board only tracks where each one stands."""
from __future__ import annotations

import json
import re
import shutil
import threading
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Callable, Iterator

ACTIVE = ("running", "needs_approval")
SWARM_SIZE, SWARM_PARALLEL = 6, 3
AUTO_ROUNDS = 2  # reviewer-driven revisions before the reel is handed to the user
REVIEW_MODEL = "gemini-4-neon-low"  # used instead of a stronger Gemini model; other models review their own work
_WRITERS = ("write_file", "edit_file", "write_to_file", "replace_file_content", "create_image")
_PATH_KEYS = ("path", "file_path", "Path", "TargetFile", "AbsolutePath")
_RENDERS = (".mp4", ".mov", ".webm", ".aep", ".blend")  # made by MCP tools, not by a file write


def sse_events(lines) -> Iterator[tuple[str, dict]]:
    event = ""
    for raw in lines:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:") and event:
            try:
                yield event, json.loads(line[5:])
            except ValueError:
                pass
            event = ""


def render_paths(value) -> Iterator[str]:
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from render_paths(item)
    elif isinstance(value, str) and value.lower().endswith(_RENDERS) and Path(value).is_absolute():
        yield value


_PHASES = (
    ("Research and script",
     "The request below may be a full script or only an idea. If it is only an idea, search the web for what it needs "
     "and write brief.md with the facts you used and their links. Then write script.md: timed beats, on-screen words, "
     "sound cues. Do not open After Effects yet."),
    ("Storyboard and template",
     "Read brief.md and script.md. Write storyboard.md, then build the template from scratch in After Effects (colors, "
     "type, motion, one example of each transition) with the reel_studio rules, and render it to template.mp4."),
    ("Build, check and deliver",
     "Read script.md and storyboard.md and imitate the approved template exactly in colors, type, motion and "
     "transitions. Build the reel, check frames against the template, fix differences and render it to final.mp4. "
     "Then append what you learned to the lessons file."),
)


_REVIEW = (
    "Review a finished motion graphics reel. Open the image {sheet}: frames with their times, extra ones around each "
    "cut. Read storyboard.md in the same folder. Do not change any file.\nReport only clear faults a viewer would "
    "notice: two texts overlapping, text clipped or outside the safe area, text too small for a phone, an empty or "
    "broken frame, colors or type that depart from the template (compare.png if present).\n"
    "A script check found: {flags}\nAnswer with one line per fault, exactly `PROBLEM <time>s: <what is wrong>`, "
    "or the single word PASS."
)
_REVISE = (
    "Motion graphics reel revision.\nJob folder: {job}\nRead storyboard.md, open the After Effects project, fix "
    "only the problems below, check those times, and render to final.mp4 (the previous version is kept as {kept}). "
    "Then add one line to the lessons file for each problem.\n\n{problems}"
)


def problems_in(reply: str) -> list[str]:
    return [m.strip() for m in re.findall(r"^\W*PROBLEM\b[ :]*(.+)$", reply, re.M)][:12]


def chat_stream(base: str, body: dict, headers: dict) -> Iterator[tuple[str, dict]]:
    request = urllib.request.Request(f"{base}/api/chat", json.dumps(body).encode(),
                                     {"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(request, timeout=3600) as response:
        yield from sse_events(response)


class TaskBoard:
    def __init__(self, store: Path, stream: Callable[[dict, dict], Iterator], stop: Callable[[str, dict], None]):
        self.store, self._stream, self._stop = store, stream, stop
        self.lock = threading.Condition()
        self._slots = threading.Semaphore(SWARM_PARALLEL)
        self.headers: dict[str, dict] = {}  # sign-in cookies stay in memory only
        try:
            self.tasks: list[dict] = json.loads(store.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.tasks = []
        for task in self.tasks:  # nothing survives a restart mid-run
            if task["status"] in (*ACTIVE, "queued"):
                task.update(status="stopped", detail="the app was restarted")
        threading.Thread(target=self._work, name="task-board", daemon=True).start()

    def _save(self) -> None:
        self.store.parent.mkdir(parents=True, exist_ok=True)
        self.store.write_text(json.dumps(self.tasks[-100:], ensure_ascii=False), encoding="utf-8")

    def _set(self, task: dict, **values) -> None:
        with self.lock:
            task.update(values)
            self._save()

    def _find(self, task_id: str) -> dict | None:
        return next((t for t in self.tasks if t["id"] == task_id), None)

    def list(self) -> list[dict]:
        with self.lock:
            return [dict(t) for t in reversed(self.tasks[-100:])]

    def add(self, message: str, model: str, perm_mode: str, headers: dict | None = None) -> dict:
        message = message.strip()
        if not message:
            raise ValueError("describe the task first")
        task = {"id": uuid.uuid4().hex[:10], "title": message.splitlines()[0][:90], "message": message[:20000],
                "model": model, "perm_mode": perm_mode, "status": "queued", "created": time.time(),
                "conversation_id": "", "step": "", "detail": "", "files": []}
        with self.lock:
            self.tasks.append(task)
            self.headers[task["id"]] = headers or {}
            self._save()
            self.lock.notify_all()
        return dict(task)

    def add_reel(self, idea: str, model: str, perm_mode: str, folder: Path, headers: dict | None = None) -> list[dict]:
        """Three tasks that share one folder. The later two wait for the user's OK."""
        idea = idea.strip()
        if not idea:
            raise ValueError("describe the reel first")
        job = folder / f"reel-{uuid.uuid4().hex[:8]}"
        job.mkdir(parents=True)
        short = idea.splitlines()[0][:60]
        made: list[dict] = []
        with self.lock:
            for number, (name, brief) in enumerate(_PHASES, start=1):
                task = {"id": uuid.uuid4().hex[:10], "title": f"{number}/3 {name}: {short}",
                        "message": f"Motion graphics reel, phase {number} of 3: {name}.\nJob folder: {job}\n"
                                   f"{brief}\n\nRequest:\n{idea[:8000]}",
                        "model": model, "perm_mode": perm_mode, "status": "queued" if number == 1 else "held",
                        "created": time.time(), "conversation_id": "", "step": "", "detail": "", "files": [],
                        "job": str(job), "after": made[-1]["id"] if made else "", "phase": number, "round": 0,
                        "result": ""}
                made.append(task)
                self.tasks.append(task)
                self.headers[task["id"]] = headers or {}
            self._save()
            self.lock.notify_all()
        return [dict(t) for t in made]

    def add_swarm(self, goal: str, model: str, perm_mode: str, headers: dict | None = None) -> list[dict]:
        """One agent per line, side by side, then one more that combines what they found."""
        parts = [line.strip(" -*\t") for line in goal.splitlines() if line.strip(" -*\t")]
        if len(parts) < 2:
            raise ValueError("write at least two parts, one per line")
        if len(parts) > SWARM_SIZE:
            raise ValueError(f"a swarm takes at most {SWARM_SIZE} parts")
        swarm = uuid.uuid4().hex[:8]
        with self.lock:
            made = []
            for number, part in enumerate(parts, start=1):
                task = {"id": uuid.uuid4().hex[:10], "title": f"Swarm {number}/{len(parts)}: {part[:70]}",
                        "message": f"You are one of {len(parts)} agents working in parallel. Do only your part and "
                                   f"finish with a short report of what you found or did.\nYour part: {part}",
                        "model": model, "perm_mode": perm_mode, "status": "queued", "created": time.time(),
                        "conversation_id": "", "step": "", "detail": "", "files": [], "swarm": swarm, "result": ""}
                made.append(task)
                self.tasks.append(task)
                self.headers[task["id"]] = headers or {}
            self._save()
        for task in made:
            threading.Thread(target=self._swarm_worker, args=(task,), daemon=True).start()
        return [dict(t) for t in made]

    def _swarm_worker(self, task: dict) -> None:
        with self._slots:
            with self.lock:
                if task["status"] != "queued":
                    return
                task["status"] = "running"
                self._save()
            self._run(task)
        self._combine(task)

    def _combine(self, finished: dict) -> None:
        with self.lock:
            group = [t for t in self.tasks if t.get("swarm") == finished["swarm"]]
            if any(t["status"] in (*ACTIVE, "queued") or t.get("combined") for t in group):
                return
            done = [t for t in group if t["status"] == "done"]
            if not done:
                return
            for t in group:
                t["combined"] = True
            reports = "\n\n".join(f"## {t['title']}\n{t['result'] or '(no text)'}" for t in done)
            missing = len(group) - len(done)
            note = f"\n\n{missing} agent(s) did not finish; say what is therefore missing." if missing else ""
            task = self.add(f"Combine these reports from parallel agents into one clear answer.{note}\n\n{reports}",
                            finished["model"], finished["perm_mode"], self.headers.get(finished["id"]))
            self._set(self._find(task["id"]), title=f"Swarm result ({len(done)}/{len(group)} agents)")

    def release(self, task_id: str, headers: dict | None = None) -> bool:
        """The user's OK for a held phase; refused until the phase before it is done."""
        with self.lock:
            task = self._find(task_id)
            if not task or task["status"] != "held":
                return False
            before = self._find(task.get("after", ""))
            if not before or before["status"] != "done":
                return False
            task["status"] = "queued"
            if headers:
                self.headers[task_id] = headers
            self._save()
            self.lock.notify_all()
        return True

    def _queue_job(self, source: dict, title: str, message: str, model: str, **extra) -> dict:
        task = {"id": uuid.uuid4().hex[:10], "title": title, "message": message, "model": model,
                "perm_mode": source["perm_mode"], "status": "queued", "created": time.time(), "conversation_id": "",
                "step": "", "detail": "", "files": [], "job": source["job"], "result": "", **extra}
        with self.lock:
            self.tasks.append(task)
            self.headers[task["id"]] = self.headers.get(source["id"], {})
            self._save()
            self.lock.notify_all()
        return task

    def _revise(self, source: dict, problems: list[str], round_no: int, model: str) -> dict:
        job = Path(source["job"])
        kept = job / f"final_before_revision_{uuid.uuid4().hex[:4]}.mp4"
        if (job / "final.mp4").is_file():
            shutil.copy2(job / "final.mp4", kept)
        listed = "\n".join(f"- {p}" for p in problems)
        return self._queue_job(source, f"Revision {round_no}: {job.name}",
                               _REVISE.format(job=job, kept=kept.name, problems=listed), model,
                               phase=3, round=round_no)

    def send_back(self, task_id: str, note: str) -> bool:
        """The user's own note on a delivered reel."""
        with self.lock:
            task = self._find(task_id)
            if not task or not task.get("job") or task["status"] != "done" or not note.strip():
                return False
            if not (Path(task["job"]) / "final.mp4").is_file():
                return False
        self._revise(task, [note.strip()[:2000]], task.get("round", 0) + 1,
                     task.get("build_model") or task["model"])
        return True

    def _after_job(self, task: dict) -> None:
        """Build or revision done: have it reviewed. Review done: revise, or hand it over."""
        job = Path(task["job"])
        if task.get("phase") == 3:
            if not (job / "final.mp4").is_file():
                self._set(task, detail="final.mp4 was not produced, so there is nothing to review")
                return
            try:
                import reel_check
                sheet = reel_check.sheet(job / "final.mp4", job / "review.png")
                import motion_check
                strict = [f"{p['level']} at {p['at']:g}s: {p['text']}" for p in motion_check.check_video(job / "final.mp4")]
                flags = "; ".join(reel_check.flags(job / "final.mp4") + strict) or "nothing"
            except Exception as exc:  # noqa: BLE001 - the reel is delivered without a review
                self._set(task, detail=f"review skipped: {exc}"[:200])
                return
            model = REVIEW_MODEL if task["model"].startswith("gemini-") else task["model"]
            self._queue_job(task, f"Review: {job.name}", _REVIEW.format(sheet=sheet, flags=flags), model,
                            phase=4, round=task.get("round", 0), build_model=task["model"])
        elif task.get("phase") == 4:
            found = problems_in(task["result"])
            if not found:
                passed = "PASS" in task["result"]
                self._set(task, detail="passed review" if passed else "the reviewer gave no clear verdict")
            elif task["round"] < AUTO_ROUNDS:
                self._set(task, detail=f"{len(found)} problem(s), revising")
                self._revise(task, found, task["round"] + 1, task["build_model"])
            else:
                self._set(task, detail=("still open, over to you: " + " | ".join(found))[:400])

    def stop(self, task_id: str) -> bool:
        with self.lock:
            task = self._find(task_id)
            if not task or task["status"] not in (*ACTIVE, "queued", "held"):
                return False
            task["status"] = "stopped"
            self._save()
        if task["conversation_id"]:
            self._stop(task["conversation_id"], self.headers.get(task_id, {}))
        return True

    def answered(self, conversation_id: str) -> None:
        with self.lock:
            for task in self.tasks:
                if task["status"] == "needs_approval" and task["conversation_id"] == conversation_id:
                    task["status"] = "running"
                    self._save()

    def remove(self, task_id: str) -> bool:
        with self.lock:
            task = self._find(task_id)
            if not task or task["status"] in ACTIVE:
                return False
            self.tasks.remove(task)
            self._save()
        return True

    def _work(self) -> None:
        while True:
            with self.lock:
                task = next((t for t in self.tasks if t["status"] == "queued" and not t.get("swarm")), None)
                if task is None:
                    self.lock.wait(2)
                    continue
                task["status"] = "running"
                self._save()
            self._run(task)

    def _collect(self, task: dict, job: Path) -> None:
        """List what the phase left behind; after the last one, set it beside the template."""
        final, template = job / "final.mp4", job / "template.mp4"
        if final.is_file() and template.is_file():
            try:
                from reel_compare import compare
                compare(template, final, job / "compare.png")
            except Exception as exc:  # noqa: BLE001 - the reel itself is still delivered
                self._set(task, detail=f"comparison skipped: {exc}"[:120])
        found = [str(f) for f in sorted(job.glob("*")) if f.suffix.lower() in (".md", ".mp4", ".png")]
        self._set(task, files=task["files"] + [f for f in found if f not in task["files"]])

    def _run(self, task: dict) -> None:
        body = {"message": task["message"], "model": task["model"], "engine": "auto",
                "perm_mode": task["perm_mode"], "conversation_id": None}
        error = ""
        try:
            for event, data in self._stream(body, self.headers.get(task["id"], {})):
                if event == "start":
                    self._set(task, conversation_id=data.get("conversation_id", ""))
                    if task["status"] == "stopped":  # stopped before the chat existed
                        self._stop(task["conversation_id"], self.headers.get(task["id"], {}))
                if task["status"] == "stopped":
                    continue
                if event == "delta" and ("result" in task):
                    task["result"] = (task["result"] + str(data.get("text", "")))[-4000:]
                if event == "approval":
                    self._set(task, status="needs_approval", step=str(data.get("name", "")))
                elif event == "tool":
                    args = data.get("args") if isinstance(data.get("args"), dict) else {}
                    name = str(data.get("name", "")).split("__")[-1]
                    path = next((args[k] for k in _PATH_KEYS if isinstance(args.get(k), str)), "")
                    made = [path] if name in _WRITERS and path else []
                    for found in [*made, *render_paths(args)]:
                        if found not in task["files"]:
                            task["files"].append(found)
                    # a repeat of the call that is still waiting is not an answer
                    if task["status"] != "needs_approval" or name != task["step"]:
                        self._set(task, status="running", step=name)
                elif event in ("delta", "tool_result") and task["status"] == "needs_approval":
                    self._set(task, status="running")
                elif event == "usage":
                    usage = data
                    self._set(task, tokens=int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
                              + int(usage.get("output_tokens") or usage.get("completion_tokens") or 0))
                elif event == "error":
                    error = str(data.get("message", "failed"))[:300]
                elif event == "done" and data.get("ok") is False:
                    error = error or "the agent reported a failure"
        except Exception as exc:  # noqa: BLE001
            error = str(exc)[:300]
        task["files"] = [f for f in task["files"] if not f.lower().endswith(_RENDERS) or Path(f).is_file()]
        if not error and task["status"] != "stopped" and task.get("job"):
            self._collect(task, Path(task["job"]))
        if task["status"] != "stopped":
            self._set(task, status="failed" if error else "done", detail=error or task["detail"], step="")
            if not error and task.get("job"):
                try:
                    self._after_job(task)
                except OSError as exc:
                    self._set(task, detail=f"review skipped: {exc}"[:200])
