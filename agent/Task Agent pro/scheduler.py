"""Offline Autonomous Scheduler & Folder-Watch Trigger Daemon for Task Agent pro.

Runs 100% locally in the background without any cloud or model dependency:
- `interval`: executes a task goal every N seconds
- `once`: executes a task goal once at a scheduled epoch timestamp
- `watch_folder`: watches a local directory for new/modified files and fires a task
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engine import TaskAgentPro


class OfflineScheduler:
    """Background trigger loop backed by TaskAgentStore SQLite persistence."""

    def __init__(self, agent: TaskAgentPro, poll_sec: Optional[float] = None) -> None:
        self.agent = agent
        self.poll_sec = max(0.5, float(poll_sec or agent.config.get("scheduler_poll_sec") or 3.0))
        self._stop_evt = threading.Event()
        self._lifecycle_lock = threading.Lock()
        self._tick_lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._watch_state: Dict[str, Dict[str, Tuple[int, int]]] = {}

    def add_interval_trigger(self, name: str, goal: str, interval_sec: float) -> Dict[str, Any]:
        sec = max(5.0, float(interval_sec))
        return self.agent.store.create_trigger(
            name=name,
            kind="interval",
            goal=goal,
            workspace=str(self.agent.workspace),
            config={"interval_sec": sec},
            next_run_at=time.time() + sec,
        )

    def add_once_trigger(self, name: str, goal: str, delay_sec: float) -> Dict[str, Any]:
        return self.agent.store.create_trigger(
            name=name,
            kind="once",
            goal=goal,
            workspace=str(self.agent.workspace),
            config={"delay_sec": max(0.0, float(delay_sec))},
            next_run_at=time.time() + max(0.0, float(delay_sec)),
        )

    def add_folder_watch_trigger(self, name: str, folder: str, goal: str, glob_pattern: str = "*") -> Dict[str, Any]:
        return self.agent.store.create_trigger(
            name=name,
            kind="watch_folder",
            goal=goal,
            workspace=str(self.agent.workspace),
            config={"folder": folder, "glob": glob_pattern},
            next_run_at=time.time(),
        )

    def tick(self) -> List[Dict[str, Any]]:
        """Run one synchronous evaluation pass over all enabled offline triggers."""
        with self._tick_lock:
            fired: List[Dict[str, Any]] = []
            for tr in self.agent.store.list_triggers(enabled_only=True):
                if self._stop_evt.is_set():
                    break
                now = time.time()
                kind = tr["kind"]
                cfg = tr["config"]
                tid = tr["trigger_id"]

                if kind == "interval":
                    if tr["next_run_at"] is not None and now >= float(tr["next_run_at"]):
                        raw_interval = cfg.get("interval_sec")
                        interval = max(0.1, float(60.0 if raw_interval is None else raw_interval))
                        res: Dict[str, Any] = {"ok": False}
                        try:
                            res = self.agent.run_task(tr["goal"])
                        except Exception as exc:
                            res = {"ok": False, "error": str(exc)}
                        finally:
                            after = time.time()
                            next_due = float(tr["next_run_at"]) + interval
                            if next_due <= after:
                                missed = int((after - next_due) // interval) + 1
                                next_due += missed * interval
                            self.agent.store.mark_trigger_ran(tid, next_run_at=next_due)
                        fired.append({"trigger_id": tid, "name": tr["name"], "task_id": res.get("task_id"), "ok": res.get("ok")})

                elif kind == "once":
                    if tr["next_run_at"] is not None and now >= float(tr["next_run_at"]):
                        res = {"ok": False}
                        try:
                            res = self.agent.run_task(tr["goal"])
                        except Exception as exc:
                            res = {"ok": False, "error": str(exc)}
                        finally:
                            self.agent.store.mark_trigger_ran(tid, next_run_at=None, disable=True)
                        fired.append({"trigger_id": tid, "name": tr["name"], "task_id": res.get("task_id"), "ok": res.get("ok")})

                elif kind == "watch_folder":
                    ok_folder, folder, _ = self.agent.policy.check_path(str(cfg.get("folder") or "."))
                    if not ok_folder or not folder.is_dir():
                        continue
                    snap: Dict[str, Tuple[int, int]] = {}
                    for p in folder.glob(str(cfg.get("glob") or "*")):
                        ok_p, resolved_p, _ = self.agent.policy.check_path(p)
                        if not ok_p:
                            continue
                        try:
                            if resolved_p.is_file():
                                st = resolved_p.stat()
                                snap[str(resolved_p)] = (st.st_mtime_ns, st.st_size)
                        except OSError:
                            continue
                    prev = self._watch_state.get(tid)
                    self._watch_state[tid] = snap
                    if prev is not None and snap != prev:
                        changed = sorted(k for k, v in snap.items() if prev.get(k) != v)
                        if changed:
                            targets = changed if "{file}" in tr["goal"] else [changed[0]]
                            for target_file in targets:
                                goal = tr["goal"].replace("{file}", target_file)
                                res = {"ok": False}
                                try:
                                    res = self.agent.run_task(goal)
                                except Exception as exc:
                                    res = {"ok": False, "error": str(exc)}
                                finally:
                                    self.agent.store.mark_trigger_ran(tid, next_run_at=time.time())
                                fired.append({
                                    "trigger_id": tid,
                                    "name": tr["name"],
                                    "changed": [target_file] if "{file}" in tr["goal"] else changed,
                                    "task_id": res.get("task_id"),
                                    "ok": res.get("ok"),
                                })
            return fired

    def start_background(self) -> None:
        with self._lifecycle_lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_evt.clear()
            self._thread = threading.Thread(target=self._loop, name="task-agent-pro-scheduler", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        with self._lifecycle_lock:
            self._stop_evt.set()
            thread = self._thread
        if thread and thread is not threading.current_thread():
            thread.join(timeout=5.0)
            with self._lifecycle_lock:
                if self._thread is thread and not thread.is_alive():
                    self._thread = None

    def _loop(self) -> None:
        while not self._stop_evt.is_set():
            try:
                self.tick()
            except Exception:
                pass
            self._stop_evt.wait(self.poll_sec)
