"""Persistent multi-agent Swarm Engine with message board, git worktrees, and SSE fan-out.

Persists each swarm under ``D:\\AI projects\\Nix-Agent-2\\data\\swarms\\<swarm_id>\\``
with ``state.json``, ``board.json``, and ``plan.json``.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Any, Callable
from urllib.parse import quote
import uuid

ROOT = Path(__file__).resolve().parent.parent
SWARMS_DIR = ROOT / "data" / "swarms"

_MENTION_RE = re.compile(r"@([a-zA-Z0-9][a-zA-Z0-9_-]{0,31})")
_SCREENSHOT_RE = re.compile(
    r"^\s*Screenshot\s*:\s*([^\|\r\n]+?)(?:\s*\|\s*([^\r\n]+))?\s*$",
    re.IGNORECASE | re.MULTILINE,
)


def _now_iso() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _sanitize_id(raw: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in str(raw or "").strip())
    return cleaned.strip("_") or f"swarm_{uuid.uuid4().hex[:8]}"


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(payload)
            fh.flush()
        # Windows refuses the swap while anything else has the file open.
        for attempt in range(20):
            try:
                os.replace(str(tmp_path), str(path))
                break
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.05)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
        raise


def _read_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _extract_mentions(text: str) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for m in _MENTION_RE.finditer(text or ""):
        name = m.group(1)
        low = name.lower()
        if low not in seen:
            seen.add(low)
            out.append(name)
    return out


def _extract_screenshots(text: str) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    for m in _SCREENSHOT_RE.finditer(text or ""):
        raw_path = m.group(1).strip().strip("\"'`")
        caption = (m.group(2) or "").strip()
        if raw_path:
            found.append(
                {
                    "path": raw_path,
                    "caption": caption,
                    "url": f"/api/artifact/file?path={quote(raw_path, safe='')}",
                }
            )
    return found


def _is_git_repo(path: Path) -> bool:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=str(path),
            capture_output=True,
            text=True,
            timeout=5,
        )
        return proc.returncode == 0 and proc.stdout.strip().lower() == "true"
    except Exception:
        return False


def _create_git_worktree(repo_root: Path, wt_path: Path, mode: str, worker_name: str) -> tuple[bool, str]:
    wt_path.parent.mkdir(parents=True, exist_ok=True)
    if wt_path.exists():
        shutil.rmtree(wt_path, ignore_errors=True)
    try:
        if mode == "branch":
            branch_name = f"swarm/{_sanitize_id(worker_name)}-{uuid.uuid4().hex[:6]}"
            cmd = ["git", "worktree", "add", "-b", branch_name, str(wt_path), "HEAD"]
        else:
            cmd = ["git", "worktree", "add", "--detach", str(wt_path), "HEAD"]
        proc = subprocess.run(
            cmd,
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=20,
        )
        if proc.returncode == 0:
            return True, str(wt_path)
        return False, proc.stderr.strip() or proc.stdout.strip()
    except Exception as exc:
        return False, str(exc)


def _remove_git_worktree(repo_root: Path, wt_path: Path) -> None:
    if not wt_path:
        return
    try:
        subprocess.run(
            ["git", "worktree", "remove", "--force", str(wt_path)],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=15,
        )
    except Exception:
        pass
    try:
        if wt_path.exists():
            shutil.rmtree(wt_path, ignore_errors=True)
    except Exception:
        pass


class _SwarmRecord:
    """In-memory state, board, plan, condition variable, and SSE subscribers for one swarm."""

    def __init__(self, swarm_id: str, folder: Path) -> None:
        self.id = swarm_id
        self.folder = folder
        self.lock = threading.RLock()
        self.cond = threading.Condition(self.lock)
        self.subscribers: list[queue.Queue[dict[str, Any]]] = []
        self.threads: dict[str, threading.Thread] = {}
        self.owners: dict[str, str] = {}  # file -> the worker that wrote it first

        self.state: dict[str, Any] = {}
        self.board: list[dict[str, Any]] = []
        self.plan: dict[str, Any] = {}

    @property
    def state_path(self) -> Path:
        return self.folder / "state.json"

    @property
    def board_path(self) -> Path:
        return self.folder / "board.json"

    @property
    def plan_path(self) -> Path:
        return self.folder / "plan.json"

    def save_state(self) -> None:
        self.state["updated_at"] = _now_iso()
        _atomic_write_json(self.state_path, self.state)

    def save_board(self) -> None:
        _atomic_write_json(self.board_path, {"head": self.state.get("head", 0), "messages": self.board})

    def save_plan(self) -> None:
        _atomic_write_json(self.plan_path, self.plan)

    def emit(self, event_type: str, data: Any) -> None:
        evt = {
            "type": event_type,
            "swarm_id": self.id,
            "ts": time.time(),
            "data": data,
        }
        dead: list[queue.Queue[dict[str, Any]]] = []
        for q in list(self.subscribers):
            try:
                q.put_nowait(evt)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(evt)
                except Exception:
                    dead.append(q)
            except Exception:
                dead.append(q)
        for q in dead:
            if q in self.subscribers:
                self.subscribers.remove(q)


class SwarmEngine:
    """Thread-safe persistent multi-agent swarm coordinator."""

    def __init__(self, base_dir: Path | None = None) -> None:
        self._base_dir = Path(base_dir or SWARMS_DIR)
        self._base_dir.mkdir(parents=True, exist_ok=True)
        self._registry_lock = threading.RLock()
        self._swarms: dict[str, _SwarmRecord] = {}
        self._load_existing()

    def _load_existing(self) -> None:
        if not self._base_dir.is_dir():
            return
        for child in self._base_dir.iterdir():
            if not child.is_dir():
                continue
            state_file = child / "state.json"
            if not state_file.is_file():
                continue
            state = _read_json(state_file, None)
            if not isinstance(state, dict):
                continue
            sid = str(state.get("id") or child.name)
            rec = _SwarmRecord(sid, child)
            rec.state = state
            rec.state.setdefault("id", sid)
            rec.state.setdefault("title", "Swarm")
            rec.state.setdefault("cid", "")
            rec.state.setdefault("workspace", str(ROOT))
            rec.state.setdefault("head", 0)
            rec.state.setdefault("members", {})
            rec.state.setdefault("screenshots", [])
            rec.state.setdefault("created_at", _now_iso())
            rec.state.setdefault("updated_at", _now_iso())

            board_raw = _read_json(rec.board_path, {"head": rec.state["head"], "messages": []})
            if isinstance(board_raw, list):
                rec.board = board_raw
            elif isinstance(board_raw, dict):
                rec.board = list(board_raw.get("messages") or [])
                if rec.board:
                    rec.state["head"] = max(int(rec.state.get("head", 0)), int(rec.board[-1].get("seq", 0)))
            plan_raw = _read_json(rec.plan_path, {})
            rec.plan = plan_raw if isinstance(plan_raw, dict) else {}
            self._swarms[sid] = rec

    def _get_record(self, swarm_id: str) -> _SwarmRecord:
        with self._registry_lock:
            rec = self._swarms.get(swarm_id)
            if rec is not None:
                return rec
            folder = self._base_dir / swarm_id
            if (folder / "state.json").is_file():
                self._load_existing()
                rec = self._swarms.get(swarm_id)
                if rec is not None:
                    return rec
            raise KeyError(f"Unknown swarm: {swarm_id}")

    @staticmethod
    def _member_view(m: dict[str, Any]) -> dict[str, Any]:
        return {
            "name": m.get("name", ""),
            "role": m.get("role", "worker"),
            "model": m.get("model", ""),
            "state": m.get("state", "waiting"),
            "killed": bool(m.get("killed", False)),
            "task": m.get("task", ""),
            "workspace_mode": m.get("workspace_mode", "inherit"),
            "workspace_path": m.get("workspace_path", ""),
            "last_read_seq": int(m.get("last_read_seq", 0)),
            "last_post_seq": int(m.get("last_post_seq", 0)),
            "last_post_time": m.get("last_post_time", ""),
            "step": m.get("step", ""),
            "outcome": m.get("outcome", ""),
        }

    # ------------------------------------------------------------------
    # Swarm lifecycle
    # ------------------------------------------------------------------
    def create_swarm(
        self,
        title: str = "Swarm",
        cid: str = "",
        workspace: str | None = None,
    ) -> dict[str, Any]:
        sid = f"swarm_{uuid.uuid4().hex[:10]}"
        ws = str(Path(workspace).resolve()) if workspace else str(ROOT)
        folder = self._base_dir / sid
        folder.mkdir(parents=True, exist_ok=True)
        rec = _SwarmRecord(sid, folder)
        now = _now_iso()
        rec.state = {
            "id": sid,
            "title": str(title or "Swarm"),
            "cid": str(cid or ""),
            "workspace": ws,
            "head": 0,
            "created_at": now,
            "updated_at": now,
            "screenshots": [],
            "members": {
                "coordinator": {
                    "name": "coordinator",
                    "role": "coordinator",
                    "model": "",
                    "state": "working",
                    "killed": False,
                    "task": "Swarm coordinator",
                    "workspace_mode": "inherit",
                    "workspace_path": ws,
                    "last_read_seq": 0,
                    "last_post_seq": 0,
                    "last_post_time": "",
                }
            },
        }
        rec.board = []
        rec.plan = {"title": str(title or "Swarm"), "steps": [], "updated_at": now}
        rec.save_state()
        rec.save_board()
        rec.save_plan()

        with self._registry_lock:
            self._swarms[sid] = rec

        return {
            "id": sid,
            "title": rec.state["title"],
            "board": list(rec.board),
            "members": [self._member_view(m) for m in rec.state["members"].values()],
            "head": 0,
        }

    def list_swarms(self) -> list[dict[str, Any]]:
        with self._registry_lock:
            records = list(self._swarms.values())
        out: list[dict[str, Any]] = []
        for rec in records:
            with rec.lock:
                members = list(rec.state.get("members", {}).values())
                workers = [m for m in members if m.get("name") != "coordinator"]
                active = [m for m in workers if not m.get("killed") and m.get("state") in ("working", "waiting")]
                out.append(
                    {
                        "id": rec.id,
                        "title": rec.state.get("title", "Swarm"),
                        "cid": rec.state.get("cid", ""),
                        "head": int(rec.state.get("head", 0)),
                        "workers_count": len(workers),
                        "active_count": len(active),
                        "updated_at": rec.state.get("updated_at", ""),
                    }
                )
        out.sort(key=lambda item: item.get("updated_at", ""), reverse=True)
        return out

    def set_title(self, swarm_id: str, title: str) -> dict[str, Any]:
        rec = self._get_record(swarm_id)
        with rec.lock:
            rec.state["title"] = str(title or "Swarm")
            rec.save_state()
            rec.emit("title", {"title": rec.state["title"]})
            return {"ok": True, "id": rec.id, "title": rec.state["title"]}

    def get_status(self, swarm_id: str) -> dict[str, Any]:
        rec = self._get_record(swarm_id)
        with rec.lock:
            members = [self._member_view(m) for m in rec.state.get("members", {}).values()]
            return {
                "id": rec.id,
                "title": rec.state.get("title", "Swarm"),
                "head": int(rec.state.get("head", 0)),
                "members": members,
            }

    # ------------------------------------------------------------------
    # Worker management
    # ------------------------------------------------------------------
    @staticmethod
    def plan_workers(workers: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The workers with clean names, dependencies first. ValueError says what is wrong."""
        plan: dict[str, dict[str, Any]] = {}
        for number, worker in enumerate(workers, start=1):
            name = _sanitize_id(worker.get("name") or f"worker-{number}").lower()[:24]
            if name in plan or name == "coordinator":
                raise ValueError(f"worker name '{name}' is already taken; give every worker its own short name")
            after = worker.get("after") or []
            after = [after] if isinstance(after, str) else after
            plan[name] = {**worker, "name": name,
                          "after": list(dict.fromkeys(_sanitize_id(a).lower()[:24] for a in after))}
        for name, worker in plan.items():
            unknown = [a for a in worker["after"] if a not in plan]
            if unknown:
                raise ValueError(f"worker '{name}' waits for unknown worker '{unknown[0]}'; known: {', '.join(plan)}")
        ordered: dict[str, dict[str, Any]] = {}
        while len(ordered) < len(plan):
            ready = [n for n, w in plan.items() if n not in ordered and all(a in ordered for a in w["after"])]
            if not ready:
                raise ValueError("these workers wait for each other in a circle: "
                                 + ", ".join(n for n in plan if n not in ordered))
            ordered.update((n, plan[n]) for n in ready)
        return list(ordered.values())

    def set_step(self, swarm_id: str, name: str, step: str) -> None:
        """What a worker is doing now. Kept in memory: it changes too often to save each time."""
        rec = self._get_record(swarm_id)
        with rec.lock:
            member = rec.state.get("members", {}).get(name)
            if member is not None and member.get("step", "") != step[:160]:
                member["step"] = step[:160]
                rec.emit("status", self.get_status(swarm_id))

    def claim_file(self, swarm_id: str, name: str, path: str | Path, take: bool = True) -> str:
        """Give `path` to the first worker that writes it; returns the owner's name. take=False only looks."""
        rec = self._get_record(swarm_id)
        key = os.path.normcase(str(path))
        with rec.lock:
            return rec.owners.setdefault(key, name) if take else rec.owners.get(key, name)

    @staticmethod
    def _report_of(rec: _SwarmRecord, name: str) -> str:
        return next((str(m["text"]) for m in reversed(rec.board) if m.get("agent") == name), "")

    def _wait_for_workers(self, rec: _SwarmRecord, name: str, after: list[str]) -> str | None:
        """Block until the workers in `after` ended. Their reports, or None when `name` was killed."""
        members = rec.state["members"]
        with rec.lock:
            while any(not members[a].get("outcome") and not members[a].get("killed") for a in after):
                if members[name].get("killed"):
                    return None
                rec.cond.wait(timeout=1.0)
            if members[name].get("killed"):
                return None
            members[name].update(state="working", step="")
            parts = []
            for a in after:
                report = self._report_of(rec, a)[:4000] or "(no report)"
                failed = "" if members[a].get("outcome") == "done" else " FAILED: do not assume its work exists"
                parts.append(f"[{a}{failed}]\n{report}")
            rec.emit("status", self.get_status(rec.id))
        return "Reports from the workers you waited for:\n" + "\n\n".join(parts)

    def add_worker(
        self,
        swarm_id: str,
        name: str,
        brief: str,
        model: str = "",
        workspace: str = "inherit",
        n: int = 1,
        tasks: list[str] | None = None,
        fork: str | None = None,
        runner: Callable[[dict[str, Any]], Any] | None = None,
        can_write: bool = False,
        after: list[str] | None = None,
    ) -> dict[str, Any]:
        rec = self._get_record(swarm_id)
        after = list(after or [])
        for dep in after:
            if dep not in rec.state.get("members", {}):
                raise ValueError(f"worker '{name}' waits for unknown worker '{dep}'")
        base_name = _sanitize_id(name).lower()[:24]
        ws_mode = workspace if workspace in ("inherit", "share", "branch") else "inherit"

        specs: list[tuple[str, str]] = []
        if tasks and len(tasks) > 0:
            for idx, task_slice in enumerate(tasks, start=1):
                wname = f"{base_name}-{idx}"
                wbrief = f"{brief}\n\nAssigned slice: {task_slice}" if brief else str(task_slice)
                specs.append((wname, wbrief))
        elif n and int(n) > 1:
            for idx in range(1, int(n) + 1):
                specs.append((f"{base_name}-{idx}", brief))
        else:
            specs.append((base_name, brief))

        added: list[dict[str, Any]] = []
        spawn_jobs: list[dict[str, Any]] = []

        with rec.lock:
            base_ws = Path(rec.state.get("workspace") or ROOT)
            can_worktree = ws_mode in ("share", "branch") and _is_git_repo(base_ws)

            for wname, wbrief in specs:
                actual_mode = "inherit"
                actual_path = str(base_ws)
                if can_worktree:
                    wt_dir = rec.folder / "worktrees" / wname
                    ok_wt, res_wt = _create_git_worktree(base_ws, wt_dir, ws_mode, wname)
                    if ok_wt:
                        actual_mode = ws_mode
                        actual_path = res_wt

                member = {
                    "name": wname,
                    "role": "worker",
                    "model": str(model or ""),
                    "state": "working" if runner is not None and not after else "waiting",
                    "step": f"Waiting for {', '.join(after)}" if after else "",
                    "outcome": "",
                    "killed": False,
                    "task": wbrief,
                    "fork": fork or "",
                    "workspace_mode": actual_mode,
                    "workspace_path": actual_path,
                    "last_read_seq": int(rec.state.get("head", 0)),
                    "last_post_seq": 0,
                    "last_post_time": "",
                }
                rec.state.setdefault("members", {})[wname] = member
                added.append(self._member_view(member))
                spawn_jobs.append(
                    {
                        "swarm_id": rec.id,
                        "name": wname,
                        "brief": wbrief,
                        "model": str(model or ""),
                        "workspace_mode": actual_mode,
                        "workspace_path": actual_path,
                        "fork": fork or "",
                        "can_write": bool(can_write),
                    }
                )

            rec.save_state()
            rec.emit("status", self.get_status(swarm_id))

        # Post assignment brief(s) on the board
        posted_seqs: list[int] = []
        for wname, wbrief in specs:
            msg = self.post_message(swarm_id, "coordinator", f"@{wname} {wbrief}")
            posted_seqs.append(int(msg["seq"]))

        # Spawn background worker threads when a runner callable is provided
        if runner is not None:
            for job in spawn_jobs:
                wname = job["name"]

                def _worker_entry(worker_job: dict[str, Any] = job) -> None:
                    try:
                        if after:
                            reports = self._wait_for_workers(rec, worker_job["name"], after)
                            if reports is None:
                                return
                            worker_job = {**worker_job, "brief": f"{worker_job['brief']}\n\n{reports}"}
                        runner(worker_job)
                    except Exception as exc:
                        self.post_message(
                            swarm_id,
                            worker_job["name"],
                            f"@coordinator [failed] Worker error: {exc}",
                        )
                    finally:
                        with rec.lock:
                            m = rec.state.get("members", {}).get(worker_job["name"])
                            if m and not m.get("killed"):
                                said = self._report_of(rec, worker_job["name"]).removeprefix("@coordinator ")
                                m["outcome"] = "failed" if not said or said.startswith("[failed]") else "done"
                                m["state"] = "waiting"
                                m["step"] = ""
                                rec.cond.notify_all()
                                rec.save_state()
                                rec.emit("status", self.get_status(swarm_id))

                t = threading.Thread(
                    target=_worker_entry,
                    name=f"swarm-{rec.id}-{wname}",
                    daemon=True,
                )
                with rec.lock:
                    rec.threads[wname] = t
                t.start()

        return {
            "ok": True,
            "swarm_id": rec.id,
            "added": added,
            "seqs": posted_seqs,
        }

    def switch_model(self, swarm_id: str, name: str, model: str) -> dict[str, Any]:
        rec = self._get_record(swarm_id)
        with rec.lock:
            member = rec.state.get("members", {}).get(name)
            if member is None:
                return {"ok": False, "error": f"Unknown member: {name}"}
            old_model = member.get("model", "")
            member["model"] = str(model or "")
            rec.save_state()
            rec.emit("status", self.get_status(swarm_id))
            return {
                "ok": True,
                "name": name,
                "old_model": old_model,
                "model": member["model"],
            }

    def kill_worker(self, swarm_id: str, name: str) -> dict[str, Any]:
        rec = self._get_record(swarm_id)
        wt_to_clean: Path | None = None
        base_ws: Path | None = None
        with rec.lock:
            member = rec.state.get("members", {}).get(name)
            if member is None:
                return {"ok": False, "error": f"Unknown member: {name}"}
            member["killed"] = True
            member["state"] = "killed"
            if member.get("workspace_mode") in ("share", "branch") and member.get("workspace_path"):
                wt_to_clean = Path(member["workspace_path"])
                base_ws = Path(rec.state.get("workspace") or ROOT)
            rec.save_state()
            rec.cond.notify_all()
            rec.emit("status", self.get_status(swarm_id))

        if wt_to_clean is not None and base_ws is not None:
            _remove_git_worktree(base_ws, wt_to_clean)

        return {"ok": True, "swarm_id": rec.id, "name": name, "state": "killed"}

    # ------------------------------------------------------------------
    # Message board & synchronization
    # ------------------------------------------------------------------
    def post_message(self, swarm_id: str, agent: str, text: str) -> dict[str, Any]:
        rec = self._get_record(swarm_id)
        msg_text = str(text or "")
        mentions = _extract_mentions(msg_text)
        shots = _extract_screenshots(msg_text)
        now = _now_iso()

        with rec.lock:
            seq = int(rec.state.get("head", 0)) + 1
            rec.state["head"] = seq
            msg = {
                "seq": seq,
                "agent": str(agent or "coordinator"),
                "text": msg_text,
                "mentions": mentions,
                "time": now,
            }
            rec.board.append(msg)

            member = rec.state.get("members", {}).get(agent)
            if member is not None:
                member["last_post_seq"] = seq
                member["last_post_time"] = now
                member["last_read_seq"] = max(int(member.get("last_read_seq", 0)), seq)

            new_shots: list[dict[str, Any]] = []
            if shots:
                timeline = rec.state.setdefault("screenshots", [])
                for s in shots:
                    entry = {
                        "seq": seq,
                        "agent": str(agent or "coordinator"),
                        "path": s["path"],
                        "caption": s["caption"],
                        "url": s["url"],
                        "time": now,
                    }
                    timeline.append(entry)
                    new_shots.append(entry)

            rec.save_state()
            rec.save_board()
            rec.cond.notify_all()
            rec.emit("message", msg)
            for shot_entry in new_shots:
                rec.emit("screenshot", shot_entry)
            return msg

    def read_board(
        self,
        swarm_id: str,
        since: int | None = None,
        seqs: list[int] | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        rec = self._get_record(swarm_id)
        lim = max(1, min(500, int(limit or 20)))
        with rec.lock:
            head = int(rec.state.get("head", 0))
            if seqs is not None:
                want = {int(s) for s in seqs}
                msgs = [m for m in rec.board if int(m.get("seq", 0)) in want]
            elif since is not None:
                s_val = int(since)
                msgs = [m for m in rec.board if int(m.get("seq", 0)) > s_val][:lim]
            else:
                msgs = rec.board[-lim:]
            return {
                "swarm_id": rec.id,
                "head": head,
                "messages": list(msgs),
            }

    @staticmethod
    def _message_matches_agent(msg: dict[str, Any], agent: str, mentions_only: bool) -> bool:
        if msg.get("agent") == agent:
            return False
        if not mentions_only:
            return True
        mentions = {str(m).lower() for m in (msg.get("mentions") or [])}
        if not mentions:
            return False
        target = agent.lower()
        if target in mentions or "all" in mentions:
            return True
        # Match numbered group prefix, e.g., worker-1 matches @worker
        if "-" in target:
            prefix, suffix = target.rsplit("-", 1)
            if suffix.isdigit() and prefix in mentions:
                return True
        return False

    def swarm_wait(
        self,
        swarm_id: str,
        agent: str,
        since: int,
        mentions_only: bool = True,
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        rec = self._get_record(swarm_id)
        since_val = int(since or 0)
        deadline = time.monotonic() + max(0.05, float(timeout))

        with rec.lock:
            member = rec.state.get("members", {}).get(agent)
            if member is not None and not member.get("killed"):
                member["state"] = "waiting"
                rec.save_state()
                rec.emit("status", self.get_status(swarm_id))

            while True:
                if member is not None and member.get("killed"):
                    return {
                        "swarm_id": rec.id,
                        "head": int(rec.state.get("head", 0)),
                        "woken": False,
                        "killed": True,
                        "messages": [],
                    }
                newer = [m for m in rec.board if int(m.get("seq", 0)) > since_val]
                triggered = any(self._message_matches_agent(m, agent, mentions_only) for m in newer)
                if triggered:
                    if member is not None and not member.get("killed"):
                        member["state"] = "working"
                        member["last_read_seq"] = int(rec.state.get("head", 0))
                        rec.save_state()
                        rec.emit("status", self.get_status(swarm_id))
                    return {
                        "swarm_id": rec.id,
                        "head": int(rec.state.get("head", 0)),
                        "woken": True,
                        "messages": list(newer),
                    }
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return {
                        "swarm_id": rec.id,
                        "head": int(rec.state.get("head", 0)),
                        "woken": False,
                        "timeout": True,
                        "messages": list(newer),
                    }
                rec.cond.wait(timeout=remaining)

    # ------------------------------------------------------------------
    # Plan, screenshots, SSE subscription
    # ------------------------------------------------------------------
    def set_plan(self, swarm_id: str, plan_dict: dict[str, Any]) -> dict[str, Any]:
        rec = self._get_record(swarm_id)
        with rec.lock:
            rec.plan = dict(plan_dict or {})
            rec.plan["updated_at"] = _now_iso()
            rec.save_plan()
            rec.emit("plan", rec.plan)
            return {"ok": True, "swarm_id": rec.id, "plan": rec.plan}

    def get_plan(self, swarm_id: str) -> dict[str, Any]:
        rec = self._get_record(swarm_id)
        with rec.lock:
            return dict(rec.plan)

    def get_screenshots(self, swarm_id: str) -> list[dict[str, Any]]:
        rec = self._get_record(swarm_id)
        with rec.lock:
            return list(rec.state.get("screenshots") or [])

    def subscribe(self, swarm_id: str) -> queue.Queue[dict[str, Any]]:
        rec = self._get_record(swarm_id)
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=256)
        with rec.lock:
            rec.subscribers.append(q)
        return q

    def unsubscribe(self, swarm_id: str, q: queue.Queue[dict[str, Any]]) -> None:
        try:
            rec = self._get_record(swarm_id)
        except KeyError:
            return
        with rec.lock:
            if q in rec.subscribers:
                rec.subscribers.remove(q)


_SWARM_LOCK = threading.Lock()
_SWARM_INSTANCE: SwarmEngine | None = None


def get_swarm_engine() -> SwarmEngine:
    """Return the process-wide singleton ``SwarmEngine``."""
    global _SWARM_INSTANCE
    with _SWARM_LOCK:
        if _SWARM_INSTANCE is None:
            _SWARM_INSTANCE = SwarmEngine()
        return _SWARM_INSTANCE
