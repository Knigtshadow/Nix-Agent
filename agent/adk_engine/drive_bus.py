"""Google Drive Message Bus (Server-Side Brain <-> Tablet/PC Edge Client) for Nix-Agent-2.

Uses `Nix-Agent-2/drive_bus/` on Google Drive as a lightweight, zero-cost, cross-device
command & telemetry queue:
  - `drive_bus/inbox/<job_id>.json`    : Enhanced prompt & task plan dispatched by client
  - `drive_bus/status/<job_id>.json`   : Live task/subtask group state polled every 3s ONLY while active
  - `drive_bus/outbox/<job_id>.json`   : Final verified output & artifact manifest
  - `drive_bus/batches/<batch_id>.json`: Batch reel manifest aggregating multi-video Drive-direct jobs

Includes:
  - `DriveBus` (Client + Worker): enhances prompt locally via `LocalPromptEnhancer` (with
    standalone Termux fallback), submits single or batch jobs to Drive bus, pulls `drive:`
    video inputs by file ID and compresses >10 MB inputs via `MediaCompressorEngine`, and
    triggers an automatic `HealerSubagent` whenever any subtask fails before marking complete.
  - `queue_batch_14mb_reels()` & `batch_reel_status()`: batch-queue 14+ MB Drive-direct reels
    when PC is off (via Android Termux or PC wake) and aggregate live batch progress.
  - `pull_code_updates()`: pulls code-only updates from Google Drive via rclone while protecting
    local `data/` and skipping heavy PC/archive folders.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

try:
    from .prompt_enhancer import LocalPromptEnhancer  # type: ignore
except ImportError:
    try:
        from prompt_enhancer import LocalPromptEnhancer  # type: ignore
    except ImportError:
        @dataclass
        class _FallbackPromptPlan:
            raw_prompt: str
            enhanced_prompt: str
            intent: str
            domains: List[str]
            groups: List[Dict[str, Any]]

            def to_dict(self) -> Dict[str, Any]:
                return {
                    "raw_prompt": self.raw_prompt,
                    "enhanced_prompt": self.enhanced_prompt,
                    "intent": self.intent,
                    "domains": list(self.domains),
                    "groups": list(self.groups),
                }

        class LocalPromptEnhancer:  # type: ignore[no-redef]
            """Standalone fallback enhancer for Termux / decoupled DriveBus execution."""

            def interpret_and_enhance(
                self,
                raw_prompt: str,
                context_files: Optional[List[str]] = None,
            ) -> _FallbackPromptPlan:
                text = str(raw_prompt or "").strip()
                low = text.lower()
                domains: List[str] = []
                if any(k in low for k in ("reel", "video", ".mp4", "montage", "tartous", "lufs")):
                    domains.append("video")
                if any(k in low for k in ("drive:", "rclone", "drive_direct")):
                    domains.append("drive")
                if not domains:
                    domains.append("general")
                intent = "viral_reel_production" if "video" in domains else "task_execution"
                ctx_note = f" [context_files={len(context_files or [])}]" if context_files else ""
                enhanced = f"{text}{ctx_note}"
                groups = [
                    {
                        "id": "grp_plan",
                        "title": "Plan & Validate Inputs",
                        "status": "pending",
                        "subtasks": [
                            {"id": "sub_validate", "title": "Validate Drive inputs & constraints", "domain": domains[0], "status": "pending"}
                        ],
                    },
                    {
                        "id": "grp_execute",
                        "title": "Execute Core Pipeline",
                        "status": "pending",
                        "subtasks": [
                            {"id": "sub_exec", "title": "Run ADK / Reel production pipeline", "domain": domains[0], "status": "pending"}
                        ],
                    },
                    {
                        "id": "grp_verify",
                        "title": "Verify & Package Outputs",
                        "status": "pending",
                        "subtasks": [
                            {"id": "sub_verify", "title": "Verify output specs & manifest", "domain": domains[0], "status": "pending"}
                        ],
                    },
                ]
                return _FallbackPromptPlan(
                    raw_prompt=text,
                    enhanced_prompt=enhanced,
                    intent=intent,
                    domains=domains,
                    groups=groups,
                )

try:
    from .media_compressor import CompressionPolicy, MediaCompressorEngine, get_media_compressor  # type: ignore
except ImportError:
    from media_compressor import CompressionPolicy, MediaCompressorEngine, get_media_compressor  # type: ignore


DEFAULT_DRIVE_FOLDER_ID = os.environ.get("NIX_GDRIVE_FOLDER_ID", "1q2hczmoS6X6pP8F39yHborrO44XGIUdK")
DEFAULT_RCLONE_REMOTE = os.environ.get("NIX_GDRIVE_REMOTE", "gdrive:")
ACTIVE_POLL_SECONDS = 3.0
_DRIVE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
_VIDEO_EXTS = frozenset({".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"})


def _safe_job_id(job_id: str) -> str:
    raw = str(job_id or "").strip()
    if not raw or raw in (".", "..") or "/" in raw or "\\" in raw or ".." in raw:
        raise ValueError(f"Invalid job_id: {job_id!r}")
    cleaned = "".join(c if (c.isalnum() or c in "_-.") else "_" for c in raw)
    if not cleaned or cleaned in (".", ".."):
        raise ValueError(f"Invalid job_id: {job_id!r}")
    return cleaned


def _safe_filename(name: str, default: str = "clip.mp4") -> str:
    base = Path(str(name or "").replace("\\", "/")).name.strip()
    if not base or base in (".", ".."):
        base = default
    cleaned = "".join(c if (c.isalnum() or c in "_-.") else "_" for c in base).lstrip(".")
    return cleaned or default


def _parse_drive_context_entry(entry: str) -> Optional[Tuple[str, str]]:
    """Parse `drive:<file_id>:<filename>` safely, returning (file_id, safe_filename) or None."""
    s = str(entry or "").strip()
    if not s.startswith("drive:"):
        return None
    parts = s.split(":", 2)
    if len(parts) < 2:
        return None
    file_id = parts[1].strip()
    if not _DRIVE_ID_RE.fullmatch(file_id):
        raise ValueError(f"Invalid Google Drive file_id in context entry: {entry!r}")
    fname = _safe_filename(parts[2] if len(parts) > 2 else "clip.mp4")
    return file_id, fname


_REMOTE_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def _safe_remote_prefix(remote: str) -> str:
    raw = str(remote or "").strip()
    name = raw.split(":", 1)[0].strip()
    if not name or name.startswith("-") or not _REMOTE_NAME_RE.fullmatch(name):
        raise ValueError(f"Invalid rclone remote: {remote!r}")
    return name + ":"


def _safe_remote_rel_path(rel_remote_path: str) -> str:
    rel = str(rel_remote_path or "").strip().replace("\\", "/").lstrip("/")
    if not rel or "\x00" in rel or rel.startswith("-") or ".." in rel.split("/"):
        raise ValueError(f"Invalid remote path: {rel_remote_path!r}")
    return rel


def _atomic_write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        tmp.replace(path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _read_json(path: Path) -> Optional[Dict[str, Any]]:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _rclone_available(remote: str = DEFAULT_RCLONE_REMOTE) -> bool:
    if not shutil.which("rclone"):
        return False
    try:
        name = _safe_remote_prefix(remote)
        res = subprocess.run(["rclone", "listremotes"], capture_output=True, text=True, timeout=5)
        return name in res.stdout.splitlines()
    except Exception:
        return False


def _rclone_push_file(local_path: Path, rel_remote_path: str, remote: str = DEFAULT_RCLONE_REMOTE, folder_id: str = DEFAULT_DRIVE_FOLDER_ID) -> bool:
    if not _DRIVE_ID_RE.fullmatch(str(folder_id or "").strip()):
        return False
    if not _rclone_available(remote):
        return False
    try:
        rem_prefix = _safe_remote_prefix(remote)
        rel = _safe_remote_rel_path(rel_remote_path)
        resolved_local = local_path.resolve()
        if not resolved_local.is_file() or local_path.is_symlink():
            return False
        subprocess.run(
            [
                "rclone",
                "copyto",
                f"--drive-root-folder-id={folder_id}",
                "--",
                str(resolved_local),
                f"{rem_prefix}{rel}",
            ],
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        )
        return True
    except Exception:
        return False


def _rclone_pull_file(rel_remote_path: str, local_path: Path, remote: str = DEFAULT_RCLONE_REMOTE, folder_id: str = DEFAULT_DRIVE_FOLDER_ID) -> bool:
    if not _DRIVE_ID_RE.fullmatch(str(folder_id or "").strip()):
        return False
    if local_path.is_symlink():
        return False
    if not _rclone_available(remote):
        return False
    local_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = local_path.parent / f".{local_path.name}.{os.getpid()}.{threading.get_ident()}.pull.tmp"
    try:
        rem_prefix = _safe_remote_prefix(remote)
        rel = _safe_remote_rel_path(rel_remote_path)
        subprocess.run(
            [
                "rclone",
                "copyto",
                f"--drive-root-folder-id={folder_id}",
                "--",
                f"{rem_prefix}{rel}",
                str(tmp.resolve()),
            ],
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        )
        if tmp.is_file():
            tmp.replace(local_path)
            return local_path.is_file()
        return False
    except Exception:
        return False
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _rclone_pull_by_id(file_id: str, local_path: Path, remote: str = DEFAULT_RCLONE_REMOTE, timeout: int = 180) -> bool:
    """Download a specific Google Drive file by its file ID using `rclone backend copyid`."""
    clean_id = str(file_id or "").strip()
    if not _DRIVE_ID_RE.fullmatch(clean_id):
        raise ValueError(f"Invalid Google Drive file_id: {file_id!r}")
    if local_path.is_symlink():
        raise ValueError(f"Destination path cannot be a symlink: {local_path}")
    if not _rclone_available(remote):
        return False
    rem_prefix = _safe_remote_prefix(remote)
    local_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = local_path.parent / f".{local_path.name}.{os.getpid()}.{threading.get_ident()}.copyid.tmp"
    try:
        subprocess.run(
            ["rclone", "backend", "copyid", "--", rem_prefix, clean_id, str(tmp.resolve())],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=True,
        )
        if tmp.is_file() and tmp.stat().st_size > 0:
            tmp.replace(local_path)
            return local_path.is_file() and local_path.stat().st_size > 0
        return False
    except Exception:
        return False
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


class DriveBus:
    """Manages local + Google Drive `drive_bus/{inbox,status,outbox,batches}` job queue & self-healing execution."""

    def __init__(self, workspace: str | Path, *, sync_to_drive: bool = True) -> None:
        self.workspace = Path(workspace).resolve()
        self.bus_dir = self.workspace / "drive_bus"
        self.inbox_dir = self.bus_dir / "inbox"
        self.status_dir = self.bus_dir / "status"
        self.outbox_dir = self.bus_dir / "outbox"
        self.batches_dir = self.bus_dir / "batches"
        for d in (self.inbox_dir, self.status_dir, self.outbox_dir, self.batches_dir):
            d.mkdir(parents=True, exist_ok=True)
        self.sync_to_drive = sync_to_drive
        self.enhancer = LocalPromptEnhancer()
        self.compressor = get_media_compressor(self.workspace / ".nix_media_cache")
        self._lock = threading.RLock()
        self._job_locks: Dict[str, threading.RLock] = {}

    def _get_job_lock(self, safe_id: str) -> threading.RLock:
        with self._lock:
            lk = self._job_locks.get(safe_id)
            if lk is None:
                lk = threading.RLock()
                self._job_locks[safe_id] = lk
            return lk

    @staticmethod
    def _safe_mtime(path: Path) -> float:
        try:
            return path.stat().st_mtime
        except OSError:
            return 0.0

    def status_summary(self) -> Dict[str, Any]:
        jobs = self.list_jobs(limit=20)
        active = [j for j in jobs if j.get("status") in ("queued", "running", "healing")]
        return {
            "ok": True,
            "bus_dir": str(self.bus_dir),
            "rclone_ready": _rclone_available(),
            "poll_interval_seconds": ACTIVE_POLL_SECONDS,
            "active_jobs": len(active),
            "total_jobs": len(jobs),
            "estimated_data_usage": "~1.2-2.4 MB/hr while active; 0 KB/hr when idle",
        }

    def list_jobs(self, limit: int = 20) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        candidates = sorted(self.status_dir.glob("*.json"), key=self._safe_mtime, reverse=True)[:limit]
        for p in candidates:
            rec = _read_json(p)
            if rec:
                out.append(rec)
        return out

    def get_job_status(self, job_id: str, *, pull_remote: bool = False) -> Optional[Dict[str, Any]]:
        safe_id = _safe_job_id(job_id)
        st_path = (self.status_dir / f"{safe_id}.json").resolve()
        st_path.relative_to(self.status_dir.resolve())
        with self._get_job_lock(safe_id):
            if pull_remote and self.sync_to_drive:
                _rclone_pull_file(f"drive_bus/status/{safe_id}.json", st_path)
            return _read_json(st_path)

    def _save_status(self, job_id: str, state: Dict[str, Any]) -> None:
        safe_id = _safe_job_id(job_id)
        with self._get_job_lock(safe_id):
            state["updated_at"] = time.time()
            st_path = (self.status_dir / f"{safe_id}.json").resolve()
            st_path.relative_to(self.status_dir.resolve())
            _atomic_write_json(st_path, state)
        if self.sync_to_drive:
            _rclone_push_file(st_path, f"drive_bus/status/{safe_id}.json")

    def submit_job(
        self,
        raw_prompt: str,
        *,
        origin: str = "tablet",
        context_files: Optional[List[str]] = None,
        execute_locally: bool = True,
        subtask_runner: Optional[Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Any]]] = None,
        batch_id: str = "",
        metadata: Optional[Dict[str, Any]] = None,
        job_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Enhance prompt locally, write job to drive_bus/inbox, push to Drive, and kick off worker."""
        plan = self.enhancer.interpret_and_enhance(raw_prompt, context_files=context_files)
        resolved_job_id = _safe_job_id(job_id) if job_id else f"job_{uuid.uuid4().hex[:10]}"
        now = time.time()
        plan_dict = plan.to_dict()
        job_payload: Dict[str, Any] = {
            "job_id": resolved_job_id,
            "origin": origin,
            "raw_prompt": plan.raw_prompt,
            "enhanced_prompt": plan.enhanced_prompt,
            "intent": plan.intent,
            "domains": list(plan.domains),
            "context_files": list(context_files or []),
            "groups": plan_dict.get("groups", []),
            "created_at": now,
        }
        if batch_id:
            job_payload["batch_id"] = _safe_job_id(batch_id)
        if metadata:
            job_payload["metadata"] = dict(metadata)

        inbox_path = self.inbox_dir / f"{resolved_job_id}.json"
        _atomic_write_json(inbox_path, job_payload)
        pushed = _rclone_push_file(inbox_path, f"drive_bus/inbox/{resolved_job_id}.json") if self.sync_to_drive else False

        initial_state: Dict[str, Any] = {
            "job_id": resolved_job_id,
            "origin": origin,
            "status": "queued",
            "raw_prompt": plan.raw_prompt,
            "enhanced_prompt": plan.enhanced_prompt,
            "domains": list(plan.domains),
            "context_files": list(context_files or []),
            "groups": plan_dict.get("groups", []),
            "active_group_id": "",
            "active_subtask_id": "",
            "artifacts": [],
            "summary": "",
            "drive_synced": pushed,
            "created_at": now,
            "updated_at": now,
        }
        if batch_id:
            initial_state["batch_id"] = job_payload["batch_id"]
        if metadata:
            initial_state["metadata"] = dict(metadata)
        self._save_status(resolved_job_id, initial_state)

        if execute_locally:
            t = threading.Thread(
                target=self.process_job,
                args=(resolved_job_id,),
                kwargs={"subtask_runner": subtask_runner},
                daemon=True,
            )
            t.start()

        return initial_state

    def _run_healer_subagent(
        self,
        state: Dict[str, Any],
        group: Dict[str, Any],
        sub: Dict[str, Any],
        error_msg: str,
        subtask_runner: Optional[Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Self-Healing Subagent triggered automatically whenever a subtask fails or is damaged."""
        sub["status"] = "healing"
        sub["healer_agent"] = "HealerSubagent"
        sub["error"] = error_msg
        try:
            if subtask_runner is not None:
                retry_res = subtask_runner(group, {**sub, "healing_attempt": 1, "previous_error": error_msg})
                if isinstance(retry_res, dict) and retry_res.get("ok"):
                    return {
                        "ok": True,
                        "healed_by": "HealerSubagent",
                        "resolution": str(retry_res.get("output") or retry_res.get("summary") or f"Recovered '{sub['title']}' on retry"),
                    }
                return {"ok": False, "healed_by": "HealerSubagent", "error": str((retry_res or {}).get("error") or error_msg)}
            if group.get("id") == "grp_execute":
                fb = self._execute_via_adk(
                    {**state, "enhanced_prompt": f"Recover failed step '{sub.get('title')}' after error: {error_msg[:200]}"},
                    sub,
                )
                if fb.get("ok"):
                    return {"ok": True, "healed_by": "HealerSubagent", "resolution": str(fb.get("summary") or "ADK recovery succeeded")}
                return {"ok": False, "healed_by": "HealerSubagent", "error": str(fb.get("error") or error_msg)}
        except Exception as heal_exc:
            return {"ok": False, "healed_by": "HealerSubagent", "error": str(heal_exc)}
        return {"ok": False, "healed_by": "HealerSubagent", "error": error_msg}

    @staticmethod
    def _normalize_groups(raw_groups: Any, fallback_groups: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not isinstance(raw_groups, list) or not raw_groups:
            return fallback_groups
        normalized: List[Dict[str, Any]] = []
        for g_idx, g in enumerate(raw_groups, start=1):
            if not isinstance(g, dict):
                continue
            gid = str(g.get("id") or f"grp_{g_idx}").strip() or f"grp_{g_idx}"
            gtitle = str(g.get("title") or gid)
            raw_subs = g.get("subtasks") if isinstance(g.get("subtasks"), list) else []
            subs: List[Dict[str, Any]] = []
            for s_idx, s in enumerate(raw_subs, start=1):
                if not isinstance(s, dict):
                    continue
                sid = str(s.get("id") or f"{gid}_sub_{s_idx}").strip() or f"{gid}_sub_{s_idx}"
                subs.append({
                    **s,
                    "id": sid,
                    "title": str(s.get("title") or sid),
                    "domain": str(s.get("domain") or "general"),
                    "status": str(s.get("status") or "pending"),
                })
            normalized.append({
                **g,
                "id": gid,
                "title": gtitle,
                "status": str(g.get("status") or "pending"),
                "subtasks": subs,
            })
        return normalized or fallback_groups

    def process_job(
        self,
        job_id: str,
        *,
        subtask_runner: Optional[Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Server-side worker: executes grouped tasks & subtasks via ADK + automatic HealerSubagent."""
        safe_id = _safe_job_id(job_id)
        with self._get_job_lock(safe_id):
            state = self.get_job_status(safe_id) or {}
            if not state:
                # Fallback: hydrate state from drive_bus/inbox/<job_id>.json if queued while PC was off
                inbox_path = self.inbox_dir / f"{safe_id}.json"
                inbox_rec = _read_json(inbox_path)
                if not inbox_rec and self.sync_to_drive:
                    _rclone_pull_file(f"drive_bus/inbox/{safe_id}.json", inbox_path)
                    inbox_rec = _read_json(inbox_path)
                if not inbox_rec:
                    return {"ok": False, "error": f"Job '{safe_id}' not found."}
                raw_ctx = inbox_rec.get("context_files")
                ctx_list = [str(x) for x in raw_ctx if x is not None] if isinstance(raw_ctx, list) else ([str(raw_ctx)] if isinstance(raw_ctx, str) and raw_ctx.strip() else [])
                raw_prompt_txt = str(inbox_rec.get("raw_prompt") or inbox_rec.get("enhanced_prompt") or "")
                plan = self.enhancer.interpret_and_enhance(raw_prompt_txt, context_files=ctx_list)
                raw_domains = inbox_rec.get("domains")
                domains_list = [str(x) for x in raw_domains if x is not None] if isinstance(raw_domains, list) and raw_domains else list(plan.domains)
                state = {
                    "job_id": safe_id,
                    "origin": str(inbox_rec.get("origin") or "drive_direct"),
                    "status": "queued",
                    "raw_prompt": raw_prompt_txt or plan.raw_prompt,
                    "enhanced_prompt": str(inbox_rec.get("enhanced_prompt") or plan.enhanced_prompt),
                    "domains": domains_list,
                    "context_files": ctx_list,
                    "groups": self._normalize_groups(inbox_rec.get("groups"), plan.to_dict().get("groups", [])),
                    "active_group_id": "",
                    "active_subtask_id": "",
                    "artifacts": [],
                    "summary": "",
                    "created_at": inbox_rec.get("created_at") or time.time(),
                }
                if inbox_rec.get("batch_id"):
                    try:
                        state["batch_id"] = _safe_job_id(str(inbox_rec["batch_id"]))
                    except ValueError:
                        pass
                if isinstance(inbox_rec.get("metadata"), dict):
                    state["metadata"] = dict(inbox_rec["metadata"])

            if not isinstance(state.get("groups"), list):
                state["groups"] = []
            else:
                state["groups"] = self._normalize_groups(state.get("groups"), [])

            state["status"] = "running"
            self._prepare_media_for_job(safe_id, state)
            self._save_status(safe_id, state)

            return self._execute_job_locked(safe_id, state, subtask_runner=subtask_runner)

    def _execute_job_locked(
        self,
        safe_id: str,
        state: Dict[str, Any],
        *,
        subtask_runner: Optional[Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        written_files: List[str] = []
        adk_summary = ""

        for grp in state.get("groups", []):
            grp["status"] = "running"
            state["active_group_id"] = grp["id"]
            self._save_status(safe_id, state)

            for sub in grp.get("subtasks", []):
                sub["status"] = "running"
                state["active_subtask_id"] = sub["id"]
                self._save_status(safe_id, state)

                try:
                    if subtask_runner is not None:
                        res = subtask_runner(grp, sub)
                    elif grp["id"] == "grp_execute":
                        res = self._execute_via_adk(state, sub)
                    else:
                        res = {"ok": True, "output": f"Completed: {sub['title']}"}

                    if not res.get("ok", True):
                        raise RuntimeError(str(res.get("error") or "Subtask verification failed"))

                    sub["status"] = "done"
                    sub["output"] = str(res.get("output") or res.get("summary") or "Completed")
                    for fp in (res.get("written_files") or []):
                        if str(fp) not in written_files:
                            written_files.append(str(fp))
                    if res.get("summary"):
                        adk_summary = str(res["summary"])
                except Exception as exc:
                    sub["status"] = "failed"
                    sub["error"] = str(exc)
                    self._save_status(safe_id, state)

                    heal = self._run_healer_subagent(state, grp, sub, str(exc), subtask_runner=subtask_runner)
                    self._save_status(safe_id, state)
                    if heal.get("ok"):
                        sub["status"] = "done"
                        sub["output"] = str(heal.get("resolution") or "Healed")
                    else:
                        sub["status"] = "failed"
                        grp["status"] = "failed"

                self._save_status(safe_id, state)

            if grp["status"] != "failed":
                grp["status"] = "done"
            self._save_status(safe_id, state)

        any_failed = any(g.get("status") == "failed" for g in state.get("groups", []))
        state["status"] = "failed" if any_failed else "done"
        state["active_group_id"] = ""
        state["active_subtask_id"] = ""
        state["artifacts"] = written_files
        state["summary"] = adk_summary or f"Completed {len(state.get('groups', []))} task group(s) via Nix ADK + Drive Bus."
        self._save_status(safe_id, state)

        outbox_path = self.outbox_dir / f"{safe_id}.json"
        _atomic_write_json(outbox_path, state)
        if self.sync_to_drive:
            _rclone_push_file(outbox_path, f"drive_bus/outbox/{safe_id}.json")
        return state

    def _execute_via_adk(self, state: Dict[str, Any], sub: Dict[str, Any]) -> Dict[str, Any]:
        """Run a real ADK Orchestrator pass for the core execution group."""
        try:
            from .base import AgentContext  # type: ignore
            from .agents import build_default_orchestrator  # type: ignore

            ctx = AgentContext(
                goal=str(state.get("enhanced_prompt") or state.get("raw_prompt") or ""),
                workspace=str(self.workspace),
                mode="tasks",
                permission_mode="turbo",
            )
            orch = build_default_orchestrator(max_iterations=1)
            res = orch.run(ctx)
            rd = res.to_dict() if hasattr(res, "to_dict") else {}
            return {
                "ok": bool(getattr(res, "ok", True)),
                "summary": str(rd.get("summary") or f"ADK {sub['domain']} completed."),
                "written_files": list(rd.get("written_files") or []),
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def stream_job_sse(self, job_id: str, *, poll_seconds: float = ACTIVE_POLL_SECONDS, max_wait_seconds: float = 600.0) -> Iterator[bytes]:
        """Stream live Drive Bus job status over SSE every 3 seconds ONLY while job is active."""
        deadline = time.time() + max_wait_seconds
        last_sig = ""
        while time.time() < deadline:
            st = self.get_job_status(job_id, pull_remote=True)
            if not st:
                yield f"event: error\ndata: {json.dumps({'error': f'Job {job_id} not found'})}\n\n".encode("utf-8")
                return
            sig = json.dumps(st, sort_keys=True, default=str)
            if sig != last_sig:
                last_sig = sig
                yield f"event: task_groups\ndata: {json.dumps(st, ensure_ascii=False, default=str)}\n\n".encode("utf-8")
            if st.get("status") in ("done", "failed", "cancelled"):
                yield f"event: complete\ndata: {json.dumps(st, ensure_ascii=False, default=str)}\n\n".encode("utf-8")
                return
            time.sleep(max(0.2, float(poll_seconds)))

    def pull_code_updates(self) -> Dict[str, Any]:
        """Pull code-only updates from Google Drive via rclone without overwriting local data/."""
        if not _rclone_available():
            return {"ok": False, "error": "rclone Google Drive remote not configured on this device."}
        rem_prefix = DEFAULT_RCLONE_REMOTE.split(":", 1)[0] + ":"
        cmd = [
            "rclone",
            "copy",
            rem_prefix,
            str(self.workspace),
            f"--drive-root-folder-id={DEFAULT_DRIVE_FOLDER_ID}",
            "--exclude", "node_modules/**",
            "--exclude", "electron-runtime/**",
            "--exclude", "__pycache__/**",
            "--exclude", "archive/**",
            "--exclude", "dist/**",
            "--exclude", "updates/**",
            "--exclude", "data/**",
            "--exclude", "drive_bus/**",
            "--exclude", "venv/**",
            "--exclude", ".venv/**",
            "--exclude", "frontend/**",
            "--exclude", "Frontend/**",
            "--exclude", "**/*.bak*",
            "--exclude", "**/*.gdoc",
            "--exclude", "**/*.gsheet",
        ]
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=90, check=True, creationflags=flags)
            return {"ok": True, "synced_at": time.time(), "output": (res.stdout or res.stderr)[-500:]}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def _prepare_media_for_job(self, job_id: str, state: Dict[str, Any]) -> None:
        """Fetch Drive-direct video inputs (by file ID) and compress any >10 MB video before ADK execution."""
        ctx_files = list(state.get("context_files") or [])
        prepared: List[str] = []
        comp_reports: List[Dict[str, Any]] = []
        media_downloads: List[Dict[str, Any]] = []

        meta_dict = state.get("metadata") if isinstance(state.get("metadata"), dict) else {}
        raw_max_mb = meta_dict.get("max_mb", 10.0)
        try:
            max_mb = float(raw_max_mb) if not isinstance(raw_max_mb, bool) else 10.0
        except (TypeError, ValueError):
            max_mb = 10.0
        if not math.isfinite(max_mb) or max_mb <= 0:
            max_mb = 10.0
        policy = CompressionPolicy(max_bytes=max(1024 * 1024, int(max_mb * 1024 * 1024)))

        def _on_comp_event(kind: str, payload: Dict[str, Any]) -> None:
            state["compressor_status"] = {"event": kind, **payload}
            if kind in ("compress_start", "compress_complete", "compress_error"):
                self._save_status(job_id, state)

        for entry in ctx_files:
            s = str(entry or "").strip()
            if not s:
                continue

            local_candidate: Optional[Path] = None
            if s.startswith("drive:"):
                parsed = _parse_drive_context_entry(s)
                if not parsed:
                    prepared.append(s)
                    continue
                file_id, fname = parsed
                drive_cache = self.workspace / ".nix_media_cache" / "drive_inputs" / f"{file_id}_{fname}"
                if drive_cache.is_file() and drive_cache.stat().st_size > 0:
                    media_downloads.append({"drive_video_id": file_id, "filename": fname, "local_path": str(drive_cache), "cached": True, "ok": True})
                    local_candidate = drive_cache
                elif self.sync_to_drive and _rclone_pull_by_id(file_id, drive_cache):
                    media_downloads.append({"drive_video_id": file_id, "filename": fname, "local_path": str(drive_cache), "cached": False, "ok": True})
                    local_candidate = drive_cache
                else:
                    media_downloads.append({"drive_video_id": file_id, "filename": fname, "local_path": "", "ok": False, "error": "rclone unavailable or Drive download failed"})
                    prepared.append(s)
                    continue
            else:
                p = Path(s)
                if p.is_file():
                    local_candidate = p
                else:
                    prepared.append(s)
                    continue

            if local_candidate is not None and local_candidate.suffix.lower() in _VIDEO_EXTS:
                res = self.compressor.ensure_under_limit(local_candidate, policy=policy, on_event=_on_comp_event)
                comp_reports.append(res.to_dict())
                prepared.append(res.output_path if res.ok and res.output_path else str(local_candidate))
            else:
                prepared.append(str(local_candidate))

        if media_downloads:
            state["media_downloads"] = media_downloads
        if comp_reports or media_downloads:
            state["context_files"] = prepared
        if comp_reports:
            state["compression_reports"] = comp_reports

    def submit_drive_direct_reel_job(
        self,
        goal: str,
        *,
        drive_video_id: str = "",
        drive_video_title: str = "",
        style: str = "minimalist_pinterest_flow",
        model: str = "gemini-4-neon",
        batch_id: str = "",
        max_mb: float = 10.0,
        source_size_mb: Optional[float] = None,
        execute_locally: bool = False,
        job_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Queue a Drive-direct viral reel production job with subject preservation & audio/visual baselines."""
        clean_id = str(drive_video_id or "").strip()
        if clean_id and not _DRIVE_ID_RE.fullmatch(clean_id):
            raise ValueError(f"Invalid Google Drive file_id: {drive_video_id!r}")
        safe_title = _safe_filename(drive_video_title or "clip.mp4") if drive_video_title else "clip.mp4"
        reel_spec = (
            f"{goal}\n\n"
            f"[REEL_CONSTRAINTS] style={style}; model={model}; resolution=1080x1920; "
            f"strict_subject_preservation=true; silence_threshold_sec=0.75; "
            f"spatial_separation_px=100; audio_lufs=-14.0; max_mb={max_mb:.2f}"
        )
        ctx = [f"drive:{clean_id}:{safe_title}"] if clean_id else []
        meta: Dict[str, Any] = {
            "drive_video_id": clean_id,
            "drive_video_title": safe_title,
            "style": style,
            "model": model,
            "resolution": "1080x1920",
            "strict_subject_preservation": True,
            "silence_threshold_sec": 0.75,
            "spatial_separation_px": 100,
            "audio_lufs": -14.0,
            "max_mb": float(max_mb),
        }
        if source_size_mb is not None:
            meta["source_size_mb"] = float(source_size_mb)
        return self.submit_job(
            reel_spec,
            origin="drive_direct",
            context_files=ctx,
            execute_locally=execute_locally,
            batch_id=batch_id,
            metadata=meta,
            job_id=job_id,
        )

    def queue_batch_14mb_reels(
        self,
        videos: List[Dict[str, Any]],
        *,
        batch_id: str = "",
        style: str = "minimalist_pinterest_flow",
        model: str = "gemini-4-neon",
        goal_template: str = "",
        max_mb: float = 10.0,
        execute_locally: bool = False,
        export_dir: Optional[str | Path] = None,
    ) -> Dict[str, Any]:
        """Queue a batch of >10 MB (e.g. 14.28 MB) Drive-direct videos for offline/Termux or PC-wake processing."""
        if not isinstance(videos, list) or not videos:
            raise ValueError("videos must be a non-empty list of video descriptors")

        resolved_batch_id = _safe_job_id(batch_id) if batch_id else f"batch_reels_{uuid.uuid4().hex[:8]}"
        export_path = Path(export_dir).resolve() if export_dir else None
        if export_path is not None:
            export_path.mkdir(parents=True, exist_ok=True)

        queued_jobs: List[Dict[str, Any]] = []
        job_ids: List[str] = []
        exported_files: List[str] = []

        for idx, item in enumerate(videos, start=1):
            if not isinstance(item, dict):
                raise ValueError(f"Video entry #{idx} must be an object")
            vid_id = str(item.get("drive_video_id") or item.get("file_id") or item.get("id") or "").strip()
            if not _DRIVE_ID_RE.fullmatch(vid_id):
                raise ValueError(f"Video entry #{idx} has invalid drive_video_id: {vid_id!r}")
            raw_title = str(item.get("title") or item.get("filename") or item.get("name") or f"clip_{idx}.mp4").strip()
            safe_title = _safe_filename(raw_title, default=f"clip_{idx}.mp4")
            size_mb = item.get("size_mb")
            item_style = str(item.get("style") or style).strip() or style
            item_model = str(item.get("model") or model).strip() or model
            custom_goal = str(item.get("goal") or "").strip()
            if not custom_goal:
                if goal_template:
                    custom_goal = goal_template.format(title=safe_title, file_id=vid_id, index=idx, batch_id=resolved_batch_id)
                else:
                    size_note = f" ({float(size_mb):.2f} MB)" if isinstance(size_mb, (int, float)) else ""
                    custom_goal = (
                        f"Produce viral 1080x1920 reel from Drive video '{safe_title}'{size_note} "
                        f"[{idx}/{len(videos)}] with automatic <{max_mb:.0f} MB pre-compression and strict subject preservation."
                    )

            custom_job_id = str(item.get("job_id") or "").strip() or f"{resolved_batch_id}_v{idx:02d}_{Path(safe_title).stem[:24]}"
            state = self.submit_drive_direct_reel_job(
                custom_goal,
                drive_video_id=vid_id,
                drive_video_title=safe_title,
                style=item_style,
                model=item_model,
                batch_id=resolved_batch_id,
                max_mb=max_mb,
                source_size_mb=float(size_mb) if isinstance(size_mb, (int, float)) else None,
                execute_locally=execute_locally,
                job_id=custom_job_id,
            )
            jid = state["job_id"]
            job_ids.append(jid)
            queued_jobs.append({
                "job_id": jid,
                "drive_video_id": vid_id,
                "title": safe_title,
                "size_mb": float(size_mb) if isinstance(size_mb, (int, float)) else None,
                "status": state.get("status", "queued"),
                "inbox_file": str(self.inbox_dir / f"{jid}.json"),
            })

            if export_path is not None:
                inbox_payload = _read_json(self.inbox_dir / f"{jid}.json")
                if inbox_payload is not None:
                    out_file = export_path / f"{jid}.json"
                    _atomic_write_json(out_file, inbox_payload)
                    exported_files.append(str(out_file))

        manifest: Dict[str, Any] = {
            "batch_id": resolved_batch_id,
            "created_at": time.time(),
            "style": style,
            "model": model,
            "max_mb": float(max_mb),
            "total_jobs": len(job_ids),
            "job_ids": job_ids,
            "videos": queued_jobs,
            "status": "queued",
        }
        manifest_path = self.batches_dir / f"{resolved_batch_id}.json"
        _atomic_write_json(manifest_path, manifest)
        if self.sync_to_drive:
            _rclone_push_file(manifest_path, f"drive_bus/batches/{resolved_batch_id}.json")

        return {
            "ok": True,
            "batch_id": resolved_batch_id,
            "total_jobs": len(job_ids),
            "job_ids": job_ids,
            "jobs": queued_jobs,
            "manifest_path": str(manifest_path),
            "exported_files": exported_files,
        }

    def batch_reel_status(self, batch_id: str = "", *, pull_remote: bool = False) -> Dict[str, Any]:
        """Return aggregated status for a Drive-direct batch reel run, or list all batches."""
        if not str(batch_id or "").strip():
            batches: List[Dict[str, Any]] = []
            for p in sorted(self.batches_dir.glob("*.json"), key=self._safe_mtime, reverse=True)[:20]:
                rec = _read_json(p)
                if rec and rec.get("batch_id"):
                    try:
                        batches.append(self.batch_reel_status(str(rec["batch_id"]), pull_remote=pull_remote))
                    except ValueError:
                        continue
            return {"ok": True, "count": len(batches), "batches": batches}

        safe_bid = _safe_job_id(batch_id)
        mpath = (self.batches_dir / f"{safe_bid}.json").resolve()
        mpath.relative_to(self.batches_dir.resolve())
        if pull_remote and self.sync_to_drive:
            _rclone_pull_file(f"drive_bus/batches/{safe_bid}.json", mpath)
        manifest = _read_json(mpath)
        if not manifest:
            if mpath.is_file():
                return {"ok": False, "batch_id": safe_bid, "error": f"Batch '{safe_bid}' manifest is corrupt or unreadable."}
            return {"ok": False, "batch_id": safe_bid, "error": f"Batch '{safe_bid}' not found."}

        raw_job_ids = manifest.get("job_ids")
        job_ids_list = raw_job_ids if isinstance(raw_job_ids, list) else []
        counts: Dict[str, int] = {"queued": 0, "running": 0, "healing": 0, "done": 0, "failed": 0, "cancelled": 0, "unknown": 0}
        job_summaries: List[Dict[str, Any]] = []
        all_artifacts: List[str] = []
        all_compression: List[Dict[str, Any]] = []

        for raw_jid in job_ids_list:
            jid_str = str(raw_jid or "").strip()
            try:
                safe_jid = _safe_job_id(jid_str)
            except ValueError:
                counts["unknown"] += 1
                job_summaries.append({"job_id": jid_str, "status": "unknown", "artifacts": [], "error": "Invalid job_id"})
                continue

            st_file = self.status_dir / f"{safe_jid}.json"
            st = self.get_job_status(safe_jid, pull_remote=pull_remote)
            if not st:
                corrupt_status = st_file.is_file()
                inbox_rec = _read_json(self.inbox_dir / f"{safe_jid}.json")
                st_name = "unknown" if corrupt_status else ("queued" if inbox_rec else "unknown")
                counts[st_name] += 1
                entry_summary: Dict[str, Any] = {"job_id": safe_jid, "status": st_name, "artifacts": []}
                if corrupt_status:
                    entry_summary["error"] = "Corrupt or unreadable status JSON"
                job_summaries.append(entry_summary)
                continue

            st_name = str(st.get("status") or "queued").lower()
            if st_name in counts:
                counts[st_name] += 1
            else:
                counts["unknown"] += 1
                st_name = "unknown"
            raw_arts = st.get("artifacts")
            arts = [str(a) for a in raw_arts if a is not None] if isinstance(raw_arts, list) else []
            for a in arts:
                if a not in all_artifacts:
                    all_artifacts.append(a)
            raw_comp = st.get("compression_reports")
            if isinstance(raw_comp, list):
                for cr in raw_comp:
                    if isinstance(cr, dict):
                        all_compression.append(cr)

            job_summaries.append({
                "job_id": safe_jid,
                "status": st_name,
                "active_group_id": st.get("active_group_id", ""),
                "active_subtask_id": st.get("active_subtask_id", ""),
                "artifacts": arts,
                "summary": st.get("summary", ""),
                "updated_at": st.get("updated_at"),
            })

        total = len(job_ids_list)
        if total == 0:
            overall = "empty"
        elif counts["running"] > 0 or counts["healing"] > 0:
            overall = "running"
        elif counts["done"] == total:
            overall = "done"
        elif counts["failed"] > 0 and counts["queued"] == 0 and counts["unknown"] == 0:
            overall = "failed"
        elif counts["done"] > 0 or counts["failed"] > 0 or counts["cancelled"] > 0:
            overall = "partial"
        elif counts["unknown"] == total:
            overall = "unknown"
        else:
            overall = "queued"

        progress_pct = round(((counts["done"] + counts["failed"]) / total) * 100.0, 1) if total > 0 else 0.0
        return {
            "ok": True,
            "batch_id": safe_bid,
            "overall_status": overall,
            "total_jobs": total,
            "progress_pct": progress_pct,
            "counts": counts,
            "artifacts": all_artifacts,
            "compression_reports": all_compression,
            "jobs": job_summaries,
        }


_BUS_INSTANCES: Dict[str, DriveBus] = {}
_BUS_LOCK = threading.Lock()


def get_drive_bus(workspace: str | Path) -> DriveBus:
    key = str(Path(workspace).resolve())
    with _BUS_LOCK:
        bus = _BUS_INSTANCES.get(key)
        if bus is None:
            bus = DriveBus(key)
            _BUS_INSTANCES[key] = bus
        return bus
