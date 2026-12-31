"""Orion — app updater & package engine (stdlib only).

Self-update pipeline for Orion:

  * Manifest: SHA-256 hashes of the app's own runtime files (backend tools,
    orion_mcp package, orion_ui.html, bundled 3D engine vendor asset, launchers,
    and docs). User data (`data/orion.db`, conversations, memories, research
    notes, `.orion/skills` user additions, and archives) are NOT touched.
  * updates/ folder layout:
      updates/
        index.json                      # registry of built packages + latest pointer
        latest/                         # unpacked latest release package + manifest.json
        latest.zip                      # portable zip archive of the latest package
        packages/<pkg_id>/              # versioned unpacked release package + manifest.json
        packages/<pkg_id>.zip           # portable zip archive of that release
  * check():         compare local manifest vs an update source (defaults to updates/).
  * apply():         back up changed files to data/backups/<stamp>/, verify SHA-256
                     hashes, write new files, py_compile all Python sources, and roll
                     back automatically on any error.
  * build_package(): package the current build into updates/packages/<pkg_id>/,
                     updates/packages/<pkg_id>.zip, updates/latest/, updates/latest.zip,
                     and updates/index.json.
  * list_packages(): enumerate available packages in updates/.
  * rollback():      restore the newest (or a named) backup.
  * restart_server(): relaunch tools/server.py detached on the same port.

Update sources (first match wins):
  1. Explicit `source` (package ID, folder, updates/ root, .zip package, or HTTP(S) URL)
  2. ORION_UPDATE_DIR env var
  3. ORION_UPDATE_URL env var
  4. Default local `<ROOT>/updates` folder (auto-resolves `latest/` or `index.json`)

CLI:
  python3 tools/updater.py manifest
  python3 tools/updater.py packages
  python3 tools/updater.py check [source]
  python3 tools/updater.py apply [source] [--force]
  python3 tools/updater.py rollback [stamp]
  python3 tools/updater.py publish DEST_DIR
  python3 tools/updater.py build-package [--name TITLE] [--note LINE ...]
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import py_compile
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKUPS = ROOT / "data" / "backups"
STATE = ROOT / "data" / "update_state.json"
UPDATES_DIR = ROOT / "updates"
LATEST_DIR = UPDATES_DIR / "latest"
LATEST_ZIP = UPDATES_DIR / "latest.zip"
PACKAGES_DIR = UPDATES_DIR / "packages"
INDEX_FILE = UPDATES_DIR / "index.json"

# The app's own runtime files. Everything else in the workspace is user data.
APP_FILES = [
    # Core agent package
    "agent/__init__.py",
    "agent/antigravity_exact_engine.py",
    "agent/orion_cli_engine.py",
    "agent/agent_engine.py",
    "agent/cognitive_core.py",
    "agent/core_agents.py",
    "agent/gemini_task_bridge.py",
    "agent/auto_researcher.py",
    "agent/ki_engine.py",
    "agent/hooks_engine.py",
    "agent/memory_bank.py",
    "agent/memory_fts.py",
    "agent/mcp_bridge.py",
    "agent/mcp_pool.py",
    "agent/worktree_runner.py",
    "agent/adk_engine/__init__.py",
    "agent/adk_engine/brain_router.py",
    # Core backend tools
    "tools/server.py",
    "tools/asset_engine.py",
    "tools/heavy_tasks.py",
    "tools/dev_research_log.json",
    "tools/updater.py",
    "tools/orion_app.py",
    "tools/test_smoke.py",
    # Main UI & bundled assets
    "orion_ui.html",
    "Orion-Installer.html",
    "assets/vendor/three.min.js",
    "assets/orion-logo-mark.png",
    "assets/orion-logo-mark.svg",
    "assets/orion-logo.ico",
    "assets/orion-logo.png",
    "assets/orion-logo.svg",
    # Orion MCP package
    "orion_mcp/__init__.py",
    "orion_mcp/__main__.py",
    "orion_mcp/_sdk.py",
    "orion_mcp/auth.py",
    "orion_mcp/broker.py",
    "orion_mcp/client.py",
    "orion_mcp/config.py",
    "orion_mcp/mcp_server.py",
    "orion_mcp/proxy.py",
    "orion_mcp/pyproject.toml",
    "orion_mcp/README.md",
    "orion_mcp/SKILL.md",
    "orion_mcp/examples/config.yaml",
    # Firebase backend
    "tools/firebase_backend.py",
    # Plugins
    "plugins/__init__.py",
    # Dependencies
    "requirements.txt",
    # Launchers & project docs
    "start_app.sh",
    "deploy_app.sh",
    "Orion-Auto-Installer.sh",
    "AGENTS.md",
    "README.md",
]

PY_SOURCES = [
    "agent/__init__.py",
    "agent/antigravity_exact_engine.py",
    "agent/orion_cli_engine.py",
    "agent/agent_engine.py",
    "agent/cognitive_core.py",
    "agent/core_agents.py",
    "agent/gemini_task_bridge.py",
    "agent/auto_researcher.py",
    "agent/ki_engine.py",
    "agent/hooks_engine.py",
    "agent/memory_bank.py",
    "agent/memory_fts.py",
    "agent/mcp_bridge.py",
    "agent/mcp_pool.py",
    "agent/worktree_runner.py",
    "agent/adk_engine/__init__.py",
    "agent/adk_engine/brain_router.py",
    "tools/server.py",
    "tools/asset_engine.py",
    "tools/heavy_tasks.py",
    "tools/updater.py",
    "tools/orion_app.py",
    "tools/test_smoke.py",
    "orion_mcp/__init__.py",
    "orion_mcp/__main__.py",
    "orion_mcp/_sdk.py",
    "orion_mcp/auth.py",
    "orion_mcp/broker.py",
    "orion_mcp/client.py",
    "orion_mcp/config.py",
    "orion_mcp/mcp_server.py",
    "orion_mcp/proxy.py",
    "tools/firebase_backend.py",
    "plugins/__init__.py",
]


def _discover_dynamic_runtime_files() -> tuple[list[str], list[str]]:
    """Auto-discover all agent/adk_engine/**/*.py, frontend/*, and electron/main.js files."""
    extra_app: list[str] = []
    extra_py: list[str] = []
    adk_root = ROOT / "agent" / "adk_engine"
    if adk_root.is_dir():
        for p in sorted(adk_root.rglob("*.py")):
            if "__pycache__" in p.parts:
                continue
            rel = str(p.relative_to(ROOT)).replace("\\", "/")
            extra_app.append(rel)
            extra_py.append(rel)
    fe_root = ROOT / "frontend"
    if fe_root.is_dir():
        for p in sorted(fe_root.rglob("*")):
            if p.is_file() and p.suffix.lower() in (".html", ".js", ".css", ".svg", ".json", ".webmanifest"):
                rel = str(p.relative_to(ROOT)).replace("\\", "/")
                extra_app.append(rel)
    elec_main = ROOT / "electron" / "main.js"
    if elec_main.is_file():
        extra_app.append("electron/main.js")
    return extra_app, extra_py


_dyn_app, _dyn_py = _discover_dynamic_runtime_files()
for _f in _dyn_app:
    if _f not in APP_FILES:
        APP_FILES.append(_f)
for _f in _dyn_py:
    if _f not in PY_SOURCES:
        PY_SOURCES.append(_f)

EXECUTABLE_FILES = {"start_app.sh", "deploy_app.sh", "Orion-Auto-Installer.sh"}

# ── Backend-Only Update Mode ──────────────────────────────────────────────────
# Restricts self-updates strictly to Orion backend runtime files.
# Explicitly excludes Frontend UI, desktop/Electron binaries, icons, installers,
# update manifests, Google Authenticode signatures, and Google branding assets.
BACKEND_ONLY_MODE = True

BACKEND_ONLY_ALLOWLIST: tuple[str, ...] = (
    "agent/",
    "tools/",
    "plugins/",
    "requirements.txt",
)

BACKEND_ONLY_DENYLIST: tuple[str, ...] = (
    "Frontend/",
    "frontend/",
    "assets/",
    "electron/",
    "desktop.ini",
    "*.exe",
    "*.ico",
    "app-update.yml",
    "dev-app-update.yml",
    "*.sig",
    "*.p7s",
    "*.cat",
    "*.crt",
    "*.cer",
    "*.der",
    "*authenticode*",
    "*google*",
    "*branding*",
    "orion_ui.html",
    "Orion-Installer.html",
)


def _normalize_rel_path(rel: str) -> str:
    s = str(rel or "").replace("\\", "/").strip()
    while s.startswith("./"):
        s = s[2:]
    return s.lstrip("/")


def is_backend_only_path(rel: str) -> bool:
    """Return True iff `rel` is allowed under Backend-Only Mode.

    Denylist is evaluated first (case-insensitive) so Frontend/, assets/,
    electron/, desktop.ini, *.exe, *.ico, app-update.yml, Google Authenticode
    signatures, and branding files are unconditionally rejected even if nested.
    """
    norm = _normalize_rel_path(rel)
    if not norm or norm.startswith("/") or ".." in norm.split("/"):
        return False

    low = norm.lower()
    parts_low = low.split("/")
    base_low = parts_low[-1]

    if "__pycache__" in parts_low or base_low.endswith(".pyc"):
        return False

    for pattern in BACKEND_ONLY_DENYLIST:
        pat_low = pattern.lower()
        if pat_low.endswith("/"):
            prefix = pat_low.rstrip("/")
            if low.startswith(pat_low) or prefix in parts_low:
                return False
        elif fnmatch.fnmatch(low, pat_low) or fnmatch.fnmatch(base_low, pat_low):
            return False

    for allowed in BACKEND_ONLY_ALLOWLIST:
        if allowed.endswith("/"):
            if norm.startswith(allowed):
                return True
        elif norm == allowed:
            return True
    return False


def filter_backend_files(rels: list[str] | set[str]) -> tuple[list[str], list[str]]:
    """Split relative paths into `(allowed_backend, rejected_non_backend)`."""
    allowed: list[str] = []
    rejected: list[str] = []
    for raw in rels:
        norm = _normalize_rel_path(raw)
        if is_backend_only_path(norm):
            allowed.append(norm)
        else:
            rejected.append(norm)
    return allowed, rejected


# ── Antigravity Desktop Updater State Machine ─────────────────────────────────
UPDATE_STATES: tuple[str, ...] = (
    "idle",
    "checking",
    "available",
    "downloading",
    "downloaded",
    "applying",
    "ready",
    "up-to-date",
    "error",
)

UPDATE_PENDING_STATES: frozenset[str] = frozenset({
    "available",
    "downloading",
    "downloaded",
    "applying",
    "ready",
})

_state_lock = threading.RLock()
_runtime_update_state: dict | None = None


def _ensure_runtime_state() -> dict:
    global _runtime_update_state
    with _state_lock:
        if _runtime_update_state is None:
            saved = _load_state()
            cur_ver = local_manifest()["version"]
            saved_st = str(saved.get("updater_state") or "idle")
            if saved_st not in UPDATE_STATES:
                saved_st = "idle"
            # Transient in-flight states reset to idle on fresh process boot.
            if saved_st in ("checking", "downloading", "applying"):
                saved_st = "idle"
            latest_ver = str(saved.get("latest_version") or cur_ver)
            _runtime_update_state = {
                "state": saved_st,
                "current_version": cur_ver,
                "latest_version": latest_ver,
                "update_available": saved_st in UPDATE_PENDING_STATES and latest_ver != cur_ver,
                "auto_update_checking": bool(saved.get("auto_update_checking", True)),
                "backend_only": BACKEND_ONLY_MODE,
                "progress": 100 if saved_st in ("downloaded", "ready", "up-to-date") else 0,
                "message": str(saved.get("updater_message") or ""),
                "error": str(saved.get("last_error") or ""),
                "last_checked_at": float(saved.get("last_checked_at") or 0.0),
                "pending": saved.get("pending_update"),
                "allowlist": list(BACKEND_ONLY_ALLOWLIST),
                "denylist": list(BACKEND_ONLY_DENYLIST),
            }
        return _runtime_update_state


def _set_update_state(state: str, *, persist: bool = True, **fields) -> dict:
    if state not in UPDATE_STATES:
        raise ValueError(f"Invalid updater state: {state!r}")
    with _state_lock:
        rt = _ensure_runtime_state()
        rt["state"] = state
        for k, v in fields.items():
            rt[k] = v
        if state != "error" and "error" not in fields:
            rt["error"] = ""
        cur_ver = rt.get("current_version") or local_manifest()["version"]
        latest_ver = rt.get("latest_version") or cur_ver
        rt["update_available"] = bool(
            state in UPDATE_PENDING_STATES
            and (rt.get("pending") or latest_ver != cur_ver)
        )
        if persist:
            saved = _load_state()
            saved.update({
                "updater_state": rt["state"],
                "latest_version": rt["latest_version"],
                "auto_update_checking": bool(rt["auto_update_checking"]),
                "updater_message": str(rt.get("message") or ""),
                "last_error": str(rt.get("error") or ""),
                "last_checked_at": float(rt.get("last_checked_at") or 0.0),
                "pending_update": rt.get("pending"),
                "backend_only": BACKEND_ONLY_MODE,
            })
            _save_state(saved)
        return dict(rt)


def get_update_state() -> dict:
    """Return cached updater state (cheap, never triggers network checks).

    Replicates Antigravity Desktop's `getLastState()` + `getHostUpdateStatus()`.
    """
    with _state_lock:
        rt = dict(_ensure_runtime_state())
    rt["backups"] = (
        sorted((p.name for p in BACKUPS.iterdir() if p.is_dir()), reverse=True)[:10]
        if BACKUPS.is_dir()
        else []
    )
    return rt


def set_auto_update_checking(enabled: bool) -> dict:
    """Enable or disable periodic background update checking."""
    flag = bool(enabled)
    with _state_lock:
        rt = _ensure_runtime_state()
        cur_state = rt["state"]
    return _set_update_state(
        cur_state,
        auto_update_checking=flag,
        message=f"Auto-update checking {'enabled' if flag else 'disabled'}.",
    )


def check_for_updates(source: str | None = None, *, manual: bool = False) -> dict:
    """Run a backend-only update check and advance the updater state machine."""
    cur_ver = local_manifest()["version"]
    _set_update_state(
        "checking",
        persist=False,
        current_version=cur_ver,
        progress=10,
        message="Checking for backend updates…",
        error="",
    )
    res = check(source, backend_only=True)
    now = time.time()
    if not res.get("ok"):
        err = str(res.get("error") or "Update check failed")
        st = _set_update_state(
            "error",
            current_version=cur_ver,
            latest_version=cur_ver,
            progress=0,
            message=err,
            error=err,
            last_checked_at=now,
            pending=None,
        )
        return {**res, "updater_state": st, "manual": manual}

    if res.get("update_available"):
        remote_ver = str(res.get("remote_version") or cur_ver)
        pending = {
            "version": remote_ver,
            "package_id": res.get("package_id") or "",
            "release_name": res.get("release_name") or "",
            "changed": list(res.get("changed") or []),
            "added": list(res.get("added") or []),
            "skipped_non_backend": list(res.get("skipped_non_backend") or []),
        }
        st = _set_update_state(
            "available",
            current_version=cur_ver,
            latest_version=remote_ver,
            progress=0,
            message=f"Backend update available ({remote_ver}).",
            last_checked_at=now,
            pending=pending,
        )
    else:
        st = _set_update_state(
            "up-to-date",
            current_version=cur_ver,
            latest_version=cur_ver,
            progress=100,
            message="Backend is up to date.",
            last_checked_at=now,
            pending=None,
        )
    return {**res, "updater_state": st, "manual": manual}


def apply_backend_update(
    source: str | None = None,
    *,
    force: bool = False,
    progress_cb=None,
) -> dict:
    """Download, verify, and apply a Backend-Only update through the state machine."""
    cur_ver = local_manifest()["version"]
    _set_update_state(
        "checking",
        persist=False,
        current_version=cur_ver,
        progress=5,
        message="Preparing backend-only update…",
        error="",
    )

    def _wrapped_progress(ev: dict) -> None:
        stage = str(ev.get("stage") or "")
        pct = int(ev.get("percent") or 0)
        msg = str(ev.get("message") or "")
        if stage == "verifying":
            _set_update_state("downloading", persist=False, progress=pct, message=msg)
        elif stage == "backing_up":
            _set_update_state("downloaded", persist=False, progress=pct, message=msg)
        elif stage in ("installing", "validating"):
            _set_update_state("applying", persist=False, progress=pct, message=msg)
        if progress_cb is not None:
            try:
                progress_cb(ev)
            except Exception:
                pass

    res = apply(source, force=force, progress_cb=_wrapped_progress, backend_only=True)
    if not res.get("ok"):
        err = str(res.get("error") or "Backend update failed")
        st = _set_update_state(
            "error",
            current_version=local_manifest()["version"],
            progress=0,
            message=err,
            error=err,
        )
        return {**res, "updater_state": st}

    new_ver = str(res.get("version") or local_manifest()["version"])
    if not res.get("applied"):
        st = _set_update_state(
            "up-to-date",
            current_version=new_ver,
            latest_version=new_ver,
            progress=100,
            message="Backend is already up to date.",
            pending=None,
        )
    else:
        st = _set_update_state(
            "ready",
            current_version=new_ver,
            latest_version=new_ver,
            progress=100,
            message=f"Applied {len(res['applied'])} backend file(s). Restart ready.",
            pending=None,
        )
    return {**res, "updater_state": st}


def rollback_update(stamp: str | None = None) -> dict:
    """Roll back the most recent (or named) backend-only backup via state machine."""
    _set_update_state("applying", persist=False, progress=50, message="Rolling back backend update…")
    res = rollback(stamp, backend_only=True)
    new_ver = local_manifest()["version"]
    if not res.get("ok"):
        err = str(res.get("error") or "Rollback failed")
        st = _set_update_state("error", current_version=new_ver, progress=0, message=err, error=err)
        return {**res, "updater_state": st}
    st = _set_update_state(
        "ready",
        current_version=new_ver,
        latest_version=new_ver,
        progress=100,
        message=f"Rolled back to backup {res.get('backup', '')}.",
        pending=None,
    )
    return {**res, "updater_state": st}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read(rel: str) -> bytes | None:
    p = ROOT / rel
    return p.read_bytes() if p.is_file() else None


def default_source() -> str:
    env = (os.environ.get("ORION_UPDATE_DIR") or os.environ.get("ORION_UPDATE_URL") or "").strip()
    if env:
        return env
    return str(UPDATES_DIR)


_MANIFEST_CACHE: dict = {"sig": None, "data": None}


def local_manifest() -> dict:
    sig = []
    for rel in APP_FILES:
        p = ROOT / rel
        try:
            st = p.stat()
            sig.append((rel, st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append((rel, 0, -1))
    sig_t = tuple(sig)
    if _MANIFEST_CACHE["sig"] == sig_t and _MANIFEST_CACHE["data"] is not None:
        return dict(_MANIFEST_CACHE["data"])
    files = {}
    for rel in APP_FILES:
        data = _read(rel)
        if data is not None:
            files[rel] = {"sha256": sha256(data), "size": len(data)}
    version = sha256("".join(f["sha256"] for f in files.values()).encode())[:12]
    out = {"version": version, "files": files, "generated": time.time()}
    _MANIFEST_CACHE["sig"] = sig_t
    _MANIFEST_CACHE["data"] = out
    return dict(out)


def prune_packages(updates_root: Path | None = None, keep: int = 6) -> list[str]:
    """Delete old package directories and zips beyond the newest `keep` releases."""
    base = Path(updates_root).resolve() if updates_root else UPDATES_DIR
    pdir = base / "packages"
    if not pdir.is_dir():
        return []
    keep = max(1, int(keep))
    idx = _load_index(base)
    latest_id = str(idx.get("latest_id") or "")
    # Group by package stem (directory or .zip) ordered newest-first
    by_id: dict[str, float] = {}
    for child in pdir.iterdir():
        pid = child.stem if child.suffix.lower() == ".zip" else child.name
        try:
            mt = child.stat().st_mtime
        except OSError:
            mt = 0.0
        by_id[pid] = max(by_id.get(pid, 0.0), mt)
    ordered = sorted(by_id.keys(), key=lambda k: (1 if k == latest_id else 0, by_id[k]), reverse=True)
    removed: list[str] = []
    for pid in ordered[keep:]:
        if pid == latest_id:
            continue
        d = pdir / pid
        z = pdir / f"{pid}.zip"
        if d.is_dir():
            shutil.rmtree(d, ignore_errors=True)
            removed.append(str(d))
        if z.is_file():
            z.unlink(missing_ok=True)
            removed.append(str(z))
    return removed


def prune_backups(keep: int = 6) -> list[str]:
    """Delete old backup directories beyond the newest `keep` backups."""
    if not BACKUPS.is_dir():
        return []
    keep = max(1, int(keep))
    dirs = sorted((p for p in BACKUPS.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True)
    removed: list[str] = []
    for old in dirs[keep:]:
        shutil.rmtree(old, ignore_errors=True)
        removed.append(old.name)
    return removed


def _load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_state(st: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, indent=2), encoding="utf-8")


def _load_index(updates_root: Path | None = None) -> dict:
    idx_path = (updates_root or UPDATES_DIR) / "index.json"
    try:
        data = json.loads(idx_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _manifest_from_dir(d: Path) -> dict:
    mf = d / "manifest.json"
    if mf.is_file():
        man = json.loads(mf.read_text(encoding="utf-8"))
    else:
        files = {}
        for rel in APP_FILES:
            p = d / rel
            if p.is_file():
                data = p.read_bytes()
                files[rel] = {"sha256": sha256(data), "size": len(data)}
        man = {
            "version": sha256("".join(f["sha256"] for f in files.values()).encode())[:12],
            "files": files,
        }
    man["_base_dir"] = str(d)
    man["_resolved_source"] = str(d)
    return man


def _manifest_from_zip(zp: Path) -> dict:
    with zipfile.ZipFile(zp, "r") as zf:
        names = set(zf.namelist())
        if "manifest.json" in names:
            man = json.loads(zf.read("manifest.json").decode("utf-8"))
        else:
            files = {}
            for rel in APP_FILES:
                if rel in names:
                    data = zf.read(rel)
                    files[rel] = {"sha256": sha256(data), "size": len(data)}
            man = {
                "version": sha256("".join(f["sha256"] for f in files.values()).encode())[:12],
                "files": files,
            }
    man["_zip_path"] = str(zp)
    man["_resolved_source"] = str(zp)
    return man


def _resolve_local_source(raw: str) -> Path:
    if raw == "latest" and LATEST_DIR.is_dir():
        return LATEST_DIR
    if "/" not in raw and "\\" not in raw and not Path(raw).is_absolute():
        pkg_dir = PACKAGES_DIR / raw
        if pkg_dir.is_dir():
            return pkg_dir
        pkg_zip = PACKAGES_DIR / (raw if raw.endswith(".zip") else f"{raw}.zip")
        if pkg_zip.is_file():
            return pkg_zip

    p = Path(raw).expanduser()
    if not p.is_absolute():
        cand = (ROOT / p).resolve()
        p = cand if cand.exists() else p.resolve()
    else:
        p = p.resolve()

    if p.is_file() and p.suffix.lower() == ".zip":
        return p

    if p.is_dir():
        if (p / "latest" / "manifest.json").is_file():
            return (p / "latest").resolve()
        if (p / "latest.zip").is_file() and not (p / "manifest.json").is_file():
            return (p / "latest.zip").resolve()
        idx = _load_index(p)
        latest_rel = idx.get("latest_dir") or idx.get("latest_zip")
        if latest_rel:
            cand = (p / latest_rel).resolve()
            if cand.exists():
                return cand
        pkgs = p / "packages"
        if pkgs.is_dir() and not (p / "manifest.json").is_file():
            dirs = sorted(
                (c for c in pkgs.iterdir() if c.is_dir() and (c / "manifest.json").is_file()),
                key=lambda x: x.stat().st_mtime,
                reverse=True,
            )
            if dirs:
                return dirs[0].resolve()
            zips = sorted(
                (c for c in pkgs.iterdir() if c.is_file() and c.suffix.lower() == ".zip"),
                key=lambda x: x.stat().st_mtime,
                reverse=True,
            )
            if zips:
                return zips[0].resolve()
        return p

    raise ValueError(f"update source not found: {raw}")


def _source_manifest(source: str | None) -> dict:
    src = (source or "").strip() or default_source()
    if not src:
        raise ValueError("no update source configured (set ORION_UPDATE_DIR or ORION_UPDATE_URL)")
    if src.startswith(("http://", "https://")):
        base = src.rstrip("/")
        last_err: Exception | None = None
        for suffix in ("/manifest.json", "/latest/manifest.json"):
            url = base + suffix
            try:
                with urllib.request.urlopen(url, timeout=20) as r:
                    man = json.loads(r.read(2_000_000).decode("utf-8"))
                man["_base_url"] = base + ("/latest" if suffix.startswith("/latest") else "")
                man["_resolved_source"] = url
                return man
            except Exception as e:
                last_err = e
        raise ValueError(f"failed to fetch manifest from {base}: {last_err}")

    resolved = _resolve_local_source(src)
    if resolved.is_file() and resolved.suffix.lower() == ".zip":
        return _manifest_from_zip(resolved)
    return _manifest_from_dir(resolved)


def _source_bytes(man: dict, rel: str) -> bytes:
    if rel not in APP_FILES:
        raise ValueError(f"refusing non-app file: {rel}")
    if "_base_url" in man:
        url = man["files"][rel].get("url") or (man["_base_url"] + "/" + rel)
        if not url.startswith(man["_base_url"]):
            raise ValueError(f"file url outside update source: {url}")
        with urllib.request.urlopen(url, timeout=60) as r:
            return r.read(20_000_000)
    if "_zip_path" in man:
        with zipfile.ZipFile(man["_zip_path"], "r") as zf:
            return zf.read(rel)
    return (Path(man["_base_dir"]) / rel).read_bytes()


def list_packages(updates_root: str | Path | None = None) -> list[dict]:
    base = Path(updates_root).resolve() if updates_root else UPDATES_DIR
    if not base.is_dir():
        return []
    local_ver = local_manifest()["version"]
    idx = _load_index(base)
    latest_id = str(idx.get("latest_id") or "")
    seen: set[str] = set()
    out: list[dict] = []

    def _entry_from_manifest(man: dict, pkg_id: str, path_str: str, zip_str: str = "") -> dict:
        files = man.get("files") or {}
        total_size = sum(int((info or {}).get("size") or 0) for info in files.values())
        ver = str(man.get("version") or "?")
        return {
            "id": pkg_id,
            "version": ver,
            "release_name": str(man.get("release_name") or f"Orion build {ver}"),
            "changelog": list(man.get("changelog") or []),
            "simple_explanation": str(man.get("simple_explanation") or ""),
            "research_topic": str(man.get("research_topic") or ""),
            "built_at": str(man.get("built_at") or ""),
            "generated": man.get("generated") or 0,
            "file_count": len(files),
            "total_size": total_size,
            "path": path_str,
            "zip_path": zip_str,
            "is_latest": (pkg_id == latest_id) or (pkg_id == "latest"),
            "installed": ver == local_ver,
        }

    pdir = base / "packages"
    if pdir.is_dir():
        for child in sorted(pdir.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
            if child.is_dir() and (child / "manifest.json").is_file():
                try:
                    man = json.loads((child / "manifest.json").read_text(encoding="utf-8"))
                except Exception:
                    continue
                pkg_id = str(man.get("id") or child.name)
                if pkg_id in seen:
                    continue
                seen.add(pkg_id)
                z = pdir / f"{child.name}.zip"
                out.append(_entry_from_manifest(man, pkg_id, str(child), str(z) if z.is_file() else ""))
            elif child.is_file() and child.suffix.lower() == ".zip":
                stem = child.stem
                if stem in seen:
                    continue
                try:
                    man = _manifest_from_zip(child)
                except Exception:
                    continue
                pkg_id = str(man.get("id") or stem)
                if pkg_id in seen:
                    continue
                seen.add(pkg_id)
                out.append(_entry_from_manifest(man, pkg_id, str(child), str(child)))

    ldir = base / "latest"
    if ldir.is_dir() and (ldir / "manifest.json").is_file():
        try:
            man = json.loads((ldir / "manifest.json").read_text(encoding="utf-8"))
            pkg_id = str(man.get("id") or "latest")
            if pkg_id not in seen:
                lz = base / "latest.zip"
                e = _entry_from_manifest(man, pkg_id, str(ldir), str(lz) if lz.is_file() else "")
                e["is_latest"] = True
                out.insert(0, e)
        except Exception:
            pass

    out.sort(key=lambda x: (1 if x.get("is_latest") else 0, float(x.get("generated") or 0)), reverse=True)
    return out


def build_package(
    dest_root: str | Path | None = None,
    *,
    release_name: str = "",
    changelog: list[str] | None = None,
    simple_explanation: str = "",
    research_topic: str = "",
    make_latest: bool = True,
) -> dict:
    return build_staged_package(
        {},
        dest_root=dest_root,
        release_name=release_name,
        changelog=changelog,
        simple_explanation=simple_explanation,
        research_topic=research_topic,
        make_latest=make_latest,
    )


def build_staged_package(
    overrides: dict[str, bytes | str],
    dest_root: str | Path | None = None,
    *,
    release_name: str = "",
    changelog: list[str] | None = None,
    simple_explanation: str = "",
    research_topic: str = "",
    make_latest: bool = True,
) -> dict:
    """Build a verified update package in updates/ (optionally with staged file
    overrides that do NOT touch live running files until the user installs)."""
    import tempfile

    base = Path(dest_root).resolve() if dest_root else UPDATES_DIR
    pkg_root = base / "packages"
    latest_dir = base / "latest"
    latest_zip = base / "latest.zip"
    idx_file = base / "index.json"

    norm_overrides: dict[str, bytes] = {}
    for raw_rel, content in (overrides or {}).items():
        rel = str(raw_rel).replace("\\", "/").lstrip("/")
        if rel not in APP_FILES:
            return {"ok": False, "error": f"refusing non-app override: {rel}"}
        raw_bytes = content.encode("utf-8") if isinstance(content, str) else bytes(content)
        if rel == "orion_ui.html" and (len(raw_bytes) < 5000 or b"<html" not in raw_bytes.lower()):
            return {"ok": False, "error": "refusing invalid orion_ui.html override"}
        norm_overrides[rel] = raw_bytes

    # Validate all Python files (including any staged overrides) before publishing
    with tempfile.TemporaryDirectory(prefix="orion-stage-check-") as tmpdir:
        tmp_p = Path(tmpdir)
        for rel in PY_SOURCES:
            if rel in norm_overrides:
                check_p = tmp_p / rel
                check_p.parent.mkdir(parents=True, exist_ok=True)
                check_p.write_bytes(norm_overrides[rel])
                py_compile.compile(str(check_p), doraise=True)
            else:
                p = ROOT / rel
                if p.is_file():
                    py_compile.compile(str(p), doraise=True)

    files_meta: dict[str, dict] = {}
    file_blobs: dict[str, bytes] = {}
    for rel in APP_FILES:
        data = norm_overrides.get(rel) if rel in norm_overrides else _read(rel)
        if data is not None:
            file_blobs[rel] = data
            files_meta[rel] = {"sha256": sha256(data), "size": len(data)}

    if not files_meta:
        return {"ok": False, "error": "no app files found to package"}

    version = sha256("".join(f["sha256"] for f in files_meta.values()).encode())[:12]
    man: dict = {"version": version, "files": files_meta, "generated": time.time()}

    stamp = time.strftime("%Y%m%d-%H%M%S")
    pkg_id = f"orion-{stamp}-{man['version'][:8]}"
    built_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    # If rebuilding the exact same content version without explicit notes, preserve existing metadata
    prev_idx = _load_index(base)
    prev_latest = next(
        (p for p in (prev_idx.get("packages") or []) if isinstance(p, dict) and p.get("version") == man["version"]),
        None,
    )
    title = (release_name or (prev_latest.get("release_name") if prev_latest else "") or f"Orion Update ({man['version'][:8]})").strip()
    notes = [str(x).strip() for x in (changelog or []) if str(x).strip()]
    if not notes and prev_latest and prev_latest.get("changelog"):
        notes = [str(x).strip() for x in prev_latest["changelog"] if str(x).strip()]
    simple_text = (simple_explanation or (prev_latest.get("simple_explanation") if prev_latest and not changelog else "") or "").strip()
    if not simple_text:
        if notes:
            simple_text = "This update improves Orion with: " + "; ".join(notes[:3]) + "."
        else:
            simple_text = "A fresh Orion update with stability and performance improvements."

    man.update({
        "id": pkg_id,
        "release_name": title,
        "changelog": notes,
        "simple_explanation": simple_text,
        "research_topic": str(research_topic or "").strip(),
        "built_at": built_at,
        "file_count": len(man["files"]),
        "total_size": sum(int(v["size"]) for v in man["files"].values()),
    })

    pkg_dir = pkg_root / pkg_id
    pkg_dir.mkdir(parents=True, exist_ok=True)
    pkg_zip = pkg_root / f"{pkg_id}.zip"

    with zipfile.ZipFile(pkg_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for rel, data in file_blobs.items():
            out_p = pkg_dir / rel
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_bytes(data)
            if rel in EXECUTABLE_FILES:
                try:
                    os.chmod(out_p, 0o755)
                except OSError:
                    pass
            zf.writestr(rel, data)
        man_bytes = (json.dumps(man, indent=2) + "\n").encode("utf-8")
        (pkg_dir / "manifest.json").write_bytes(man_bytes)
        zf.writestr("manifest.json", man_bytes)

    if make_latest:
        if latest_dir.exists():
            shutil.rmtree(latest_dir)
        shutil.copytree(pkg_dir, latest_dir)
        shutil.copy2(pkg_zip, latest_zip)
        # Preserve Orion.apk alongside updates/latest when present
        root_apk = ROOT / "Orion.apk"
        if root_apk.is_file():
            try:
                shutil.copy2(root_apk, latest_dir / "Orion.apk")
            except OSError:
                pass

    idx = _load_index(base)
    pkgs = [p for p in (idx.get("packages") or []) if isinstance(p, dict) and p.get("id") != pkg_id]
    entry = {
        "id": pkg_id,
        "version": man["version"],
        "release_name": title,
        "changelog": notes,
        "simple_explanation": simple_text,
        "research_topic": man["research_topic"],
        "built_at": built_at,
        "generated": man["generated"],
        "file_count": man["file_count"],
        "total_size": man["total_size"],
        "dir": f"packages/{pkg_id}",
        "zip": f"packages/{pkg_id}.zip",
    }
    pkgs.insert(0, entry)
    keep_n = 6
    idx_out = {
        "schema": 1,
        "updated_at": built_at,
        "latest_id": pkg_id if make_latest else idx.get("latest_id", pkg_id),
        "latest_version": man["version"] if make_latest else idx.get("latest_version", man["version"]),
        "latest_dir": "latest" if make_latest else idx.get("latest_dir", f"packages/{pkg_id}"),
        "latest_zip": "latest.zip" if make_latest else idx.get("latest_zip", f"packages/{pkg_id}.zip"),
        "packages": pkgs[:keep_n],
    }
    idx_file.write_text(json.dumps(idx_out, indent=2) + "\n", encoding="utf-8")
    prune_packages(base, keep=keep_n)

    # Keep local update_state.json in sync when packing the live workspace directly
    if make_latest and not norm_overrides and base == UPDATES_DIR:
        st = _load_state()
        st.update({
            "version": man["version"],
            "package_id": pkg_id,
            "release_name": title,
            "changelog": notes,
            "source": str(latest_dir),
        })
        _save_state(st)

    return {
        "ok": True,
        "id": pkg_id,
        "version": man["version"],
        "release_name": title,
        "changelog": notes,
        "simple_explanation": simple_text,
        "research_topic": man["research_topic"],
        "built_at": built_at,
        "file_count": man["file_count"],
        "total_size": man["total_size"],
        "package_dir": str(pkg_dir),
        "package_zip": str(pkg_zip),
        "latest_dir": str(latest_dir) if make_latest else None,
        "latest_zip": str(latest_zip) if make_latest else None,
        "index_file": str(idx_file),
    }


def check(source: str | None = None, *, backend_only: bool = BACKEND_ONLY_MODE) -> dict:
    local = local_manifest()
    try:
        remote = _source_manifest(source)
    except Exception as e:
        return {
            "ok": False,
            "error": str(e),
            "local_version": local["version"],
            "source": (source or "").strip() or default_source(),
            "backend_only": backend_only,
        }
    changed, added, skipped = [], [], []
    for rel, info in (remote.get("files") or {}).items():
        if backend_only and not is_backend_only_path(rel):
            skipped.append(rel)
            continue
        if rel not in APP_FILES:
            continue
        cur = local["files"].get(rel)
        if cur is None:
            added.append(rel)
        elif cur["sha256"] != info.get("sha256"):
            changed.append(rel)
    return {
        "ok": True,
        "backend_only": backend_only,
        "local_version": local["version"],
        "remote_version": remote.get("version", "?"),
        "package_id": remote.get("id") or "",
        "release_name": remote.get("release_name") or "",
        "changelog": list(remote.get("changelog") or []),
        "simple_explanation": str(remote.get("simple_explanation") or ""),
        "research_topic": str(remote.get("research_topic") or ""),
        "built_at": remote.get("built_at") or "",
        "resolved_source": remote.get("_resolved_source") or "",
        "update_available": bool(changed or added),
        "changed": changed,
        "added": added,
        "skipped_non_backend": skipped,
        "total_files": len(remote.get("files") or {}),
        "backups": sorted((p.name for p in BACKUPS.iterdir() if p.is_dir()), reverse=True)[:10]
        if BACKUPS.is_dir() else [],
    }


def _simplify_note(note: str) -> str:
    """Make a technical changelog line easier to understand in plain English."""
    s = str(note or "").strip()
    if not s:
        return ""
    replacements = [
        ("SHA-256", "security"),
        ("SQLite", "built-in storage"),
        ("NDJSON", "live streaming"),
        ("SSE", "live"),
        ("systemd", "background service"),
        ("ephemeral", "extra temporary"),
        ("Three.js 3D", "3D"),
        ("Three.js", "3D"),
    ]
    for old, new in replacements:
        s = s.replace(old, new)
    return s


def get_update_log(source: str | None = None, limit: int = 12) -> dict:
    """Return a user-friendly, plain-English update log for the pending update
    and recent release history."""
    chk = check(source)
    pkgs = list_packages()
    entries: list[dict] = []
    for p in pkgs[:limit]:
        raw_notes = list(p.get("changelog") or [])
        simple_bullets = [_simplify_note(n) for n in raw_notes if str(n).strip()]
        simple_summary = str(p.get("simple_explanation") or "").strip()
        if not simple_summary:
            if simple_bullets:
                simple_summary = "This update improves Orion with: " + "; ".join(simple_bullets[:2]) + "."
            else:
                simple_summary = "Includes general improvements to make Orion smoother, smarter, and more reliable."
        entries.append({
            "id": p.get("id") or "",
            "version": p.get("version") or "",
            "release_name": p.get("release_name") or "Orion Update",
            "simple_explanation": simple_summary,
            "simple_bullets": simple_bullets,
            "changelog": raw_notes,
            "research_topic": p.get("research_topic") or "",
            "built_at": p.get("built_at") or "",
            "is_latest": bool(p.get("is_latest")),
            "installed": bool(p.get("installed")),
        })

    pending = None
    if chk.get("ok") and chk.get("update_available"):
        raw_notes = list(chk.get("changelog") or [])
        simple_bullets = [_simplify_note(n) for n in raw_notes if str(n).strip()]
        simple_summary = str(chk.get("simple_explanation") or "").strip()
        if not simple_summary:
            if simple_bullets:
                simple_summary = "This new update brings: " + "; ".join(simple_bullets[:2]) + "."
            else:
                simple_summary = "A new update is ready with improvements to Orion's speed, stability, and intelligence."
        pending = {
            "package_id": chk.get("package_id") or "",
            "version": chk.get("remote_version") or "",
            "release_name": chk.get("release_name") or "New Orion Update",
            "simple_explanation": simple_summary,
            "simple_bullets": simple_bullets,
            "changelog": raw_notes,
            "research_topic": chk.get("research_topic") or "",
            "built_at": chk.get("built_at") or "",
            "changed_count": len(chk.get("changed") or []) + len(chk.get("added") or []),
        }

    return {
        "ok": True,
        "local_version": chk.get("local_version") or local_manifest()["version"],
        "update_available": bool(pending),
        "pending": pending,
        "history": entries,
    }


def apply(
    source: str | None = None,
    *,
    force: bool = False,
    progress_cb=None,
    backend_only: bool = BACKEND_ONLY_MODE,
) -> dict:
    def _emit(stage: str, pct: int, message: str, detail: str = "", file: str = "", idx: int = 0, total: int = 0) -> None:
        if progress_cb is not None:
            try:
                progress_cb({
                    "stage": stage,
                    "percent": pct,
                    "message": message,
                    "detail": detail,
                    "file": file,
                    "index": idx,
                    "total": total,
                })
            except Exception:
                pass

    _emit("checking", 8, "Reading update manifest…", str(source or default_source()))
    remote = _source_manifest(source)
    local = local_manifest()
    todo = []
    skipped = []
    for rel, info in (remote.get("files") or {}).items():
        if backend_only and not is_backend_only_path(rel):
            skipped.append(rel)
            continue
        if rel not in APP_FILES:
            continue
        cur = local["files"].get(rel)
        if force or cur is None or cur["sha256"] != info.get("sha256"):
            todo.append(rel)
    if not todo:
        _emit("complete", 100, "Already up to date.", str(local["version"]))
        return {
            "ok": True,
            "backend_only": backend_only,
            "applied": [],
            "skipped_non_backend": skipped,
            "message": "already up to date",
            "version": local["version"],
            "package_id": remote.get("id") or "",
            "release_name": remote.get("release_name") or "",
        }

    total = len(todo)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bdir = BACKUPS / stamp
    staged: dict[str, bytes] = {}
    for i, rel in enumerate(todo, 1):
        pct = 15 + int(30 * i / total)
        _emit("verifying", pct, f"Verifying {rel} ({i}/{total})…", "SHA-256 check", rel, i, total)
        data = _source_bytes(remote, rel)
        want = (remote["files"][rel] or {}).get("sha256")
        if want and sha256(data) != want:
            return {"ok": False, "error": f"hash mismatch for {rel}; update aborted", "applied": []}
        staged[rel] = data

    written: list[str] = []
    added_files: list[str] = []
    try:
        _emit("backing_up", 50, f"Backing up {total} file(s) to data/backups/{stamp}…", stamp, "", 0, total)
        bdir.mkdir(parents=True, exist_ok=True)
        for i, rel in enumerate(todo, 1):
            cur = _read(rel)
            if cur is not None:
                bp = bdir / rel
                bp.parent.mkdir(parents=True, exist_ok=True)
                bp.write_bytes(cur)
            else:
                added_files.append(rel)
            if i == total or i % 5 == 0:
                _emit("backing_up", 50 + int(15 * i / total), f"Backed up {i}/{total} file(s)…", stamp, rel, i, total)
        (bdir / "backup_meta.json").write_text(
            json.dumps({"stamp": stamp, "added_files": added_files, "previous_version": local["version"]}, indent=2),
            encoding="utf-8",
        )
        for i, (rel, data) in enumerate(staged.items(), 1):
            pct = 66 + int(20 * i / total)
            _emit("installing", pct, f"Installing {rel} ({i}/{total})…", "", rel, i, total)
            p = ROOT / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            if rel in EXECUTABLE_FILES:
                try:
                    os.chmod(p, 0o755)
                except OSError:
                    pass
            written.append(rel)
        _emit("validating", 90, "Validating Python backend & runtime files…")
        if (ROOT / "tools" / "make_app.py").is_file():
            subprocess.run(
                [sys.executable, str(ROOT / "tools" / "make_app.py")],
                cwd=str(ROOT), capture_output=True, text=True, timeout=60, check=True,
            )
        for rel in PY_SOURCES:
            p = ROOT / rel
            if p.is_file():
                py_compile.compile(str(p), doraise=True)
    except Exception as e:
        _restore(bdir, written)
        return {"ok": False, "error": f"apply failed, rolled back: {e}", "applied": []}

    new_ver = local_manifest()["version"]
    st = _load_state()
    st.update({
        "last_apply": stamp,
        "version": new_ver,
        "previous_version": local["version"],
        "package_id": remote.get("id") or "",
        "release_name": remote.get("release_name") or "",
        "changelog": list(remote.get("changelog") or []),
        "source": remote.get("_resolved_source") or (source or default_source()),
        "files": written,
    })
    _save_state(st)
    prune_backups(keep=6)
    _emit("complete", 100, f"Installed {total} file(s). Reinitiating Orion…", stamp, "", total, total)
    return {
        "ok": True,
        "applied": written,
        "backup": stamp,
        "version": new_ver,
        "package_id": st["package_id"],
        "release_name": st["release_name"],
        "restart_required": True,
    }


def _restore(bdir: Path, rels: list[str]) -> None:
    meta_path = bdir / "backup_meta.json"
    added_files: list[str] = []
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(meta, dict) and isinstance(meta.get("added_files"), list):
                added_files = [str(x) for x in meta["added_files"] if str(x) in APP_FILES]
        except Exception:
            pass
    for rel in rels:
        bp = bdir / rel
        if bp.is_file():
            dst = ROOT / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(bp.read_bytes())
            if rel in EXECUTABLE_FILES:
                try:
                    os.chmod(dst, 0o755)
                except OSError:
                    pass
    for rel in added_files:
        dst = ROOT / rel
        if dst.is_file():
            try:
                dst.unlink(missing_ok=True)
            except OSError:
                pass
    _MANIFEST_CACHE["sig"] = None


def create_direct_update(
    changes: dict[str, str],
    message: str = "",
    *,
    backend_only: bool = BACKEND_ONLY_MODE,
) -> dict:
    if not isinstance(changes, dict) or not changes:
        return {"ok": False, "error": "changes must be a non-empty {relpath: content} mapping", "applied": []}

    normalized: dict[str, bytes] = {}
    for raw_rel, content in changes.items():
        rel = _normalize_rel_path(raw_rel)
        if backend_only and not is_backend_only_path(rel):
            return {
                "ok": False,
                "error": f"refusing non-backend file in Backend-Only Mode: {rel}",
                "applied": [],
            }
        if rel not in APP_FILES:
            return {"ok": False, "error": f"refusing non-app file: {rel}", "applied": []}
        if not isinstance(content, str):
            return {"ok": False, "error": f"content for {rel} must be a UTF-8 string", "applied": []}
        if rel == "orion_ui.html" and len(content.strip()) < 100:
            return {"ok": False, "error": "refusing empty/truncated orion_ui.html", "applied": []}
        normalized[rel] = content.encode("utf-8")

    local = local_manifest()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bdir = BACKUPS / stamp
    written: list[str] = []
    try:
        for rel in normalized:
            cur = _read(rel)
            if cur is not None:
                bp = bdir / rel
                bp.parent.mkdir(parents=True, exist_ok=True)
                bp.write_bytes(cur)
        for rel, data in normalized.items():
            p = ROOT / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            if rel in EXECUTABLE_FILES:
                try:
                    os.chmod(p, 0o755)
                except OSError:
                    pass
            written.append(rel)
        if (ROOT / "tools" / "make_app.py").is_file():
            subprocess.run(
                [sys.executable, str(ROOT / "tools" / "make_app.py")],
                cwd=str(ROOT), capture_output=True, text=True, timeout=60, check=True,
            )
        for rel in PY_SOURCES:
            p = ROOT / rel
            if p.is_file():
                py_compile.compile(str(p), doraise=True)
    except Exception as e:
        _restore(bdir, written)
        return {"ok": False, "error": f"direct update failed, rolled back: {e}", "applied": []}

    st = _load_state()
    st.update({
        "last_apply": stamp,
        "version": local_manifest()["version"],
        "previous_version": local["version"],
        "files": written,
        "message": (message or "direct backend self-update")[:200],
    })
    _save_state(st)
    return {
        "ok": True,
        "applied": written,
        "backup": stamp,
        "version": st["version"],
        "message": st["message"],
        "restart_required": True,
    }


def rollback(stamp: str | None = None, *, backend_only: bool = BACKEND_ONLY_MODE) -> dict:
    if not BACKUPS.is_dir():
        return {"ok": False, "error": "no backups exist"}
    if stamp:
        bdir = BACKUPS / stamp
    else:
        dirs = sorted((p for p in BACKUPS.iterdir() if p.is_dir()), reverse=True)
        if not dirs:
            return {"ok": False, "error": "no backups exist"}
        bdir = dirs[0]
    if not bdir.is_dir():
        return {"ok": False, "error": f"backup not found: {bdir.name}"}
    rels = [str(p.relative_to(bdir)).replace("\\", "/") for p in bdir.rglob("*") if p.is_file()]
    rels = [r for r in rels if r in APP_FILES and (not backend_only or is_backend_only_path(r))]
    _restore(bdir, rels)
    for rel in PY_SOURCES:
        p = ROOT / rel
        if p.is_file():
            try:
                py_compile.compile(str(p), doraise=True)
            except py_compile.PyCompileError as e:
                return {"ok": False, "error": f"rollback left broken source {rel}: {e}"}
    st = _load_state()
    st.update({"last_rollback": bdir.name, "version": local_manifest()["version"]})
    _save_state(st)
    return {"ok": True, "restored": rels, "backup": bdir.name, "restart_required": True}


def publish(dest: str) -> dict:
    d = Path(dest).resolve()
    for rel in APP_FILES:
        data = _read(rel)
        if data is None:
            continue
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        if rel in EXECUTABLE_FILES:
            try:
                os.chmod(p, 0o755)
            except OSError:
                pass
    man = local_manifest()
    (d / "manifest.json").write_text(json.dumps(man, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "published": str(d), "version": man["version"], "file_count": len(man["files"])}


def restart_server(port: int | None = None) -> None:
    port = port or int(os.environ.get("ORION_PORT", "8080"))
    workspace = os.environ.get("ORION_WORKSPACE") or str(ROOT)
    upd_dir = os.environ.get("ORION_UPDATE_DIR") or str(UPDATES_DIR)
    log_path = str(ROOT / "server.log")
    popen_kw = "creationflags=0x00000008|0x00000200" if os.name == "nt" else "start_new_session=True"
    script = (
        "import os,subprocess,sys,time,urllib.request\n"
        f"port={port}\n"
        "for _ in range(60):\n"
        "    try:\n"
        "        urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health',timeout=1)\n"
        "        time.sleep(0.5)\n"
        "    except Exception:\n"
        "        break\n"
        "else:\n"
        "    sys.exit('old server never exited')\n"
        "time.sleep(0.4)\n"
        "env=dict(os.environ)\n"
        f"env['ORION_PORT']='{port}'\n"
        f"env['ORION_WORKSPACE']={workspace!r}\n"
        f"env['ORION_UPDATE_DIR']={upd_dir!r}\n"
        f"log=open({log_path!r},'ab')\n"
        f"p=subprocess.Popen([sys.executable, '-u', {str(ROOT / 'tools' / 'server.py')!r}],\n"
        f"    cwd={str(ROOT)!r}, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, {popen_kw})\n"
        f"open({str(ROOT / 'orion.pid')!r},'w').write(str(p.pid))\n"
    )
    kw: dict = {"cwd": str(ROOT)}
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200
    else:
        kw["start_new_session"] = True
        kw["stdin"] = subprocess.DEVNULL
    subprocess.Popen([sys.executable, "-c", script], **kw)


if __name__ == "__main__":
    args = sys.argv[1:]
    cmd = args[0] if args else "check"
    rest = args[1:]
    if cmd == "manifest":
        out = local_manifest()
    elif cmd == "state":
        out = get_update_state()
    elif cmd == "packages":
        out = {"ok": True, "updates_dir": str(UPDATES_DIR), "packages": list_packages(rest[0] if rest else None)}
    elif cmd == "check":
        out = check(rest[0] if rest else None)
    elif cmd == "apply":
        force = "--force" in rest
        pos = [a for a in rest if a != "--force"]
        out = apply(pos[0] if pos else None, force=force)
    elif cmd == "rollback":
        out = rollback(rest[0] if rest else None)
    elif cmd == "publish":
        if not rest:
            out = {"ok": False, "error": "usage: updater.py publish DEST_DIR"}
        else:
            out = publish(rest[0])
    elif cmd in ("build-package", "package"):
        name = ""
        notes: list[str] = []
        dest = None
        i = 0
        while i < len(rest):
            if rest[i] == "--name" and i + 1 < len(rest):
                name = rest[i + 1]
                i += 2
            elif rest[i] == "--note" and i + 1 < len(rest):
                notes.append(rest[i + 1])
                i += 2
            elif rest[i] == "--dest" and i + 1 < len(rest):
                dest = rest[i + 1]
                i += 2
            else:
                i += 1
        out = build_package(dest, release_name=name, changelog=notes, make_latest=True)
    else:
        out = {"ok": False, "error": f"unknown command: {cmd}"}
    print(json.dumps(out, indent=2))
