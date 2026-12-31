#!/usr/bin/env python3
"""Gemini Android Agent Service Bridge (Phone & Tablet — Termux Edition, v1.0).

Runs silently as a persistent Termux:Boot / runit background service on Android
Phone and Tablet devices, mirroring Windows `GeminiAgentService`:
- Single-instance `fcntl.flock` lock (zero duplicate daemons)
- Acquires `termux-wake-lock` so Android Doze does not kill background polling
- Polls its dedicated Google Drive bridge (`Gemini_Phone_Bridge` or
  `Gemini_Tablet_Bridge`) every 4s via `rclone`
- Publishes live `heartbeat.json` (Android model, battery %, storage, Shizuku,
  Termux:API, and local `Orion` port 8081 health)
- Executes policy-guarded device actions (`device_diagnostics`, `fs_*`,
  `shell_exec`, `termux_api`, `shizuku_exec`, `drive_sync_path`,
  `sync_backend`, `restart_backend`, `pipeline_batch`,
  `queue_batch_14mb_reels`, `batch_reel_status`, `video_prepare_drive`)
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

BRIDGE_VERSION = 1

DEVICE_BRIDGES: Dict[str, Dict[str, str]] = {
    "phone": {
        "folder_name": "My Drive/Gemini_Phone_Bridge",
        "root_id": "1pxcMIFB7I23MOykzgl_kE6vMbvxLXfIG",
        "inbox_id": "1o9p6fM-yJqO94pd0OxFGQ_r9dToUeGUk",
        "outbox_id": "1omZ9diRHtciopI5dUguO_kdR-6Bp24ph",
    },
    "tablet": {
        "folder_name": "My Drive/Gemini_Tablet_Bridge",
        "root_id": "1mhMbz2U0pPK4Dpi_VgREgVmxqZfHA2B4",
        "inbox_id": "1dxOiQNMpV1Mf73_25HMGqViMYHMr0rc6",
        "outbox_id": "1fS3Xb16RlAN9gwmho02znb5mogQDkYGM",
    },
}

ORION_DRIVE_ROOT_ID = os.environ.get("ORION_DRIVE_ROOT_ID", "1q2hczmoS6X6pP8F39yHborrO44XGIUdK")
RCLONE_REMOTE = os.environ.get("ORION_RCLONE_REMOTE", "gdrive:")
DEVICE_ROLE = os.environ.get("GEMINI_DEVICE_ROLE", "phone").strip().lower()
if DEVICE_ROLE not in DEVICE_BRIDGES:
    DEVICE_ROLE = "phone"

HOME = Path.home()
ROOT = Path(os.environ.get("ORION_ROOT") or (HOME / "Orion")).resolve()
BRIDGE_DIR = HOME / ".gemini_android_bridge"
INBOX_LOCAL = BRIDGE_DIR / "inbox"
OUTBOX_LOCAL = BRIDGE_DIR / "outbox"
POLICY_FILE = BRIDGE_DIR / "android_bridge_policy.json"
LOCK_FILE = BRIDGE_DIR / f"bridge_{DEVICE_ROLE}.lock"

PORT = int(os.environ.get("ORION_PORT", "8081"))
POLL_SEC = float(os.environ.get("GEMINI_ANDROID_POLL_SEC", "4.0"))
HEARTBEAT_EVERY_SEC = 45.0

_BLOCKED_PATH_FRAGMENTS = (
    "/system/", "/vendor/", "/proc/", "/sys/", ".ssh", ".aws", "rclone.conf", ".env",
    ".gemini_android_bridge", "android_bridge_policy.json",
)
_BLOCKED_EXACT_DIRS = ("/system", "/vendor", "/proc", "/sys")
DEFAULT_MAX_WRITE_BYTES = 2 * 1024 * 1024  # 2 MiB
MAX_MEMORY_CONTENT_BYTES = 65536
_CMD_CHAIN_SPLIT_RE = re.compile(r"(?:\r?\n|;|&&|\|\||\|)")

_BLOCKED_CMD_PATTERNS = [
    re.compile(p, re.IGNORECASE | re.MULTILINE)
    for p in (
        r"""\brm\b(?=[^\n;|&]*(?:\s-[a-zA-Z]*r[a-zA-Z]*\b|\s--recursive\b))(?=[^\n;|&]*(?:\s-[a-zA-Z]*f[a-zA-Z]*\b|\s--force\b))[^\n;|&]*\s+['"]?(?:/(?:[/.]*\*?['"]?|[\s;|&'"]|$)(?![a-zA-Z0-9_])|/sdcard(?:[/\*\s;|&'"]|$)|/storage/emulated/0(?:[/\*\s;|&'"]|$)|~(?:[/\s;|&'"]|$)|\$\{?HOME\}?\b)""",
        r"\bmkfs(?:\.[a-z0-9]+)?\b",
        r"\bdd\b[^\n;|&]*\bif=",
        r"\breboot\s+bootloader\b",
        r"\bfactory.?reset\b",
    )
]
_ALLOWED_TERMUX_API_CMDS = frozenset({
    "termux-battery-status",
    "termux-wifi-connectioninfo",
    "termux-clipboard-get",
    "termux-clipboard-set",
    "termux-notification",
    "termux-toast",
    "termux-open-url",
    "termux-tts-speak",
    "termux-volume",
    "termux-vibrate",
})


def _atomic_write_text(path: Path, content: str, encoding: str = "utf-8") -> None:
    """Write text atomically using a same-directory temp file + fsync + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = tmp.name
            tmp.write(content.encode(encoding))
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_path, str(path))
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _check_blocked_command(command: str) -> Optional[str]:
    """Check full command and each multiline/chained segment against blocked patterns."""
    norm = re.sub(r"\\\r?\n", " ", command or "")
    segments = [norm] + [seg.strip() for seg in _CMD_CHAIN_SPLIT_RE.split(norm) if seg.strip()]
    for seg in segments:
        for rx in _BLOCKED_CMD_PATTERNS:
            if rx.search(seg):
                return f"Blocked by Android safety policy ({rx.pattern})"
    return None


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _default_policy() -> Dict[str, Any]:
    return {
        "version": BRIDGE_VERSION,
        "device_role": DEVICE_ROLE,
        "allowed_roots": [
            str(HOME),
            str(ROOT),
            "/sdcard/Download",
            "/sdcard/Documents",
            "/sdcard/DCIM",
            "/sdcard/Orion",
            "/storage/emulated/0/Download",
            "/storage/emulated/0/Documents",
        ],
        "max_read_bytes": 65536,
        "max_write_bytes": DEFAULT_MAX_WRITE_BYTES,
        "max_exec_timeout_sec": 90,
    }


def _load_policy() -> Dict[str, Any]:
    BRIDGE_DIR.mkdir(parents=True, exist_ok=True)
    if not POLICY_FILE.is_file():
        _atomic_write_text(POLICY_FILE, json.dumps(_default_policy(), indent=2), encoding="utf-8")
    try:
        data = json.loads(POLICY_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            merged = _default_policy()
            merged.update(data)
            return merged
    except Exception:
        pass
    return _default_policy()


def _resolve_allowed_path(raw_path: str, *, allow_default: bool = True) -> Path:
    if "\x00" in str(raw_path or ""):
        raise PermissionError("Path contains null byte")
    if not raw_path or not str(raw_path).strip():
        if not allow_default:
            raise PermissionError("path is required")
        raw_path = str(ROOT)
    pol = _load_policy()
    p = Path(os.path.expanduser(raw_path))
    p = (ROOT / p).resolve() if not p.is_absolute() else p.resolve()
    low = str(p).lower()
    if low in _BLOCKED_EXACT_DIRS:
        raise PermissionError(f"Blocked system path: {p}")
    for frag in _BLOCKED_PATH_FRAGMENTS:
        if frag in low:
            raise PermissionError(f"Blocked path fragment '{frag}' in {p}")
    for root_str in pol.get("allowed_roots") or []:
        rp = Path(os.path.expanduser(str(root_str)))
        for cand in (str(rp).rstrip("/"), str(rp.resolve()).rstrip("/")):
            if not cand:
                continue
            if low == cand.lower() or low.startswith(cand.lower() + "/"):
                return p
    raise PermissionError(f"Path outside allowed Android roots: {p}")


def _run(cmd: List[str], *, cwd: Optional[Path] = None, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        timeout=timeout,
        encoding="utf-8",
        errors="replace",
    )


def _getprop(key: str) -> str:
    if not shutil.which("getprop"):
        return ""
    try:
        r = _run(["getprop", key], timeout=3)
        return (r.stdout or "").strip()
    except Exception:
        return ""


def _http_health() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/health", timeout=2.0) as resp:
            return resp.status == 200
    except Exception:
        return False


def _device_diagnostics() -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "ok": True,
        "bridge_version": BRIDGE_VERSION,
        "device_role": DEVICE_ROLE,
        "timestamp_iso": _utc_now(),
        "bridge_drive_folder": DEVICE_BRIDGES[DEVICE_ROLE]["folder_name"],
        "hostname": platform.node(),
        "android_model": _getprop("ro.product.model") or platform.machine(),
        "android_manufacturer": _getprop("ro.product.manufacturer"),
        "android_version": _getprop("ro.build.version.release"),
        "cpu_cores": os.cpu_count() or 1,
        "python": platform.python_version(),
        "rclone_available": bool(shutil.which("rclone")),
        "termux_api_available": bool(shutil.which("termux-battery-status")),
        "shizuku_rish_available": bool(shutil.which("rish") or (HOME / "rish").is_file()),
        "backend_healthy": _http_health(),
        "root": str(ROOT),
    }
    try:
        du = shutil.disk_usage(str(HOME))
        info["storage_free_gb"] = round(du.free / (1024 ** 3), 2)
        info["storage_total_gb"] = round(du.total / (1024 ** 3), 2)
    except OSError:
        pass
    if shutil.which("termux-battery-status"):
        try:
            b = _run(["termux-battery-status"], timeout=4)
            if b.returncode == 0 and b.stdout.strip():
                info["battery"] = json.loads(b.stdout)
        except Exception:
            pass
    return info


def _action_shell_exec(args: Dict[str, Any]) -> Dict[str, Any]:
    command = str(args.get("command") or "").strip()
    if not command:
        return {"ok": False, "error": "command is required"}
    blocked_err = _check_blocked_command(command)
    if blocked_err:
        return {"ok": False, "error": blocked_err}
    cwd = _resolve_allowed_path(str(args.get("cwd") or ROOT))
    if not cwd.is_dir():
        cwd = HOME
    pol = _load_policy()
    timeout = max(1, min(int(pol.get("max_exec_timeout_sec", 90)), int(args.get("timeout") or 60)))
    pr = _run(["bash", "-lc", command], cwd=cwd, timeout=timeout)
    return {
        "ok": pr.returncode == 0,
        "returncode": pr.returncode,
        "cwd": str(cwd),
        "stdout": (pr.stdout or "")[-8000:],
        "stderr": (pr.stderr or "")[-4000:],
    }


def _action_termux_api(args: Dict[str, Any]) -> Dict[str, Any]:
    tool = str(args.get("tool") or "").strip()
    if tool not in _ALLOWED_TERMUX_API_CMDS:
        return {"ok": False, "error": f"Tool not in allowlist: {tool}"}
    if not shutil.which(tool):
        return {"ok": False, "error": f"{tool} not installed (install termux-api package + Termux:API app)"}
    raw_extra = args.get("args")
    if raw_extra is None:
        extra = []
    elif isinstance(raw_extra, list):
        extra = [str(x) for x in raw_extra]
    else:
        return {"ok": False, "error": "args must be a list of strings"}
    pr = _run([tool, *extra], timeout=20)
    return {"ok": pr.returncode == 0, "tool": tool, "stdout": (pr.stdout or "")[-4000:], "stderr": (pr.stderr or "")[-2000:]}


def _action_shizuku_exec(args: Dict[str, Any]) -> Dict[str, Any]:
    rish = shutil.which("rish") or (str(HOME / "rish") if (HOME / "rish").is_file() else "")
    if not rish:
        return {"ok": False, "error": "Shizuku rish binary not found"}
    command = str(args.get("command") or "").strip()
    if not command:
        return {"ok": False, "error": "command is required"}
    blocked_err = _check_blocked_command(command)
    if blocked_err:
        return {"ok": False, "error": blocked_err}
    pr = _run([rish, "-c", command], timeout=30)
    return {"ok": pr.returncode == 0, "stdout": (pr.stdout or "")[-8000:], "stderr": (pr.stderr or "")[-4000:]}


def _action_drive_sync_path(args: Dict[str, Any]) -> Dict[str, Any]:
    if not shutil.which("rclone"):
        return {"ok": False, "error": "rclone not installed"}
    direction = str(args.get("direction") or "pull").strip().lower()
    if direction not in ("pull", "push"):
        return {"ok": False, "error": f"Invalid direction: {direction}"}
    local_target = _resolve_allowed_path(str(args.get("local_path") or ROOT))
    if local_target.is_symlink():
        return {"ok": False, "error": f"Destination path cannot be a symlink: {local_target}"}
    drive_file_id = str(args.get("drive_file_id") or "").strip()
    if drive_file_id:
        if direction != "pull":
            return {"ok": False, "error": "drive_file_id only supports direction='pull'"}
        if not _DRIVE_ID_RE.fullmatch(drive_file_id):
            return {"ok": False, "error": "Invalid drive_file_id"}
        if local_target.is_dir():
            return {"ok": False, "error": "local_path must be a file path when using drive_file_id"}
        local_target.parent.mkdir(parents=True, exist_ok=True)
        cmd = ["rclone", "backend", "copyid", "--", RCLONE_REMOTE, drive_file_id, str(local_target)]
        pr = _run(cmd, timeout=180)
        return {"ok": pr.returncode == 0, "direction": direction, "drive_file_id": drive_file_id, "local_path": str(local_target), "stderr": (pr.stderr or "")[-600:]}
    remote_rel = str(args.get("remote_path") or "").strip().replace("\\", "/").lstrip("/")
    folder_id = str(args.get("drive_folder_id") or ORION_DRIVE_ROOT_ID).strip()
    if not remote_rel or "\x00" in remote_rel or remote_rel.startswith("-") or ":" in remote_rel or ".." in remote_rel.split("/"):
        return {"ok": False, "error": "Invalid remote_path"}
    if not _DRIVE_ID_RE.fullmatch(folder_id):
        return {"ok": False, "error": "Invalid drive_folder_id"}
    is_file = bool(args.get("is_file")) or (bool(local_target.suffix) and not local_target.is_dir())
    verb = "copyto" if is_file else "copy"
    if direction == "push":
        cmd = ["rclone", verb, "--drive-root-folder-id", folder_id, "--", str(local_target), f"{RCLONE_REMOTE}{remote_rel}"]
    else:
        if is_file:
            local_target.parent.mkdir(parents=True, exist_ok=True)
        cmd = ["rclone", verb, "--drive-root-folder-id", folder_id, "--", f"{RCLONE_REMOTE}{remote_rel}", str(local_target)]
    pr = _run(cmd, timeout=180)
    return {"ok": pr.returncode == 0, "direction": direction, "local_path": str(local_target), "stderr": (pr.stderr or "")[-600:]}


def _action_sync_backend() -> Dict[str, Any]:
    if not shutil.which("rclone"):
        return {"ok": False, "error": "rclone not installed"}
    ROOT.mkdir(parents=True, exist_ok=True)
    cmd = [
        "rclone", "copy", RCLONE_REMOTE, str(ROOT),
        "--drive-root-folder-id", ORION_DRIVE_ROOT_ID,
        "--include", "/agent/adk_engine/**",
        "--include", "/agent/Task Agent pro/**",
        "--include", "/tools/server.py",
        "--include", "/tools/updater.py",
        "--include", "/scripts/*.sh",
        "--include", "/scripts/*.py",
        "--exclude", "**/__pycache__/**",
        "--exclude", "**/*.pyc",
        "--exclude", "**/*.bak*",
    ]
    pr = _run(cmd, timeout=120)
    return {"ok": pr.returncode == 0, "returncode": pr.returncode, "stderr": (pr.stderr or "")[-600:]}


_ALLOWED_HASH_ALGOS = frozenset({"sha256", "sha1", "md5", "sha512"})
_DRIVE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
_VIDEO_EXTS = frozenset({".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"})


def _default_task_agent_db_path() -> Path:
    tap_dir = ROOT / "agent" / "Task Agent pro"
    data_dir = "data"
    db_filename = "task_agent_pro.db"
    cfg_path = tap_dir / "config.json"
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(cfg, dict):
                data_dir = str(cfg.get("data_dir") or data_dir)
                db_filename = str(cfg.get("db_filename") or db_filename)
        except Exception:
            pass
    return tap_dir / data_dir / db_filename


def _action_health_report(args: Dict[str, Any]) -> Dict[str, Any]:
    """Return a unified device + storage + rclone + backend + synced Task Agent pro readiness summary."""
    diag = _device_diagnostics()
    rclone_bin = shutil.which("rclone") or ""
    storage_free = diag.get("storage_free_gb")
    storage_total = diag.get("storage_total_gb")
    storage_used_pct: Optional[float] = None
    if isinstance(storage_free, (int, float)) and isinstance(storage_total, (int, float)) and storage_total > 0:
        storage_used_pct = round(((storage_total - storage_free) / storage_total) * 100.0, 1)
    storage_ok = bool(isinstance(storage_free, (int, float)) and storage_free >= 0.5)

    tap_dir = ROOT / "agent" / "Task Agent pro"
    runner_exists = (tap_dir / "runner.py").is_file()
    engine_exists = (tap_dir / "engine.py").is_file()
    config_exists = (tap_dir / "config.json").is_file()
    db_path = _default_task_agent_db_path()
    tap_ready = bool(runner_exists and engine_exists)

    checks = {
        "storage_ok": storage_ok,
        "rclone_ready": bool(rclone_bin),
        "backend_healthy": bool(diag.get("backend_healthy")),
        "task_agent_pro_ready": tap_ready,
    }
    return {
        "ok": True,
        "bridge_version": BRIDGE_VERSION,
        "device_role": DEVICE_ROLE,
        "timestamp_iso": diag["timestamp_iso"],
        "ready": all(checks.values()),
        "checks": checks,
        "device": {
            "hostname": diag.get("hostname"), "android_model": diag.get("android_model"),
            "android_manufacturer": diag.get("android_manufacturer"), "android_version": diag.get("android_version"),
            "cpu_cores": diag.get("cpu_cores"), "python": diag.get("python"),
            "termux_api_available": diag.get("termux_api_available"), "shizuku_rish_available": diag.get("shizuku_rish_available"),
            "battery": diag.get("battery"),
        },
        "storage": {"free_gb": storage_free, "total_gb": storage_total, "used_pct": storage_used_pct, "ok": storage_ok},
        "rclone": {"available": bool(rclone_bin), "binary": rclone_bin, "remote": RCLONE_REMOTE, "bridge_drive_folder": diag.get("bridge_drive_folder")},
        "backend": {"healthy": bool(diag.get("backend_healthy")), "port": PORT, "root": str(ROOT), "root_exists": ROOT.is_dir()},
        "task_agent_pro": {
            "ready": tap_ready, "dir": str(tap_dir), "dir_exists": tap_dir.is_dir(),
            "runner_exists": runner_exists, "engine_exists": engine_exists, "config_exists": config_exists,
            "db_path": str(db_path), "db_exists": db_path.is_file(),
        },
    }


def _parse_finite_pos_float(val: Any, default: float = 10.0) -> float:
    if val is None or val == "" or isinstance(val, bool):
        return default
    try:
        f = float(val)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(f) or f <= 0:
        return default
    return f


def _parse_finite_ts(val: Any, default: float, *, strict: bool = True) -> Optional[float]:
    if val is None:
        return default
    if isinstance(val, bool):
        return None if strict else default
    try:
        f = float(val)
    except (TypeError, ValueError, OverflowError):
        return None if strict else default
    if not math.isfinite(f):
        return None if strict else default
    return f


def _action_memory_sync(args: Dict[str, Any]) -> Dict[str, Any]:
    """Safely export or import Task Agent pro SQLite memory entries under policy path containment."""
    mode = str(args.get("mode") or "export").strip().lower()
    if mode not in ("export", "import"):
        return {"ok": False, "error": f"Invalid memory_sync mode: {mode} (expected 'export' or 'import')"}

    raw_db = str(args.get("db_path") or "").strip()
    if raw_db and ".." in Path(raw_db.replace("\\", "/")).parts:
        return {"ok": False, "error": f"Path traversal not allowed in db_path: {raw_db}"}
    target_db = raw_db if raw_db else str(_default_task_agent_db_path())
    db_file = _resolve_allowed_path(target_db, allow_default=False)
    if db_file.is_dir():
        return {"ok": False, "error": f"db_path is a directory: {db_file}"}

    namespace = str(args.get("namespace") or "").strip()
    if mode == "export":
        if not db_file.is_file():
            return {"ok": False, "error": f"Memory database not found: {db_file}"}
        raw_limit = args.get("limit")
        if raw_limit is None or raw_limit == "":
            lim = 500
        elif isinstance(raw_limit, bool):
            return {"ok": False, "error": f"Invalid limit: {raw_limit}"}
        else:
            try:
                lim = max(1, min(1000, int(raw_limit)))
            except (TypeError, ValueError):
                return {"ok": False, "error": f"Invalid limit: {raw_limit}"}
        conn: Optional[sqlite3.Connection] = None
        try:
            conn = sqlite3.connect(str(db_file), timeout=10.0)
            conn.row_factory = sqlite3.Row
            tbl = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='memory_entries'").fetchone()
            if not tbl:
                return {"ok": True, "mode": "export", "db_path": str(db_file), "count": 0, "entries": []}
            if namespace:
                rows = conn.execute("SELECT * FROM memory_entries WHERE namespace = ? ORDER BY updated_at DESC LIMIT ?", (namespace, lim)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM memory_entries ORDER BY updated_at DESC LIMIT ?", (lim,)).fetchall()
            entries = []
            for r in rows:
                try:
                    tags = json.loads(r["tags_json"] or "[]")
                except Exception:
                    tags = []
                entries.append({
                    "memory_id": str(r["memory_id"]), "namespace": str(r["namespace"]),
                    "key": str(r["key"]), "content": str(r["content"]),
                    "tags": [str(x) for x in tags] if isinstance(tags, list) else [],
                    "created_at": _parse_finite_ts(r["created_at"], 0.0, strict=False),
                    "updated_at": _parse_finite_ts(r["updated_at"], 0.0, strict=False),
                })
            return {"ok": True, "mode": "export", "db_path": str(db_file), "count": len(entries), "entries": entries}
        except sqlite3.Error as exc:
            return {"ok": False, "mode": "export", "db_path": str(db_file), "error": f"Invalid or corrupt SQLite database: {exc}"}
        finally:
            if conn is not None:
                conn.close()

    raw_entries = args.get("entries")
    if not isinstance(raw_entries, list):
        return {"ok": False, "error": "entries must be a list of memory objects for mode='import'"}
    db_file.parent.mkdir(parents=True, exist_ok=True)
    conn = None
    try:
        conn = sqlite3.connect(str(db_file), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS memory_entries (
                memory_id TEXT PRIMARY KEY,
                namespace TEXT NOT NULL DEFAULT 'general',
                key TEXT NOT NULL,
                content TEXT NOT NULL,
                tags_json TEXT NOT NULL DEFAULT '[]',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                UNIQUE(namespace, key)
            )
            """
        )
        has_fts = bool(conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='memory_fts'").fetchone())
        imported = 0
        skipped = max(0, len(raw_entries) - 1000)
        now = time.time()
        for entry in raw_entries[:1000]:
            if not isinstance(entry, dict):
                skipped += 1
                continue
            key = entry.get("key")
            content = entry.get("content")
            if not isinstance(key, str) or not key.strip() or not isinstance(content, str):
                skipped += 1
                continue
            if len(content.encode("utf-8")) > MAX_MEMORY_CONTENT_BYTES:
                skipped += 1
                continue
            ns = namespace or (str(entry.get("namespace") or "general").strip() or "general")
            tags_raw = entry.get("tags") or []
            tags = [str(x).strip() for x in tags_raw if str(x).strip()] if isinstance(tags_raw, list) else []
            created_ts = _parse_finite_ts(entry.get("created_at"), now, strict=True)
            updated_ts = _parse_finite_ts(entry.get("updated_at"), now, strict=True)
            if created_ts is None or updated_ts is None:
                skipped += 1
                continue
            clean_key = key.strip()
            existing = conn.execute("SELECT memory_id FROM memory_entries WHERE namespace = ? AND key = ?", (ns, clean_key)).fetchone()
            if existing:
                mid = existing["memory_id"]
                conn.execute("UPDATE memory_entries SET content = ?, tags_json = ?, updated_at = ? WHERE memory_id = ?", (content, json.dumps(tags), updated_ts, mid))
            else:
                mid = str(entry.get("memory_id") or "").strip() or f"mem_{hashlib.sha256(f'{ns}:{clean_key}:{now}'.encode()).hexdigest()[:10]}"
                if conn.execute("SELECT 1 FROM memory_entries WHERE memory_id = ?", (mid,)).fetchone():
                    mid = f"mem_{hashlib.sha256(f'{ns}:{clean_key}:{now}:{imported}'.encode()).hexdigest()[:10]}"
                conn.execute(
                    "INSERT INTO memory_entries (memory_id, namespace, key, content, tags_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (mid, ns, clean_key, content, json.dumps(tags), created_ts, updated_ts),
                )
            if has_fts:
                conn.execute("DELETE FROM memory_fts WHERE memory_id = ?", (mid,))
                conn.execute("INSERT INTO memory_fts (memory_id, namespace, key, content) VALUES (?, ?, ?, ?)", (mid, ns, clean_key, content))
            imported += 1
        conn.commit()
        return {"ok": True, "mode": "import", "db_path": str(db_file), "imported": imported, "skipped": skipped}
    except sqlite3.Error as exc:
        return {"ok": False, "mode": "import", "db_path": str(db_file), "error": f"Invalid or corrupt SQLite database: {exc}"}
    finally:
        if conn is not None:
            conn.close()


def _action_file_hash(args: Dict[str, Any]) -> Dict[str, Any]:
    """Compute streaming SHA-256 (or allowed digest) of one or more workspace files."""
    algo = str(args.get("algorithm") or "sha256").strip().lower()
    if algo not in _ALLOWED_HASH_ALGOS:
        return {"ok": False, "error": f"Unsupported hash algorithm: {algo}"}

    def _hash_one(raw_p: str) -> Dict[str, Any]:
        p = _resolve_allowed_path(raw_p, allow_default=False)
        if not p.is_file():
            return {"ok": False, "path": str(p), "error": f"File not found: {p}"}
        h = hashlib.new(algo)
        with p.open("rb") as fh:
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                h.update(chunk)
        digest = h.hexdigest()
        out: Dict[str, Any] = {"ok": True, "path": str(p), "algorithm": algo, "digest": digest, "size_bytes": p.stat().st_size}
        if algo == "sha256":
            out["sha256"] = digest
        return out

    raw_paths = args.get("paths")
    if isinstance(raw_paths, list):
        if not raw_paths:
            return {"ok": False, "error": "paths must be a non-empty list"}
        items = []
        all_ok = True
        for rp in raw_paths[:50]:
            try:
                r = _hash_one(str(rp or ""))
            except Exception as exc:
                r = {"ok": False, "path": str(rp or ""), "error": str(exc)}
            items.append(r)
            if not r.get("ok"):
                all_ok = False
        return {"ok": all_ok, "algorithm": algo, "count": len(items), "results": items}
    return _hash_one(str(args.get("path") or ""))


def _action_task_agent_run(args: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke synced local Task Agent pro offline CLI in an isolated subprocess."""
    runner_path = ROOT / "agent" / "Task Agent pro" / "runner.py"
    if args.get("runner_path"):
        runner_path = _resolve_allowed_path(str(args["runner_path"]), allow_default=False)
    if not runner_path.is_file():
        return {"ok": False, "error": f"Task Agent pro runner not found at {runner_path}"}
    subcmd = str(args.get("subcommand") or "run").strip().lower()
    if subcmd not in ("run", "status", "self-test", "recover"):
        return {"ok": False, "error": f"Unsupported Task Agent pro subcommand: {subcmd}"}
    cwd = _resolve_allowed_path(str(args.get("workspace") or ROOT))
    cmd = [sys.executable, str(runner_path), "--workspace", str(cwd), subcmd]
    if subcmd == "run":
        goal = str(args.get("goal") or "").strip()
        if not goal:
            return {"ok": False, "error": "goal is required for task_agent_run subcommand 'run'"}
        if args.get("blueprint"):
            cmd.extend(["--blueprint", str(args["blueprint"])])
        if args.get("use_llm"):
            cmd.append("--llm")
        cmd.extend(["--", goal])
    elif subcmd == "recover":
        if args.get("report_only"):
            cmd.append("--report-only")
        if args.get("task_id"):
            cmd.extend(["--task-id", str(args["task_id"])])
    pol = _load_policy()
    timeout = max(5, min(int(pol.get("max_exec_timeout_sec", 90)), int(args.get("timeout") or 60)))
    run_cwd = cwd if cwd.is_dir() else (ROOT if ROOT.is_dir() else HOME)
    pr = _run(cmd, cwd=run_cwd, timeout=timeout)
    parsed = None
    raw_out = (pr.stdout or "").strip()
    if raw_out:
        try:
            parsed = json.loads(raw_out)
        except Exception:
            for line in reversed(raw_out.splitlines()):
                line_s = line.strip()
                if line_s.startswith("{") and line_s.endswith("}"):
                    try:
                        parsed = json.loads(line_s)
                        break
                    except Exception:
                        continue
    return {
        "ok": pr.returncode == 0 and (parsed.get("ok", True) if isinstance(parsed, dict) else True),
        "returncode": pr.returncode,
        "subcommand": subcmd,
        "result": parsed,
        "stdout": (pr.stdout or "")[-8000:] if parsed is None else "",
        "stderr": (pr.stderr or "")[-4000:],
    }


def _load_drive_bus(workspace: Path, *, sync_to_drive: bool = True) -> Any:
    """Import DriveBus from sibling/adk_engine/Task Agent pro paths."""
    import importlib.util
    candidates = [
        Path(__file__).resolve().parent / "drive_bus_fixed.py",
        ROOT / "agent" / "adk_engine" / "drive_bus.py",
        ROOT / "agent" / "Task Agent pro" / "drive_bus_fixed.py",
    ]
    for cand in candidates:
        if cand.is_file():
            spec = importlib.util.spec_from_file_location("orion_drive_bus", str(cand))
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                sys.modules.setdefault("orion_drive_bus", mod)
                cand_dir = str(cand.parent)
                if cand_dir not in sys.path:
                    sys.path.insert(0, cand_dir)
                spec.loader.exec_module(mod)
                return mod.DriveBus(workspace, sync_to_drive=sync_to_drive)
    raise ImportError("DriveBus module (drive_bus_fixed.py / drive_bus.py) not found")


def _load_media_compressor(cache_dir: Path) -> Any:
    import importlib.util
    candidates = [
        Path(__file__).resolve().parent / "media_compressor.py",
        ROOT / "agent" / "adk_engine" / "media_compressor.py",
        ROOT / "agent" / "Task Agent pro" / "media_compressor.py",
    ]
    for cand in candidates:
        if cand.is_file():
            spec = importlib.util.spec_from_file_location("orion_media_compressor", str(cand))
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                sys.modules.setdefault("orion_media_compressor", mod)
                spec.loader.exec_module(mod)
                return mod.get_media_compressor(cache_dir), mod.CompressionPolicy
    raise ImportError("media_compressor.py not found")


def _action_queue_batch_14mb_reels(args: Dict[str, Any]) -> Dict[str, Any]:
    """Queue a batch of >10 MB Drive-direct videos onto DriveBus from Android Termux."""
    videos = args.get("videos")
    if not isinstance(videos, list) or not videos:
        return {"ok": False, "error": "videos must be a non-empty list"}
    ws = _resolve_allowed_path(str(args.get("workspace") or ROOT))
    sync_flag = bool(args.get("sync_to_drive", True))
    bus = _load_drive_bus(ws, sync_to_drive=sync_flag)
    export_dir_raw = str(args.get("export_dir") or "").strip()
    export_dir = _resolve_allowed_path(export_dir_raw, allow_default=False) if export_dir_raw else None
    return bus.queue_batch_14mb_reels(
        videos,
        batch_id=str(args.get("batch_id") or "").strip(),
        style=str(args.get("style") or "minimalist_pinterest_flow").strip(),
        model=str(args.get("model") or "gemini-4-neon").strip(),
        goal_template=str(args.get("goal_template") or "").strip(),
        max_mb=_parse_finite_pos_float(args.get("max_mb"), 10.0),
        execute_locally=bool(args.get("execute_locally", False)),
        export_dir=export_dir,
    )


def _action_batch_reel_status(args: Dict[str, Any]) -> Dict[str, Any]:
    """Check aggregated DriveBus batch reel status from Android Termux."""
    ws = _resolve_allowed_path(str(args.get("workspace") or ROOT))
    sync_flag = bool(args.get("sync_to_drive", True))
    bus = _load_drive_bus(ws, sync_to_drive=sync_flag)
    return bus.batch_reel_status(
        batch_id=str(args.get("batch_id") or "").strip(),
        pull_remote=bool(args.get("pull_remote", sync_flag)),
    )


def _action_video_prepare_drive(args: Dict[str, Any]) -> Dict[str, Any]:
    """Download a Drive video by file_id and compress below max_mb (default 10 MB) on Android."""
    vid_id = str(args.get("drive_video_id") or args.get("file_id") or "").strip()
    if not _DRIVE_ID_RE.fullmatch(vid_id):
        return {"ok": False, "error": f"Invalid drive_video_id: {vid_id!r}"}
    raw_name = str(args.get("filename") or args.get("title") or "clip.mp4").strip()
    base_name = Path(raw_name.replace("\\", "/")).name
    safe_name = "".join(c if (c.isalnum() or c in "_-.") else "_" for c in base_name).lstrip(".") or "clip.mp4"
    if Path(safe_name).suffix.lower() not in _VIDEO_EXTS:
        return {"ok": False, "error": f"Unsupported video extension for {safe_name!r}"}

    ws = _resolve_allowed_path(str(args.get("workspace") or ROOT))
    cache_dir = ws / ".orion_media_cache"
    local_in = cache_dir / "drive_inputs" / f"{vid_id}_{safe_name}"
    local_in.parent.mkdir(parents=True, exist_ok=True)

    downloaded = False
    if not local_in.is_file() or local_in.stat().st_size == 0:
        if not shutil.which("rclone"):
            return {"ok": False, "error": "rclone not installed and video not cached locally"}
        pr = _run(["rclone", "backend", "copyid", "--", RCLONE_REMOTE, vid_id, str(local_in)], timeout=180)
        if pr.returncode != 0 or not local_in.is_file() or local_in.stat().st_size == 0:
            return {"ok": False, "error": f"rclone copyid failed: {(pr.stderr or '')[-400:]}"}
        downloaded = True

    max_mb = _parse_finite_pos_float(args.get("max_mb"), 10.0)
    comp, PolicyCls = _load_media_compressor(cache_dir)
    pol = PolicyCls(max_bytes=max(1024 * 1024, int(max_mb * 1024 * 1024)))
    cres = comp.ensure_under_limit(local_in, policy=pol)
    return {
        "ok": bool(cres.ok),
        "drive_video_id": vid_id,
        "filename": safe_name,
        "downloaded": downloaded,
        "source_path": str(local_in),
        "compression": cres.to_dict(),
    }


def dispatch_command(cmd: Dict[str, Any]) -> Dict[str, Any]:
    t0 = time.time()
    if not isinstance(cmd, dict):
        return {"ok": False, "error": "Command payload must be a JSON object", "device_role": DEVICE_ROLE, "elapsed_ms": 0.0, "completed_at": _utc_now()}
    action = str(cmd.get("action") or "").strip()
    args = cmd.get("args") if isinstance(cmd.get("args"), dict) else {}
    cmd_id = str(cmd.get("cmd_id") or f"mob_{int(t0)}")
    try:
        if action in ("status", "device_diagnostics", "system_diagnostics"):
            res = _device_diagnostics()
        elif action == "fs_list":
            p = _resolve_allowed_path(str(args.get("path") or ROOT))
            if not p.is_dir():
                res = {"ok": False, "error": f"Not a directory: {p}"}
            else:
                items = []
                for e in sorted(p.iterdir())[:200]:
                    try:
                        st = e.lstat()
                        is_sym = e.is_symlink()
                        is_d = (not is_sym) and e.is_dir()
                        items.append({"name": e.name, "type": "symlink" if is_sym else ("dir" if is_d else "file"), "size": 0 if is_d else st.st_size})
                    except OSError:
                        continue
                res = {"ok": True, "path": str(p), "count": len(items), "items": items}
        elif action == "fs_read":
            p = _resolve_allowed_path(str(args.get("path") or ""), allow_default=False)
            if not p.is_file():
                res = {"ok": False, "error": f"File not found: {p}"}
            else:
                max_b = int(_load_policy().get("max_read_bytes", 65536))
                with p.open("rb") as fh:
                    raw = fh.read(max_b)
                res = {"ok": True, "path": str(p), "content": raw.decode("utf-8", errors="replace")}
        elif action == "fs_write":
            p = _resolve_allowed_path(str(args.get("path") or ""), allow_default=False)
            raw_content = args.get("content")
            if not isinstance(raw_content, str):
                res = {"ok": False, "error": "content must be a string"}
            else:
                content_bytes = raw_content.encode("utf-8")
                max_w = int(_load_policy().get("max_write_bytes", DEFAULT_MAX_WRITE_BYTES))
                if len(content_bytes) > max_w:
                    res = {"ok": False, "error": f"Content size ({len(content_bytes)} bytes) exceeds max_write_bytes ({max_w})"}
                else:
                    _atomic_write_text(p, raw_content, encoding="utf-8")
                    res = {"ok": True, "path": str(p), "bytes_written": len(content_bytes)}
        elif action == "fs_mkdir":
            p = _resolve_allowed_path(str(args.get("path") or ""), allow_default=False)
            p.mkdir(parents=True, exist_ok=True)
            res = {"ok": True, "path": str(p)}
        elif action == "shell_exec":
            res = _action_shell_exec(args)
        elif action == "termux_api":
            res = _action_termux_api(args)
        elif action == "shizuku_exec":
            res = _action_shizuku_exec(args)
        elif action == "drive_sync_path":
            res = _action_drive_sync_path(args)
        elif action == "sync_backend":
            res = _action_sync_backend()
        elif action == "health_report":
            res = _action_health_report(args)
        elif action == "memory_sync":
            res = _action_memory_sync(args)
        elif action == "file_hash":
            res = _action_file_hash(args)
        elif action == "task_agent_run":
            res = _action_task_agent_run(args)
        elif action == "queue_batch_14mb_reels":
            res = _action_queue_batch_14mb_reels(args)
        elif action == "batch_reel_status":
            res = _action_batch_reel_status(args)
        elif action == "video_prepare_drive":
            res = _action_video_prepare_drive(args)
        elif action == "pipeline_batch":
            if not isinstance(args.get("steps"), list):
                res = {"ok": False, "error": "steps must be a list", "steps_run": 0, "results": []}
            else:
                steps = args["steps"]
                max_steps = 25
                outs: List[Dict[str, Any]] = []
                all_ok = True
                for i, st in enumerate(steps[:max_steps], start=1):
                    if not isinstance(st, dict):
                        outs.append({"ok": False, "error": f"Step {i} must be an object", "cmd_id": f"{cmd_id}_s{i}"})
                        all_ok = False
                        break
                    if str(st.get("action") or "").strip() == "pipeline_batch":
                        outs.append({"ok": False, "error": "Nested pipeline_batch is not allowed", "cmd_id": f"{cmd_id}_s{i}"})
                        all_ok = False
                        if st.get("stop_on_error", True):
                            break
                        continue
                    step_args = st.get("args") if isinstance(st.get("args"), dict) else {}
                    sr = dispatch_command({"cmd_id": f"{cmd_id}_s{i}", "action": st.get("action"), "args": step_args})
                    outs.append(sr)
                    if not sr.get("ok"):
                        all_ok = False
                        if st.get("stop_on_error", True):
                            break
                res = {
                    "ok": all_ok,
                    "steps_run": len(outs),
                    "total_steps_requested": len(steps),
                    "truncated": len(steps) > max_steps,
                    "results": outs,
                }
        else:
            res = {"ok": False, "error": f"Unknown Android bridge action: {action}"}
    except Exception as exc:
        res = {"ok": False, "error": str(exc)}
    res.update({"action": action, "cmd_id": cmd_id, "device_role": DEVICE_ROLE, "elapsed_ms": round((time.time() - t0) * 1000, 2), "completed_at": _utc_now()})
    return res


def _upload_json(local_path: Path, outbox_id: str) -> None:
    if not shutil.which("rclone"):
        return
    _run(["rclone", "copyto", str(local_path), f"{RCLONE_REMOTE}{local_path.name}", "--drive-root-folder-id", outbox_id], timeout=45)


def run_daemon() -> None:
    BRIDGE_DIR.mkdir(parents=True, exist_ok=True)
    INBOX_LOCAL.mkdir(parents=True, exist_ok=True)
    OUTBOX_LOCAL.mkdir(parents=True, exist_ok=True)
    _load_policy()

    lock_fd = open(LOCK_FILE, "w", encoding="utf-8")
    try:
        fcntl.flock(lock_fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print(f"[android_drive_bridge] Already running for role={DEVICE_ROLE}; exiting.")
        return

    if shutil.which("termux-wake-lock"):
        try:
            _run(["termux-wake-lock"], timeout=5)
        except Exception:
            pass

    cfg = DEVICE_BRIDGES[DEVICE_ROLE]
    inbox_id = cfg["inbox_id"]
    outbox_id = cfg["outbox_id"]
    last_hb = 0.0

    print(f"[android_drive_bridge] Started v{BRIDGE_VERSION} role={DEVICE_ROLE} folder={cfg['folder_name']} poll={POLL_SEC}s")
    while True:
        now = time.time()
        if now - last_hb >= HEARTBEAT_EVERY_SEC:
            try:
                hb_path = OUTBOX_LOCAL / "heartbeat.json"
                _atomic_write_text(hb_path, json.dumps(_device_diagnostics(), indent=2), encoding="utf-8")
                _upload_json(hb_path, outbox_id)
            except Exception:
                pass
            last_hb = now

        if shutil.which("rclone"):
            try:
                _run(["rclone", "move", RCLONE_REMOTE, str(INBOX_LOCAL), "--drive-root-folder-id", inbox_id, "--include", "*.json"], timeout=45)
            except Exception:
                pass

        for jf in sorted(INBOX_LOCAL.glob("*.json")):
            try:
                cmd = json.loads(jf.read_text(encoding="utf-8"))
                out = dispatch_command(cmd)
                safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", str(cmd.get("cmd_id") or jf.stem))
                res_path = OUTBOX_LOCAL / f"{safe_id}_result.json"
                _atomic_write_text(res_path, json.dumps(out, indent=2), encoding="utf-8")
                _upload_json(res_path, outbox_id)
            except Exception as exc:
                err_path = OUTBOX_LOCAL / f"{jf.stem}_error.json"
                _atomic_write_text(err_path, json.dumps({"ok": False, "error": str(exc)}, indent=2), encoding="utf-8")
                _upload_json(err_path, outbox_id)
            finally:
                try:
                    jf.unlink()
                except OSError:
                    pass

        time.sleep(POLL_SEC)


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        r = dispatch_command({"cmd_id": "selftest_1", "action": "device_diagnostics", "args": {}})
        assert r.get("ok") is True
        print(json.dumps(r, indent=2))
    else:
        run_daemon()
