from __future__ import annotations

# --- SILENT_SUBPROCESS_PATCH ---
import subprocess as _sp_s
if hasattr(_sp_s, 'CREATE_NO_WINDOW'):
    _orig_popen = _sp_s.Popen
    class _SilentPopen(_orig_popen):
        def __init__(self, *a, **kw):
            kw['creationflags'] = kw.get('creationflags', 0) | _sp_s.CREATE_NO_WINDOW
            super().__init__(*a, **kw)
    _sp_s.Popen = _SilentPopen
# --- END_SILENT_SUBPROCESS_PATCH ---
#!/usr/bin/env python3
"""Nix-Agent-2 / Gemini Agent Service — Policy-Guarded Full-PC Autonomous Agent Bridge (v7 — Main Google Drive Root).

Runs silently as Windows SCM Service `GeminiAgentService` (`CREATE_NO_WINDOW`, 2s real-time
Drive inbox polling). Expands beyond Nix-Agent-2 to manage approved PC workspaces, system
diagnostics, developer/media toolchains, and multi-step autonomous pipelines under a local
user-editable `data/drive_bridge/bridge_policy.json`.

Allowed Actions:
  - status                  : Live PC heartbeat (GPU, RAM, CPU, port 8081 health, build_version)
  - system_diagnostics      : Full PC telemetry (all drives C:/D:, RAM, RTX GPU temp/VRAM, top processes)
  - fs_list                 : List directory entries inside any allowed_root
  - fs_read                 : Read text file (up to 64 KB) inside any allowed_root
  - fs_write                : Write text file inside any allowed_root (protects blocked paths)
  - fs_mkdir                : Create directory inside any allowed_root
  - fs_move                 : Move/rename file or folder within allowed_roots
  - project_exec            : Run allowlisted dev/media tools (python, pip, node, npm, npx, git,
                              ffmpeg, ffprobe, rclone, pytest) inside an approved cwd
  - pipeline_batch          : Execute a sequential multi-step list of allowlisted actions
  - sync_backend            : Pull latest Nix-Agent-2 backend/scripts from Drive
  - full_app_test_and_build : Full Nix-Agent-2 CI/CD sync + compile + restart + 5-endpoint test
  - py_compile_all          : Syntax check Nix-Agent-2 backend Python files
  - restart_backend         : Compile-check & restart tools/server.py on port 8081
  - stop_backend            : Stop tools/server.py
  - launch_electron         : Launch Electron desktop window
  - run_live_tests          : Probe all 5 ADK 2.0 HTTP endpoints on 127.0.0.1:8081
  - run_script              : Run an allowlisted .ps1 or .py script inside Nix-Agent-2/scripts/
  - self_reload_service     : Pull latest pc_drive_bridge.py, verify py_compile, and exit so NSSM restarts cleanly
"""


import json
import os
import platform
import py_compile
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
BRIDGE_DIR = ROOT / "data" / "drive_bridge"
INBOX_DIR = BRIDGE_DIR / "inbox"
OUTBOX_DIR = BRIDGE_DIR / "outbox"
PROCESSED_DIR = BRIDGE_DIR / "processed"
HEARTBEAT_FILE = BRIDGE_DIR / "heartbeat.json"
POLICY_FILE = BRIDGE_DIR / "bridge_policy.json"
PID_FILE = BRIDGE_DIR / "bridge.pid"

PORT = int(os.environ.get("NIX_PORT", "8081"))
POLL_SEC = float(os.environ.get("NIX_BRIDGE_POLL_SEC", "0.5"))
RCLONE_REMOTE = os.environ.get("NIX_RCLONE_REMOTE", "gdrive:")
DRIVE_ROOT_ID = os.environ.get("NIX_DRIVE_ROOT_ID", "1q2hczmoS6X6pP8F39yHborrO44XGIUdK")
# Primary bridge folders in Main Google Drive root (My Drive/Gemini_PC_Bridge)
DRIVE_BRIDGE_ROOT_ID = os.environ.get("NIX_DRIVE_BRIDGE_ROOT_ID", "1mwgUyP0yZ_ptYJYbwQFPIiZDGzJ2u8bz")
DRIVE_INBOX_ID = os.environ.get("NIX_DRIVE_INBOX_ID", "1T0CYbpnc_PXOlWs7bXD_4dJP9XNHYjbI")
DRIVE_OUTBOX_ID = os.environ.get("NIX_DRIVE_OUTBOX_ID", "1VeHMQo5GgaPpJi_LJf2RS5CVklvWYMJc")
# Legacy Nix-Agent-2 inbox kept as fallback so older callers never break
LEGACY_DRIVE_INBOX_ID = os.environ.get("NIX_LEGACY_DRIVE_INBOX_ID", "1NnUCbcs-ahqFWKzkwlgB0iZFUJj71PQd")

_WIN_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

_ALLOWED_EXEC_BINS = {
    "python", "python3", "pip", "pip3", "node", "npm", "npx",
    "git", "ffmpeg", "ffprobe", "rclone", "pytest", "nvidia-smi",
    "winget", "gh", "adb", "docker", "cmake", "robocopy", "tar", "curl",
}
_BLOCKED_PATH_FRAGMENTS = (
    "\\windows\\", "/windows/", "\\program files", "/program files",
    "\\programdata\\", ".ssh", ".aws", "rclone.conf", ".env", "ntuser.dat",
)

DEFAULT_POLICY: Dict[str, Any] = {
    "version": 7,
    "allowed_roots": [
        r"D:\AI projects",
        r"C:\Users\amr22\Desktop",
        r"C:\Users\amr22\Documents",
        r"C:\Users\amr22\Downloads",
        "E:\\",
    ],
    "max_read_bytes": 65536,
    "max_exec_timeout_sec": 120,
}


def _run_silent(cmd: List[str], **kwargs: Any) -> subprocess.CompletedProcess:
    """Run any child process with CREATE_NO_WINDOW on Windows so zero CMD flashes ever occur."""
    if os.name == "nt":
        kwargs["creationflags"] = int(kwargs.get("creationflags", 0)) | _WIN_NO_WINDOW
    return subprocess.run(cmd, **kwargs)


def _ensure_dirs() -> None:
    for d in (BRIDGE_DIR, INBOX_DIR, OUTBOX_DIR, PROCESSED_DIR):
        d.mkdir(parents=True, exist_ok=True)
    if not POLICY_FILE.is_file():
        try:
            POLICY_FILE.write_text(json.dumps(DEFAULT_POLICY, indent=2), encoding="utf-8")
        except Exception:
            pass


def _load_policy() -> Dict[str, Any]:
    try:
        if POLICY_FILE.is_file():
            data = json.loads(POLICY_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                merged = dict(DEFAULT_POLICY)
                merged.update(data)
                if int(data.get("version") or 0) < int(DEFAULT_POLICY["version"]):
                    existing_roots = list(data.get("allowed_roots") or [])
                    for r in DEFAULT_POLICY["allowed_roots"]:
                        if r not in existing_roots:
                            existing_roots.append(r)
                    merged["allowed_roots"] = existing_roots
                    merged["version"] = DEFAULT_POLICY["version"]
                    try:
                        POLICY_FILE.write_text(json.dumps(merged, indent=2), encoding="utf-8")
                    except Exception:
                        pass
                return merged
    except Exception:
        pass
    return dict(DEFAULT_POLICY)


def _resolve_allowed_path(raw_path: str) -> Path:
    """Resolve raw_path and enforce strict allowed_roots + blocked_path guardrails."""
    if not raw_path or not str(raw_path).strip():
        raise PermissionError("Empty path rejected.")
    p = Path(str(raw_path).strip()).resolve()
    low = str(p).lower()
    for bad in _BLOCKED_PATH_FRAGMENTS:
        if bad in low:
            raise PermissionError(f"Blocked protected path fragment '{bad}' in '{p}'.")
    pol = _load_policy()
    roots = [Path(r).resolve() for r in (pol.get("allowed_roots") or []) if r]
    # Always include Nix-Agent-2 ROOT itself
    if ROOT.resolve() not in roots:
        roots.append(ROOT.resolve())
    for r in roots:
        try:
            p.relative_to(r)
            return p
        except ValueError:
            continue
    raise PermissionError(f"Path '{p}' is outside allowed_roots in bridge_policy.json.")


BRIDGE_LOG_FILE = ROOT / "data" / "pc_bridge.log"


def _bridge_log(msg: str) -> None:
    try:
        BRIDGE_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with BRIDGE_LOG_FILE.open("a", encoding="utf-8") as fh:
            fh.write(f"[{ts}] {msg}\n")
    except Exception:
        pass


def _resolve_rclone_config() -> Optional[str]:
    """Locate rclone.conf even when running under Windows LocalSystem (Session 0)."""
    env_cfg = os.environ.get("RCLONE_CONFIG", "").strip()
    if env_cfg and Path(env_cfg).is_file():
        return env_cfg
    candidates = [
        Path.home() / "AppData" / "Roaming" / "rclone" / "rclone.conf",
        Path.home() / ".config" / "rclone" / "rclone.conf",
        Path(r"C:\Users\amr22\AppData\Roaming\rclone\rclone.conf"),
    ]
    users_root = Path(r"C:\Users")
    if os.name == "nt" and users_root.is_dir():
        try:
            for u in sorted(users_root.iterdir()):
                cand = u / "AppData" / "Roaming" / "rclone" / "rclone.conf"
                if cand not in candidates:
                    candidates.append(cand)
        except OSError:
            pass
    for c in candidates:
        try:
            if c.is_file() and c.stat().st_size > 0:
                return str(c)
        except OSError:
            continue
    return None


def _rclone_base_cmd() -> List[str]:
    cmd = ["rclone", "--contimeout", "10s", "--timeout", "20s", "--low-level-retries", "1", "--retries", "1"]
    cfg = _resolve_rclone_config()
    if cfg:
        cmd.extend(["--config", cfg])
    return cmd


def _has_rclone() -> bool:
    return bool(shutil.which("rclone"))


def _rclone_pull_inbox() -> None:
    if not _has_rclone():
        return
    for inbox_id in (DRIVE_INBOX_ID, LEGACY_DRIVE_INBOX_ID):
        if not inbox_id:
            continue
        try:
            r = _run_silent(
                _rclone_base_cmd() + ["move", RCLONE_REMOTE, str(INBOX_DIR), "--drive-root-folder-id", inbox_id, "--include", "*.json"],
                capture_output=True, text=True, timeout=25,
            )
            if r.returncode != 0 and (r.stderr or "").strip():
                _bridge_log(f"rclone pull ({inbox_id}) rc={r.returncode}: {(r.stderr or '').strip()[:240]}")
        except Exception as exc:
            _bridge_log(f"rclone pull ({inbox_id}) error: {exc}")


def _rclone_push_outbox_file(local_file: Path) -> bool:
    if not _has_rclone() or not local_file.is_file():
        return False
    try:
        r = _run_silent(
            _rclone_base_cmd() + ["copyto", str(local_file), f"{RCLONE_REMOTE}{local_file.name}", "--drive-root-folder-id", DRIVE_OUTBOX_ID],
            capture_output=True, text=True, timeout=30,
        )
        if r.returncode != 0:
            _bridge_log(f"rclone push ({local_file.name}) rc={r.returncode}: {(r.stderr or '').strip()[:240]}")
        return r.returncode == 0
    except Exception as exc:
        _bridge_log(f"rclone push ({local_file.name}) error: {exc}")
        return False


def _sync_backend_from_drive() -> Dict[str, Any]:
    if not _has_rclone():
        return {"ok": False, "error": "rclone not found in PATH"}
    cmd = _rclone_base_cmd() + [
        "copy", RCLONE_REMOTE, str(ROOT),
        "--drive-root-folder-id", DRIVE_ROOT_ID,
        "--include", "/agent/adk_engine/**",
        "--include", "/agent/Task Agent pro/**",
        "--include", "/agent/gemini_task_bridge.py",
        "--include", "/tools/server.py",
        "--include", "/tools/updater.py",
        "--include", "/electron/main.js",
        "--include", "/scripts/*.ps1",
        "--include", "/scripts/*.py",
    ]
    r = _run_silent(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    return {"ok": r.returncode == 0, "returncode": r.returncode, "stderr": (r.stderr or "")[-600:]}


def _http_get_json(path: str, timeout: float = 4.0) -> Dict[str, Any]:
    url = f"http://127.0.0.1:{PORT}{path}"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                data = json.loads(raw) if raw else {}
            except Exception:
                data = {"raw": raw[:300]}
            return {"ok": resp.status == 200, "status": resp.status, "data": data}
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")[:500]
        except Exception:
            pass
        return {"ok": False, "status": int(getattr(exc, "code", 500)), "error": str(exc), "body": body}
    except Exception as exc:
        return {"ok": False, "status": 0, "error": str(exc)}


def _probe_hardware() -> Dict[str, Any]:
    gpu_info = "unknown"
    has_nvenc = False
    has_cuda_onnx = False
    if shutil.which("nvidia-smi"):
        r = _run_silent(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.free,utilization.gpu,temperature.gpu,driver_version", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=8,
        )
        if r.returncode == 0 and (r.stdout or "").strip():
            gpu_info = r.stdout.strip()
            if shutil.which("ffmpeg"):
                fr = _run_silent(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=8)
                has_nvenc = "h264_nvenc" in (fr.stdout or "")
    try:
        import onnxruntime as ort  # type: ignore
        has_cuda_onnx = "CUDAExecutionProvider" in ort.get_available_providers()
    except Exception:
        pass
    return {
        "hostname": platform.node(),
        "os": f"{platform.system()} {platform.release()}",
        "cpu_cores": os.cpu_count() or 0,
        "python": platform.python_version(),
        "gpu": gpu_info,
        "has_nvenc": has_nvenc,
        "has_cuda_onnx": has_cuda_onnx,
    }


def _system_diagnostics() -> Dict[str, Any]:
    hw = _probe_hardware()
    disks: Dict[str, Dict[str, float]] = {}
    for drv in ("C:\\", "D:\\", "E:\\") if os.name == "nt" else ("/",):
        if Path(drv).exists():
            try:
                u = shutil.disk_usage(drv)
                disks[drv] = {
                    "total_gb": round(u.total / (1024 ** 3), 2),
                    "free_gb": round(u.free / (1024 ** 3), 2),
                    "used_pct": round((u.used / max(1, u.total)) * 100.0, 1),
                }
            except Exception:
                pass
    ram_info: Dict[str, Any] = {}
    top_procs: List[Dict[str, Any]] = []
    if os.name == "nt":
        ps = (
            "$os = Get-CimInstance Win32_OperatingSystem;"
            "$procs = Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 10 Name,Id,@{N='MemMB';E={[math]::Round($_.WorkingSet64/1MB,1)}};"
            "@{ram_total_gb=[math]::Round($os.TotalVisibleMemorySize/1MB,2);ram_free_gb=[math]::Round($os.FreePhysicalMemory/1MB,2);top_procs=$procs} | ConvertTo-Json -Depth 3"
        )
        r = _run_silent(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=12)
        if r.returncode == 0 and (r.stdout or "").strip():
            try:
                j = json.loads(r.stdout)
                ram_info = {"total_gb": j.get("ram_total_gb"), "free_gb": j.get("ram_free_gb")}
                tp = j.get("top_procs")
                top_procs = tp if isinstance(tp, list) else ([tp] if isinstance(tp, dict) else [])
            except Exception:
                pass
    return {
        "ok": True,
        "bridge_version": 6,
        "allowed_roots": _load_policy().get("allowed_roots", []),
        "hardware": hw,
        "ram": ram_info,
        "disks": disks,
        "top_processes": top_procs,
    }


def _fs_list(args: Dict[str, Any]) -> Dict[str, Any]:
    target = _resolve_allowed_path(str(args.get("path") or ROOT))
    if not target.is_dir():
        return {"ok": False, "error": f"Not a directory: {target}"}
    limit = max(1, min(int(args.get("limit") or 100), 300))
    items: List[Dict[str, Any]] = []
    for ent in sorted(target.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:limit]:
        try:
            st = ent.stat()
            items.append({
                "name": ent.name,
                "type": "dir" if ent.is_dir() else "file",
                "size": st.st_size if ent.is_file() else 0,
                "mtime": int(st.st_mtime),
            })
        except Exception:
            continue
    return {"ok": True, "path": str(target), "count": len(items), "items": items}


def _fs_read(args: Dict[str, Any]) -> Dict[str, Any]:
    target = _resolve_allowed_path(str(args.get("path") or ""))
    if not target.is_file():
        return {"ok": False, "error": f"File not found: {target}"}
    max_b = int(_load_policy().get("max_read_bytes", 65536))
    data = target.read_bytes()[:max_b]
    return {"ok": True, "path": str(target), "bytes_read": len(data), "content": data.decode("utf-8", errors="replace")}


def _fs_write(args: Dict[str, Any]) -> Dict[str, Any]:
    target = _resolve_allowed_path(str(args.get("path") or ""))
    content = str(args.get("content") or "")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return {"ok": True, "path": str(target), "bytes_written": len(content.encode("utf-8"))}


def _fs_mkdir(args: Dict[str, Any]) -> Dict[str, Any]:
    target = _resolve_allowed_path(str(args.get("path") or ""))
    target.mkdir(parents=True, exist_ok=True)
    return {"ok": True, "path": str(target)}


def _fs_move(args: Dict[str, Any]) -> Dict[str, Any]:
    src = _resolve_allowed_path(str(args.get("src") or ""))
    dst = _resolve_allowed_path(str(args.get("dst") or ""))
    if not src.exists():
        return {"ok": False, "error": f"Source not found: {src}"}
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    return {"ok": True, "src": str(src), "dst": str(dst)}



import re as _re

AUDIT_LOG = ROOT / "logs" / "bridge_audit.jsonl"

_HARD_BLOCK_SHELL_RE = [
    _re.compile(r"(?i)\b(format|diskpart|bcdedit|cipher\s+/w|vssadmin\s+delete)\b"),
    _re.compile(r"(?i)\b(reg\s+delete|remove-itemproperty)\b.*(hklm|hkcu\\software\\microsoft\\windows)"),
    _re.compile(r"(?i)\b(rm\s+-rf|del\s+/[fsq]+|rd\s+/[sq]+|remove-item\b.*-recurse)\b.*(c:\\windows|c:\\program\s+files|c:\\$|/$)"),
    _re.compile(r"(?i)\b(net\s+user|net\s+localgroup|takeown|set-mppreference|disable-windowsdefender)\b"),
    _re.compile(r"(?i)(invoke-expression|\biex\b|\|\s*(sh|bash|powershell|cmd))"),
    _re.compile(r"(?i)(rclone\.conf|\.ssh\\|\.aws\\|ntuser\.dat|sam\b|lsass|mimikatz)"),
]


def _append_audit(entry: Dict[str, Any]) -> None:
    try:
        AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
        with AUDIT_LOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _shell_exec(args: Dict[str, Any]) -> Dict[str, Any]:
    """Run guarded PowerShell or CMD command silently (CREATE_NO_WINDOW) inside an allowed_root."""
    shell_kind = str(args.get("shell") or "powershell").strip().lower()
    command = str(args.get("command") or "").strip()
    if not command:
        return {"ok": False, "error": "command is required"}
    for pat in _HARD_BLOCK_SHELL_RE:
        if pat.search(command):
            return {"ok": False, "error": f"Guardrail blocked unsafe shell pattern: {pat.pattern[:60]}"}
    cwd = _resolve_allowed_path(str(args.get("cwd") or ROOT))
    if not cwd.is_dir():
        return {"ok": False, "error": f"Invalid cwd: {cwd}"}
    timeout = max(5, min(int(args.get("timeout") or 60), int(_load_policy().get("max_exec_timeout_sec", 120))))
    if shell_kind == "cmd":
        argv = ["cmd.exe", "/c", command]
    else:
        argv = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command]
    r = _run_silent(argv, cwd=str(cwd), capture_output=True, text=True, timeout=timeout)
    return {
        "ok": r.returncode == 0,
        "shell": shell_kind,
        "cwd": str(cwd),
        "returncode": r.returncode,
        "stdout": (r.stdout or "")[-4000:],
        "stderr": (r.stderr or "")[-2000:],
    }


def _drive_sync_path(args: Dict[str, Any]) -> Dict[str, Any]:
    """Sync a specific file or directory between Google Drive and an approved local PC path."""
    if not _has_rclone():
        return {"ok": False, "error": "rclone not available"}
    direction = str(args.get("direction") or "pull").strip().lower()  # "pull" | "push"
    local_target = _resolve_allowed_path(str(args.get("local_path") or ""))
    remote_rel = str(args.get("remote_path") or "").strip().lstrip("/")
    folder_id = str(args.get("drive_folder_id") or "").strip()
    if folder_id.lower() in ("root", "main", "my_drive"):
        folder_id = ""
    if not remote_rel:
        return {"ok": False, "error": "remote_path is required"}
    if direction == "push":
        if not local_target.exists():
            return {"ok": False, "error": f"Local path not found: {local_target}"}
        verb = "copyto" if local_target.is_file() else "copy"
        cmd = ["rclone", verb, str(local_target), f"{RCLONE_REMOTE}{remote_rel}"]
    else:
        verb = "copyto" if args.get("is_file") else "copy"
        cmd = ["rclone", verb, f"{RCLONE_REMOTE}{remote_rel}", str(local_target)]
    if folder_id:
        cmd.extend(["--drive-root-folder-id", folder_id])
    r = _run_silent(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    return {"ok": r.returncode == 0, "direction": direction, "local_path": str(local_target), "returncode": r.returncode, "stderr": (r.stderr or "")[-800:]}


def _project_exec(args: Dict[str, Any]) -> Dict[str, Any]:
    cwd = _resolve_allowed_path(str(args.get("cwd") or ROOT))
    if not cwd.is_dir():
        return {"ok": False, "error": f"Invalid cwd: {cwd}"}
    argv = args.get("argv")
    if not isinstance(argv, list) or not argv:
        return {"ok": False, "error": "argv must be a non-empty list of strings"}
    bin_name = Path(str(argv[0])).stem.lower()
    if bin_name not in _ALLOWED_EXEC_BINS:
        return {"ok": False, "error": f"Executable '{argv[0]}' not in allowlist: {sorted(_ALLOWED_EXEC_BINS)}"}
    timeout = max(5, min(int(args.get("timeout") or 60), int(_load_policy().get("max_exec_timeout_sec", 120))))
    r = _run_silent([str(x) for x in argv], cwd=str(cwd), capture_output=True, text=True, timeout=timeout)
    return {
        "ok": r.returncode == 0,
        "cwd": str(cwd),
        "returncode": r.returncode,
        "stdout": (r.stdout or "")[-4000:],
        "stderr": (r.stderr or "")[-2000:],
    }


def _py_compile_all() -> Dict[str, Any]:
    targets: List[Path] = []
    for rel in ("tools/server.py", "tools/updater.py"):
        p = ROOT / rel
        if p.is_file():
            targets.append(p)
    adk_dir = ROOT / "agent" / "adk_engine"
    if adk_dir.is_dir():
        targets.extend(p for p in sorted(adk_dir.rglob("*.py")) if "__pycache__" not in p.parts)
    errors: List[str] = []
    for t in targets:
        try:
            py_compile.compile(str(t), doraise=True)
        except Exception as exc:
            errors.append(f"{t.relative_to(ROOT)}: {exc}")
    return {"ok": len(errors) == 0, "checked_files": len(targets), "errors": errors}


def _node_check_js() -> Dict[str, Any]:
    if not shutil.which("node"):
        return {"ok": True, "skipped": "node not in PATH"}
    checked: Dict[str, str] = {}
    all_ok = True
    for rel in ("electron/main.js", "frontend/app.js", "frontend/components.js"):
        p = ROOT / rel
        if p.is_file():
            r = _run_silent(["node", "--check", str(p)], capture_output=True, text=True, timeout=10)
            ok = r.returncode == 0
            checked[rel] = "PASS" if ok else (r.stderr or "FAIL")[:160]
            if not ok:
                all_ok = False
    return {"ok": all_ok, "files": checked}


def _stop_backend() -> Dict[str, Any]:
    killed = 0
    if os.name == "nt":
        ps = (
            "Get-CimInstance Win32_Process -Filter \"Name LIKE 'python%'\" | "
            "Where-Object { $_.CommandLine -match 'tools[\\\\/]+server\\.py' } | "
            "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; $_.ProcessId }"
        )
        r = _run_silent(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=15)
        killed = len([ln for ln in (r.stdout or "").splitlines() if ln.strip().isdigit()])
    else:
        r = _run_silent(["pkill", "-f", "tools/server.py"], capture_output=True, timeout=10)
        killed = 1 if r.returncode == 0 else 0
    return {"ok": True, "stopped_processes": killed}


def _restart_backend() -> Dict[str, Any]:
    comp = _py_compile_all()
    if not comp["ok"]:
        return {"ok": False, "stage": "py_compile", **comp}
    _stop_backend()
    env = dict(os.environ)
    env["NIX_HOST"] = "0.0.0.0"
    env["NIX_PORT"] = str(PORT)
    env["NIX_WORKSPACE"] = str(ROOT)
    env["NIX_AUTO_PULL_UPDATES"] = "1"
    kw: Dict[str, Any] = {
        "cwd": str(ROOT),
        "env": env,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200 | _WIN_NO_WINDOW
    else:
        kw["start_new_session"] = True
    proc = subprocess.Popen([sys.executable, "-u", str(ROOT / "tools" / "server.py")], **kw)
    for _ in range(35):
        time.sleep(0.35)
        h = _http_get_json("/api/health", timeout=1.5)
        if h.get("ok"):
            return {"ok": True, "pid": proc.pid, "port": PORT, "health": h.get("data", {})}
    return {"ok": False, "pid": proc.pid, "error": f"Server did not respond on port {PORT} within 12s"}


def _launch_electron() -> Dict[str, Any]:
    if not _http_get_json("/api/health", timeout=1.5).get("ok"):
        _restart_backend()
    candidates = [
        ROOT / "electron-runtime" / "electron.exe",
        ROOT / "node_modules" / ".bin" / "electron.cmd",
        ROOT / "node_modules" / "electron" / "dist" / "electron.exe",
    ]
    elec_bin = next((str(c) for c in candidates if c.is_file()), None) or shutil.which("electron") or shutil.which("electron.cmd")
    main_js = ROOT / "electron" / "main.js"
    if not main_js.is_file():
        return {"ok": False, "error": f"electron/main.js not found at {main_js}"}
    kw: Dict[str, Any] = {"cwd": str(ROOT), "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | _WIN_NO_WINDOW
    else:
        kw["start_new_session"] = True
    if elec_bin:
        p = subprocess.Popen([elec_bin, str(main_js)], **kw)
        return {"ok": True, "launched_via": elec_bin, "pid": p.pid}
    npx = shutil.which("npx") or shutil.which("npx.cmd")
    if npx:
        p = subprocess.Popen([npx, "--no-install", "electron", str(main_js)], **kw)
        return {"ok": True, "launched_via": "npx electron", "pid": p.pid}
    return {"ok": False, "error": "Electron binary not found"}


def _run_live_tests() -> Dict[str, Any]:
    endpoints = [
        ("/api/health", 3.0),
        ("/api/adk/status", 3.0),
        ("/api/adk/brain/status", 4.0),
        ("/api/adk/telemetry/stats", 3.0),
        ("/api/adk/eval/run", 15.0),
    ]
    results: Dict[str, Any] = {}
    all_ok = True
    for ep, to in endpoints:
        r = _http_get_json(ep, timeout=to)
        results[ep] = r
        if not r.get("ok"):
            all_ok = False
    return {"ok": all_ok, "port": PORT, "endpoints": results}


def _full_app_test_and_build() -> Dict[str, Any]:
    steps: Dict[str, Any] = {}
    steps["sync_backend"] = _sync_backend_from_drive()
    steps["hardware"] = _probe_hardware()
    steps["py_compile"] = _py_compile_all()
    steps["js_check"] = _node_check_js()
    if not steps["py_compile"]["ok"]:
        return {"ok": False, "failed_stage": "py_compile", "steps": steps}
    steps["restart_backend"] = _restart_backend()
    if not steps["restart_backend"]["ok"]:
        return {"ok": False, "failed_stage": "restart_backend", "steps": steps}
    steps["live_tests"] = _run_live_tests()
    all_ok = bool(steps["py_compile"]["ok"] and steps["js_check"]["ok"] and steps["restart_backend"]["ok"] and steps["live_tests"]["ok"])
    return {"ok": all_ok, "steps": steps}


def _run_allowlisted_script(script_name: str) -> Dict[str, Any]:
    clean = Path(script_name).name
    if clean != script_name or not clean.endswith((".ps1", ".py")):
        return {"ok": False, "error": f"Rejected script name '{script_name}'"}
    target = (ROOT / "scripts" / clean).resolve()
    if not target.is_file() or target.parent != (ROOT / "scripts").resolve():
        return {"ok": False, "error": f"Script not found in scripts/: {clean}"}
    cmd = ["powershell", "-ExecutionPolicy", "Bypass", "-File", str(target)] if clean.endswith(".ps1") else [sys.executable, str(target)]
    r = _run_silent(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=90)
    return {"ok": r.returncode == 0, "returncode": r.returncode, "stdout": (r.stdout or "")[-3000:], "stderr": (r.stderr or "")[-1500:]}


def _status_payload() -> Dict[str, Any]:
    h = _http_get_json("/api/health", timeout=1.5)
    hw = _probe_hardware()
    return {
        "ok": True,
        "bridge_version": 6,
        "timestamp_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "root": str(ROOT),
        "allowed_roots": _load_policy().get("allowed_roots", []),
        "port": PORT,
        "poll_sec": POLL_SEC,
        "rclone_available": _has_rclone(),
        "backend_healthy": bool(h.get("ok")),
        "bridge_version": 7,
        "bridge_drive_folder": "My Drive/Gemini_PC_Bridge",
        "build_version": (h.get("data") or {}).get("build_version", "") if isinstance(h.get("data"), dict) else "",
        **hw,
    }


def dispatch_command(cmd: Dict[str, Any]) -> Dict[str, Any]:
    action = str(cmd.get("action") or "").strip().lower()
    args = cmd.get("args") if isinstance(cmd.get("args"), dict) else {}
    t0 = time.perf_counter()
    try:
        if action == "status":
            res = _status_payload()
        elif action == "system_diagnostics":
            res = _system_diagnostics()
        elif action == "fs_list":
            res = _fs_list(args)
        elif action == "fs_read":
            res = _fs_read(args)
        elif action == "fs_write":
            res = _fs_write(args)
        elif action == "fs_mkdir":
            res = _fs_mkdir(args)
        elif action == "fs_move":
            res = _fs_move(args)
        elif action == "project_exec":
            res = _project_exec(args)
        elif action == "shell_exec":
            res = _shell_exec(args)
        elif action == "drive_sync_path":
            res = _drive_sync_path(args)
        elif action == "pipeline_batch":
            sub_steps = args.get("steps") if isinstance(args.get("steps"), list) else []
            step_outs: List[Dict[str, Any]] = []
            all_ok = True
            for i, st in enumerate(sub_steps[:12]):
                if not isinstance(st, dict):
                    continue
                st_res = dispatch_command({"cmd_id": f"{cmd.get('cmd_id','batch')}_s{i+1}", "action": st.get("action"), "args": st.get("args") or {}})
                step_outs.append(st_res)
                if not st_res.get("ok"):
                    all_ok = False
                    if st.get("stop_on_error", True):
                        break
            res = {"ok": all_ok, "steps_run": len(step_outs), "results": step_outs}
        elif action == "sync_backend":
            res = _sync_backend_from_drive()
        elif action == "full_app_test_and_build":
            res = _full_app_test_and_build()
        elif action == "py_compile_all":
            res = _py_compile_all()
        elif action == "restart_backend":
            res = _restart_backend()
        elif action == "stop_backend":
            res = _stop_backend()
        elif action == "launch_electron":
            res = _launch_electron()
        elif action == "run_live_tests":
            res = _run_live_tests()
        elif action == "run_script":
            res = _run_allowlisted_script(str(args.get("script") or ""))
        elif action == "self_reload_service":
            sync_r = _sync_backend_from_drive()
            py_compile.compile(str(Path(__file__).resolve()), doraise=True)
            res = {"ok": True, "synced": sync_r.get("ok", False), "restarting_via_nssm": True}
        else:
            res = {"ok": False, "error": f"Unknown or disallowed action: '{action}'"}
    except PermissionError as exc:
        res = {"ok": False, "error": f"Policy blocked: {exc}"}
    except Exception as exc:
        res = {"ok": False, "error": str(exc)}
    res["action"] = action
    res["cmd_id"] = str(cmd.get("cmd_id") or "unknown")
    res["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
    res["completed_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    _append_audit({"ts": res["completed_at"], "cmd_id": res["cmd_id"], "action": action, "ok": res.get("ok"), "elapsed_ms": res["elapsed_ms"]})
    return res


# === BRIDGE_DEDUPE_V1 ===
def _load_seen_inbox() -> set:
    sf = PROCESSED_DIR / "seen_inbox_hashes.json"
    try:
        if sf.is_file():
            data = json.loads(sf.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return set(data[-2000:])
    except Exception:
        pass
    return set()

def _save_seen_inbox(seen: set) -> None:
    sf = PROCESSED_DIR / "seen_inbox_hashes.json"
    try:
        sf.write_text(json.dumps(sorted(seen)[-2000:], indent=2), encoding="utf-8")
    except Exception:
        pass

def process_inbox_once() -> int:
    _ensure_dirs()
    _rclone_pull_inbox()
    import hashlib as _hl
    seen = _load_seen_inbox()
    processed = 0
    for f in sorted(INBOX_DIR.glob("*.json")):
        try:
            raw_bytes = f.read_bytes()
            dedupe_key = f"{f.name}:{_hl.sha256(raw_bytes).hexdigest()[:16]}"
            if dedupe_key in seen:
                try:
                    f.unlink(missing_ok=True)
                except Exception:
                    pass
                continue
            seen.add(dedupe_key)
            _save_seen_inbox(seen)
            cmd = json.loads(raw_bytes.decode("utf-8"))
            if not isinstance(cmd, dict):
                continue
            cmd.setdefault("cmd_id", f.stem)
            result = dispatch_command(cmd)
            out_file = OUTBOX_DIR / f"{cmd['cmd_id']}_result.json"
            out_file.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
            _rclone_push_outbox_file(out_file)
            dest = PROCESSED_DIR / f"{f.stem}_{int(time.time())}.json"
            shutil.move(str(f), str(dest))
            processed += 1
            if result.get("action") == "self_reload_service" and result.get("ok"):
                os._exit(0)
        except Exception as exc:
            err_file = OUTBOX_DIR / f"{f.stem}_error.json"
            err_file.write_text(json.dumps({"ok": False, "file": f.name, "error": str(exc)}, indent=2), encoding="utf-8")
            _rclone_push_outbox_file(err_file)
            try:
                shutil.move(str(f), str(PROCESSED_DIR / f"{f.stem}_err_{int(time.time())}.json"))
            except Exception:
                pass
    return processed


_SINGLE_INSTANCE_HANDLE = None


def _acquire_single_instance_mutex() -> bool:
    """Prevent duplicate bridge processes from racing on inbox/."""
    global _SINGLE_INSTANCE_HANDLE
    if os.name != "nt":
        return True
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, "Global\\GeminiAgentService_PC_Drive_Bridge_v7")
        last_err = kernel32.GetLastError()
        _SINGLE_INSTANCE_HANDLE = handle
        if last_err == 183:  # ERROR_ALREADY_EXISTS
            return False
    except Exception:
        pass
    return True


def main() -> None:
    _ensure_dirs()
    if "--once" not in sys.argv and not _acquire_single_instance_mutex():
        print("[GeminiAgentService v7] Another bridge instance is already active; exiting cleanly.")
        return
    PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    once = "--once" in sys.argv
    last_hb = 0.0
    cfg_used = _resolve_rclone_config() or "(default)"
    _bridge_log(f"GeminiAgentService v8 started (pid={os.getpid()}, poll={POLL_SEC}s, rclone_config={cfg_used})")
    print(f"[GeminiAgentService v8] Main Google Drive PC bridge active (poll={POLL_SEC}s, port={PORT}, rclone_config={cfg_used})")
    while True:
        process_inbox_once()
        now_t = time.time()
        if once or (now_t - last_hb >= 15.0):
            try:
                HEARTBEAT_FILE.write_text(json.dumps(_status_payload(), indent=2), encoding="utf-8")
                _rclone_push_outbox_file(HEARTBEAT_FILE)
            except Exception:
                pass
            last_hb = now_t
        if once:
            break
        time.sleep(POLL_SEC)


if __name__ == "__main__":
    main()
