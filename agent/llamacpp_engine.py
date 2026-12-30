"""Local llama.cpp runtime engine for Nix-Agent-2.

Manages local GGUF model discovery, resumable HuggingFace downloads, silent
``llama-server`` process lifecycle with automatic GPU device selection
(preferring discrete NVIDIA Vulkan/CUDA GPUs such as RTX 5050), and streaming
OpenAI-compatible chat completions on ``127.0.0.1``.

Stdlib only — no third-party dependencies required.
"""
from __future__ import annotations

import atexit
import collections
import glob
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Generator

try:
    from agent import local_runtime
except ImportError:
    import local_runtime  # type: ignore[no-redef]

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODELS_DIR = ROOT / "models"
CONFIG_PATH = ROOT / "data" / "local_models_config.json"
AETHER_CONFIG_PATH = ROOT / "data" / "aether_models_config.json"


def _load_aether_local_defaults() -> dict[str, Any]:
    """Read Aether RTX 5050 Vulkan1 runtime tuning when available."""
    try:
        if AETHER_CONFIG_PATH.is_file():
            raw = json.loads(AETHER_CONFIG_PATH.read_text(encoding="utf-8"))
            lr = raw.get("local_runtime") if isinstance(raw, dict) else None
            if isinstance(lr, dict):
                return lr
    except Exception:
        pass
    return {}


_AETHER_LOCAL = _load_aether_local_defaults()
DEFAULT_PORT = int(_AETHER_LOCAL.get("port") or 11435)
# the agent's own instructions and tools take about 25k tokens, so a small context cannot run it
DEFAULT_CTX_SIZE = max(49152, int(_AETHER_LOCAL.get("ctx_size") or 0))
IDLE_SECONDS = int(os.environ.get("NIX_LOCAL_IDLE", "900"))  # then the graphics card is given back
DEFAULT_NGL = int((_AETHER_LOCAL.get("gpu_layer_rules") or {}).get("le_6_2gb") or 99)

_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# Curated GGUF catalog optimized for 8 GB VRAM GPUs (e.g. NVIDIA RTX 5050 Laptop GPU)
MODEL_CATALOG: list[dict[str, Any]] = [
    {
        "id": "qwen2.5-coder-7b-q4",
        "name": "Qwen2.5-Coder 7B Instruct",
        "quant": "Q4_K_M",
        "size_gb": 4.7,
        "vram_gb": 5.5,
        "recommended": True,
        "tag": "Recommended for coding & agent tasks",
        "description": "Best balance of coding, tool-calling, and reasoning for 8 GB VRAM.",
        "filename": "Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf",
        "url": "https://huggingface.co/bartowski/Qwen2.5-Coder-7B-Instruct-GGUF/resolve/main/Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf",
        "ctx_default": 8192,
    },
    {
        "id": "gemma-3-4b-q4",
        "name": "Google Gemma 3 4B IT",
        "quant": "Q4_K_M",
        "size_gb": 2.5,
        "vram_gb": 3.5,
        "recommended": False,
        "tag": "Fast & lightweight",
        "description": "Fast general-purpose assistant with low VRAM footprint.",
        "filename": "google_gemma-3-4b-it-Q4_K_M.gguf",
        "url": "https://huggingface.co/bartowski/google_gemma-3-4b-it-GGUF/resolve/main/google_gemma-3-4b-it-Q4_K_M.gguf",
        "ctx_default": 8192,
    },
    {
        "id": "qwen2.5-3b-q4",
        "name": "Qwen2.5 3B Instruct",
        "quant": "Q4_K_M",
        "size_gb": 1.9,
        "vram_gb": 2.8,
        "recommended": False,
        "tag": "Ultra-fast",
        "description": "Ultra-fast local model for quick replies and lightweight tasks.",
        "filename": "Qwen2.5-3B-Instruct-Q4_K_M.gguf",
        "url": "https://huggingface.co/bartowski/Qwen2.5-3B-Instruct-GGUF/resolve/main/Qwen2.5-3B-Instruct-Q4_K_M.gguf",
        "ctx_default": 8192,
    },
]

_CATALOG_BY_ID: dict[str, dict[str, Any]] = {m["id"]: m for m in MODEL_CATALOG}
_CATALOG_BY_FILENAME: dict[str, dict[str, Any]] = {
    m["filename"].lower(): m for m in MODEL_CATALOG
}

_DEVICE_RE = re.compile(
    r"^\s*([A-Za-z0-9_.-]+)\s*:\s*(.+?)(?:\s*\((\d+)\s*MiB(?:,\s*(\d+)\s*MiB\s*free)?\))?\s*$"
)


def _find_llama_server() -> str | None:
    """Nix's own copy, then a CUDA build LM Studio holds, then PATH and WinGet, then any other build."""
    env = (os.environ.get("NIX_LLAMA_SERVER_BIN") or "").strip()
    if env and Path(env).is_file():
        return env
    ready = local_runtime.server_candidates() if os.name == "nt" else []
    for cand in ready:
        if cand.is_relative_to(local_runtime.RUNTIME_DIR) or "cuda" in cand.parent.name:
            return str(cand)

    for name in ("llama-server", "llama-server.exe"):
        found = shutil.which(name)
        if found and Path(found).is_file():
            return found

    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        candidates = [
            Path(local_app) / "Microsoft" / "WinGet" / "Links" / "llama-server.exe",
        ]
        winget_pkg_glob = str(
            Path(local_app) / "Microsoft" / "WinGet" / "Packages" / "ggml.llamacpp*" / "**" / "llama-server.exe"
        )
        for match in glob.glob(winget_pkg_glob, recursive=True):
            candidates.append(Path(match))
        for cand in candidates:
            if cand.is_file():
                return str(cand)
    return str(ready[0]) if ready else None


def _run_silent(cmd: list[str], timeout: int = 15) -> str:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=_CREATE_NO_WINDOW,
            encoding="utf-8",
            errors="replace",
            env=local_runtime.environment(cmd[0]),
        )
        return ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    except Exception:
        return ""


def _parse_version(binary: str) -> str:
    out = _run_silent([binary, "--version"], timeout=10)
    for line in out.splitlines():
        line = line.strip()
        if line.lower().startswith("version:"):
            return line.split(":", 1)[1].strip()
    return out.splitlines()[0].strip() if out else ""


def _parse_devices(binary: str) -> list[dict[str, Any]]:
    out = _run_silent([binary, "--list-devices"], timeout=15)
    devices: list[dict[str, Any]] = []
    in_section = False
    for raw_line in out.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.lower().startswith("available devices"):
            in_section = True
            continue
        if not in_section and not re.match(r"^(Vulkan|CUDA|ROCm|Metal|SYCL|RPC)\d*\s*:", line, re.I):
            continue
        m = _DEVICE_RE.match(line)
        if not m:
            continue
        dev_id, name, total_s, free_s = m.groups()
        devices.append({
            "id": dev_id.strip(),
            "name": name.strip(),
            "vram_total_mib": int(total_s) if total_s else 0,
            "vram_free_mib": int(free_s) if free_s else 0,
            "label": f"{dev_id.strip()}: {name.strip()}",
        })
    return devices


def _select_best_device(devices: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Prefer discrete NVIDIA GPU (e.g. Vulkan1 RTX 5050), then AMD, then any GPU."""
    if not devices:
        return None

    def _score(d: dict[str, Any]) -> tuple[int, int, int]:
        name_l = d["name"].lower()
        id_l = d["id"].lower()
        is_cpu = "cpu" in id_l or "microsoft basic" in name_l
        if is_cpu:
            tier = 0
        elif any(k in name_l for k in ("nvidia", "geforce", "rtx", "gtx", "quadro", "tesla")) or "cuda" in id_l:
            tier = 4
        elif any(k in name_l for k in ("amd", "radeon", "rx ")):
            tier = 3
        elif any(k in name_l for k in ("apple", "metal")):
            tier = 3
        elif any(k in name_l for k in ("intel", "arc", "uhd", "iris", "raptorlake")):
            tier = 1
        else:
            tier = 2
        return (tier, d.get("vram_free_mib", 0), d.get("vram_total_mib", 0))

    best = max(devices, key=_score)
    if "cpu" in best["id"].lower():
        return None
    return best


class LlamaCppEngine:
    """Singleton controller for local ``llama-server`` execution and GGUF management."""

    def __init__(self, models_dir: Path | str | None = None, port: int = DEFAULT_PORT) -> None:
        self._lock = threading.RLock()
        self._config_path = CONFIG_PATH
        if models_dir is not None:
            self.models_dir = Path(models_dir).expanduser().resolve()
        else:
            self.models_dir = self._load_persisted_models_dir()
        if not self.models_dir.exists():
            try:
                self.models_dir.mkdir(parents=True, exist_ok=True)
            except OSError:
                self.models_dir = DEFAULT_MODELS_DIR.resolve()
                self.models_dir.mkdir(parents=True, exist_ok=True)
        self.extra_model_dirs: list[Path] = []
        self._shared = models_dir is None   # also list the models other apps on this PC hold
        self.shared_dirs = local_runtime.model_dirs
        self._runtime_install: dict[str, Any] = {"status": "", "percent": 0.0, "error": None}
        env_dirs = (os.environ.get("NIX_LLAMA_MODELS_DIRS") or "").strip()
        if env_dirs:
            for item in env_dirs.split(os.pathsep):
                p = Path(item.strip())
                if item.strip() and p.is_dir():
                    self.extra_model_dirs.append(p)

        self.port: int = int(port)
        self.ctx_size: int = DEFAULT_CTX_SIZE
        self.ngl: int = DEFAULT_NGL

        self._binary: str | None = None
        self._version: str = ""
        self._devices: list[dict[str, Any]] = []
        self._best_device: dict[str, Any] | None = None
        self._probed: bool = False
        self._help, self._help_of = "", None

        self._proc: subprocess.Popen | None = None
        self._job: object | None = None
        self._active_model_id: str | None = None
        self._active_model_path: str | None = None
        self._log_tail: collections.deque[str] = collections.deque(maxlen=80)
        self._last_error: str | None = None

        self._downloads: dict[str, dict[str, Any]] = {}
        self._cancel_events: dict[str, threading.Event] = {}

    # ------------------------------------------------------------------ #
    # Hardware & binary probing
    # ------------------------------------------------------------------ #
    def refresh_hardware(self) -> None:
        with self._lock:
            self._binary = _find_llama_server()
            if self._binary:
                self._version = _parse_version(self._binary)
                self._devices = _parse_devices(self._binary)
                self._best_device = _select_best_device(self._devices)
            else:
                self._version = ""
                self._devices = []
                self._best_device = None
            self._probed = True

    def _supports(self, flag: str) -> bool:
        """Older builds stop at an option they do not know."""
        if self._help_of != self._binary:
            self._help, self._help_of = _run_silent([str(self._binary), "--help"], timeout=20), self._binary
        return flag in self._help

    def _ensure_probed(self) -> None:
        if not self._probed:
            self.refresh_hardware()

    # ------------------------------------------------------------------ #
    # Model directory scanning & resolution
    # ------------------------------------------------------------------ #
    def _load_persisted_models_dir(self) -> Path:
        if self._config_path.is_file():
            try:
                raw = json.loads(self._config_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    saved = str(raw.get("models_dir") or "").strip()
                    if saved:
                        p = Path(saved).expanduser().resolve()
                        if p.is_dir():
                            return p
            except Exception:
                pass
        return DEFAULT_MODELS_DIR.resolve()

    def _save_persisted_models_dir(self, target: Path) -> None:
        self._config_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"models_dir": str(target.resolve())}
        self._config_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def get_models_dir(self) -> str:
        with self._lock:
            return str(self.models_dir.resolve())

    def set_models_dir(self, path: str) -> dict[str, Any]:
        raw = str(path or "").strip()
        if not raw:
            return {"ok": False, "error": "models_dir path is required"}
        try:
            target = Path(raw).expanduser().resolve()
        except Exception as exc:
            return {"ok": False, "error": f"Invalid directory path: {exc}"}

        if target.exists():
            if not target.is_dir():
                return {"ok": False, "error": f"Path is not a directory: {target}"}
        else:
            try:
                target.relative_to(ROOT.resolve())
                in_workspace = True
            except ValueError:
                in_workspace = False
            if in_workspace:
                try:
                    target.mkdir(parents=True, exist_ok=True)
                except OSError as exc:
                    return {"ok": False, "error": f"Failed to create directory: {exc}"}
            else:
                return {"ok": False, "error": f"Directory does not exist: {target}"}

        with self._lock:
            self.models_dir = target
            try:
                self._save_persisted_models_dir(target)
            except OSError as exc:
                return {"ok": False, "error": f"Failed to persist models_dir config: {exc}"}

        installed = self.scan_installed_models()
        return {
            "ok": True,
            "models_dir": self.get_models_dir(),
            "installed": installed,
        }

    def add_model_dir(self, directory: str | Path) -> list[str]:
        p = Path(directory)
        with self._lock:
            if p.is_dir() and p not in self.extra_model_dirs and p != self.models_dir:
                self.extra_model_dirs.append(p)
            return [str(d) for d in self._all_model_dirs()]

    def _all_model_dirs(self) -> list[Path]:
        primary = Path(self.get_models_dir())
        dirs = [primary]
        for d in [*self.extra_model_dirs, *(self.shared_dirs() if self._shared else [])]:
            if d not in dirs and d.is_dir():
                dirs.append(d)
        return dirs

    def scan_installed_models(self) -> list[dict[str, Any]]:
        primary = Path(self.get_models_dir())
        if not primary.exists():
            try:
                primary.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
        found: list[dict[str, Any]] = []
        seen_names: set[str] = set()

        for base_dir in self._all_model_dirs():
            if not base_dir.is_dir():
                continue
            for p in local_runtime.gguf_files(base_dir):
                fname = p.name
                key = fname.lower()
                if key in seen_names:
                    continue
                seen_names.add(key)
                try:
                    size_bytes = p.stat().st_size
                except OSError:
                    size_bytes = 0
                cat = _CATALOG_BY_FILENAME.get(key)
                found.append({
                    "id": f"local:{p.stem}",
                    "filename": fname,
                    "name": cat["name"] if cat else p.stem,
                    "label": f"{cat['name'] if cat else p.stem} (Local)",
                    "path": str(p.resolve()),
                    "dir": str(p.parent.resolve()),
                    "size_bytes": size_bytes,
                    "size_mb": round(size_bytes / (1024 * 1024), 1),
                    "size_gb": round(size_bytes / (1024 ** 3), 2),
                    "catalog_id": cat["id"] if cat else None,
                    "context": DEFAULT_CTX_SIZE,
                    "removable": p.resolve().is_relative_to(primary.resolve()),
                    "provider": "llamacpp",
                })
        return found

    def list_models(self) -> list[dict[str, Any]]:
        """Return installed local models formatted cleanly as ``local:<stem>``."""
        return [
            {
                "id": m["id"],
                "label": m["label"],
                "name": m["name"],
                "filename": m["filename"],
                "path": m["path"],
                "provider": "llamacpp",
                "context": m["context"],
                "size_gb": m["size_gb"],
                "catalog_id": m["catalog_id"],
            }
            for m in self.scan_installed_models()
        ]

    def _resolve_model_path(self, model_id_or_path: str | None) -> tuple[Path | None, str | None]:
        """Resolve a catalog ID, ``local:<stem>``, filename, or filesystem path."""
        installed = self.scan_installed_models()
        if not model_id_or_path:
            if self._active_model_path and Path(self._active_model_path).is_file():
                p = Path(self._active_model_path)
                return p, f"local:{p.stem}"
            if installed:
                first = installed[0]
                return Path(first["path"]), first["id"]
            return None, None

        raw = str(model_id_or_path).strip()
        if raw.startswith("local:"):
            target_name = raw[len("local:"):].strip()
        else:
            target_name = raw

        # Direct path
        direct = Path(target_name)
        if direct.is_file():
            return direct.resolve(), f"local:{direct.stem}"

        # Catalog ID
        cat = _CATALOG_BY_ID.get(target_name.lower())
        if cat:
            target_fname = cat["filename"].lower()
            for m in installed:
                if m["filename"].lower() == target_fname:
                    return Path(m["path"]), m["id"]

        # Exact filename or stem match
        low = target_name.lower()
        for m in installed:
            if m["filename"].lower() == low or Path(m["filename"]).stem.lower() == low or m["id"].lower() == raw.lower():
                return Path(m["path"]), m["id"]

        return None, None

    # ------------------------------------------------------------------ #
    # Status
    # ------------------------------------------------------------------ #
    def _health_ok(self, port: int | None = None, timeout: float = 1.5) -> bool:
        p = port or self.port
        url = f"http://127.0.0.1:{p}/health"
        try:
            req = urllib.request.Request(url, method="GET")
            with _DIRECT_OPENER.open(req, timeout=timeout) as resp:
                if resp.status != 200:
                    return False
                body = resp.read().decode("utf-8", "replace")
                if not body:
                    return True
                try:
                    data = json.loads(body)
                    return str(data.get("status", "ok")).lower() in ("ok", "ready", "no slot available")
                except Exception:
                    return True
        except Exception:
            return False

    def is_running(self) -> bool:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return True
            if self._proc is not None and self._proc.poll() is not None:
                self._proc = None
        return self._health_ok(timeout=0.8)

    def status(self) -> dict[str, Any]:
        self._ensure_probed()
        installed = self.scan_installed_models()
        installed_by_fname = {m["filename"].lower(): m for m in installed}

        running = self.is_running()
        ready = self._health_ok(timeout=0.8) if running else False

        with self._lock:
            downloads_snap = {k: dict(v) for k, v in self._downloads.items()}
            active_model = self._active_model_id if running else None
            active_path = self._active_model_path if running else None
            last_error = self._last_error

        catalog_view: list[dict[str, Any]] = []
        for entry in MODEL_CATALOG:
            match = installed_by_fname.get(entry["filename"].lower())
            dl = downloads_snap.get(entry["id"])
            catalog_view.append({
                **entry,
                "installed": bool(match),
                "local_id": match["id"] if match else f"local:{Path(entry['filename']).stem}",
                "local_path": match["path"] if match else None,
                "downloading": bool(dl and dl.get("status") == "downloading"),
                "download": dl,
            })

        best = self._best_device
        device_id = best["id"] if best else None
        device_label = best["label"] if best else "CPU"

        return {
            "installed": bool(self._binary),
            "binary": self._binary,
            "version": self._version,
            "devices": list(self._devices),
            "device": device_id,
            "device_name": device_label,
            "gpu": device_label,
            "running": running,
            "ready": ready,
            "active_model": active_model,
            "active_model_path": active_path,
            "port": self.port,
            "ctx_size": self.ctx_size,
            "ngl": self.ngl,
            "models_dir": self.get_models_dir(),
            "installed_models": installed,
            "catalog": catalog_view,
            "downloads": downloads_snap,
            "last_error": last_error,
        }

    # ------------------------------------------------------------------ #
    # Background resumable model downloads
    # ------------------------------------------------------------------ #
    def download_model(self, model_id: str) -> dict[str, Any]:
        key = (model_id or "").strip().lower()
        cat = _CATALOG_BY_ID.get(key)
        if not cat:
            return {"ok": False, "error": f"Unknown catalog model: {model_id}"}

        self.models_dir.mkdir(parents=True, exist_ok=True)
        dest = self.models_dir / cat["filename"]
        if dest.is_file() and dest.stat().st_size > 0:
            return {
                "ok": True,
                "model_id": cat["id"],
                "already_installed": True,
                "path": str(dest.resolve()),
            }

        with self._lock:
            existing = self._downloads.get(cat["id"])
            if existing and existing.get("status") == "downloading":
                return {
                    "ok": True,
                    "model_id": cat["id"],
                    "already_downloading": True,
                    "progress": dict(existing),
                }
            cancel_ev = threading.Event()
            self._cancel_events[cat["id"]] = cancel_ev
            self._downloads[cat["id"]] = {
                "model_id": cat["id"],
                "filename": cat["filename"],
                "status": "downloading",
                "percent": 0.0,
                "downloaded_bytes": 0,
                "total_bytes": int(cat["size_gb"] * (1024 ** 3)),
                "downloaded_mb": 0.0,
                "total_mb": round(cat["size_gb"] * 1024, 1),
                "speed_mb_s": 0.0,
                "started_at": time.time(),
                "error": None,
            }

        t = threading.Thread(
            target=self._download_worker,
            args=(cat, dest, cancel_ev),
            name=f"llamacpp-dl-{cat['id']}",
            daemon=True,
        )
        t.start()
        return {"ok": True, "model_id": cat["id"], "started": True, "path": str(dest.resolve())}

    def download_file(self, repo: str, file: str) -> dict[str, Any]:
        """Download one GGUF of a Hugging Face repository into the models folder."""
        found = next((f for f in local_runtime.files(repo) if f["file"] == file), None)
        if not found or not found["sha256"]:
            return {"ok": False, "error": "That file is not in the repository"}
        key = f"{repo}/{file}".lower()
        dest = self.models_dir / file
        if dest.is_file():
            return {"ok": True, "model_id": key, "already_installed": True, "path": str(dest)}
        self.models_dir.mkdir(parents=True, exist_ok=True)
        part = dest.with_suffix(dest.suffix + ".part")
        left = found["size"] - (part.stat().st_size if part.is_file() else 0)
        free = shutil.disk_usage(self.models_dir).free
        if free < left + 2 * 1024 ** 3:
            return {"ok": False, "error": f"Not enough disk space: {left / 1024 ** 3:.1f} GB needed, {free / 1024 ** 3:.1f} GB free"}
        with self._lock:
            if (self._downloads.get(key) or {}).get("status") in ("downloading", "checking"):
                return {"ok": True, "model_id": key, "already_downloading": True}
            stop = self._cancel_events[key] = threading.Event()
            self._downloads[key] = {
                "model_id": key, "repo": repo, "filename": file, "status": "downloading", "percent": 0.0,
                "downloaded_bytes": 0, "total_bytes": found["size"], "speed_mb_s": 0.0, "error": None, "started_at": time.time()}
        url = f"{local_runtime.HF}/{repo}/resolve/main/{urllib.request.quote(file)}"
        threading.Thread(target=self._download_worker, daemon=True, name="llamacpp-download",
                         args=({"id": key, "url": url, "sha256": found["sha256"]}, dest, stop)).start()
        return {"ok": True, "model_id": key, "started": True, "path": str(dest)}

    def install_runtime(self) -> dict[str, Any]:
        """Fetch the official llama.cpp build for this PC into Nix's own folder."""
        with self._lock:
            if self._runtime_install["status"] in ("downloading", "checking"):
                return {"ok": True, "already_running": True}
            self._runtime_install = {"status": "downloading", "percent": 0.0, "error": None}
        state = self._runtime_install
        nvidia = any("nvidia" in d["name"].lower() for d in self._devices) or bool(shutil.which("nvidia-smi"))

        def work() -> None:
            try:
                total = sum(a["size"] for a in local_runtime.runtime_assets(nvidia)["assets"]) or 1
                done = 0

                def fetch(asset: dict, path: Path) -> None:
                    nonlocal done
                    req = urllib.request.Request(asset["url"], headers=local_runtime.UA)
                    with urllib.request.urlopen(req, timeout=60) as r, open(path, "wb") as out:
                        for chunk in iter(lambda: r.read(1024 * 1024), b""):
                            out.write(chunk)
                            done += len(chunk)
                            state["percent"] = round(min(99.0, done / total * 100), 1)

                local_runtime.install(nvidia, fetch)
                self.refresh_hardware()
                state.update(status="completed", percent=100.0)
            except Exception as exc:  # noqa: BLE001
                state.update(status="error", error=str(exc))

        threading.Thread(target=work, daemon=True, name="llamacpp-install").start()
        return {"ok": True, "started": True}

    def overview(self) -> dict[str, Any]:
        """What the Local Models page shows."""
        s = self.status()
        ram, best = local_runtime.ram_bytes(), self._best_device or {}
        vram = int(best.get("vram_total_mib") or 0) * 1024 ** 2
        for m in s["installed_models"]:
            m["fit"], m["fit_text"] = local_runtime.fit(m["size_bytes"], vram, ram)
        where = Path(self._binary) if self._binary else None
        source = "" if not where else "nix" if where.is_relative_to(local_runtime.RUNTIME_DIR) else (
            "lmstudio" if ".lmstudio" in where.parts else "system")
        version = where.parent.name.rsplit("-", 1)[-1] if source == "lmstudio" and where else s["version"]
        try:
            free = shutil.disk_usage(self.models_dir).free
        except OSError:
            free = 0
        return {**s, "version": version, "runtime_source": source, "gpu": best.get("name") or "CPU",
                "vram_total_mib": int(best.get("vram_total_mib") or 0), "ram_gb": round(ram / 1024 ** 3),
                "free_disk_gb": round(free / 1024 ** 3, 1), "runtime_install": dict(self._runtime_install)}

    def suggest(self, words: str = "") -> list[dict[str, Any]]:
        self._ensure_probed()
        vram = int((self._best_device or {}).get("vram_total_mib") or 0) * 1024 ** 2
        have = {m["filename"].lower() for m in self.scan_installed_models()}
        return [{**m, "installed": m["file"].lower() in have}
                for m in local_runtime.suggest(vram, local_runtime.ram_bytes(), words)]

    def cancel_download(self, model_id: str) -> dict[str, Any]:
        key = (model_id or "").strip().lower()
        with self._lock:
            ev = self._cancel_events.get(key)
            if ev:
                ev.set()
                return {"ok": True, "model_id": key, "cancelling": True}
        return {"ok": False, "error": f"No active download for {model_id}"}

    def _download_worker(self, cat: dict[str, Any], dest: Path, cancel_ev: threading.Event) -> None:
        mid = cat["id"]
        part = dest.with_suffix(dest.suffix + ".part")
        url = cat["url"]

        try:
            existing_bytes = part.stat().st_size if part.is_file() else 0
            headers = {"User-Agent": "Nix-Agent-2/1.0"}
            if existing_bytes > 0:
                headers["Range"] = f"bytes={existing_bytes}-"

            req = urllib.request.Request(url, headers=headers)
            try:
                resp = urllib.request.urlopen(req, timeout=60)
            except urllib.error.HTTPError as e:
                if e.code == 416 and existing_bytes > 0:
                    # Existing .part may already be complete or mismatched; restart clean
                    existing_bytes = 0
                    req = urllib.request.Request(url, headers={"User-Agent": "Nix-Agent-2/1.0"})
                    resp = urllib.request.urlopen(req, timeout=60)
                else:
                    raise

            with resp:
                status_code = getattr(resp, "status", 200)
                if status_code == 206 and existing_bytes > 0:
                    mode = "ab"
                    downloaded = existing_bytes
                    cr = resp.headers.get("Content-Range", "")
                    m = re.search(r"/(\d+)\s*$", cr)
                    if m:
                        total = int(m.group(1))
                    else:
                        cl = int(resp.headers.get("Content-Length") or 0)
                        total = existing_bytes + cl if cl else 0
                else:
                    mode = "wb"
                    downloaded = 0
                    total = int(resp.headers.get("Content-Length") or 0)

                start_ts = time.monotonic()
                session_bytes = 0
                last_update = 0.0

                with open(part, mode) as fh:
                    while True:
                        if cancel_ev.is_set():
                            with self._lock:
                                self._downloads[mid].update({
                                    "status": "cancelled",
                                    "speed_mb_s": 0.0,
                                })
                            return
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        fh.write(chunk)
                        n = len(chunk)
                        downloaded += n
                        session_bytes += n

                        now = time.monotonic()
                        if now - last_update >= 0.25:
                            elapsed = max(now - start_ts, 0.001)
                            speed = (session_bytes / (1024 * 1024)) / elapsed
                            pct = (downloaded / total * 100.0) if total > 0 else 0.0
                            with self._lock:
                                self._downloads[mid].update({
                                    "downloaded_bytes": downloaded,
                                    "total_bytes": total,
                                    "downloaded_mb": round(downloaded / (1024 * 1024), 1),
                                    "total_mb": round(total / (1024 * 1024), 1) if total else 0.0,
                                    "percent": round(min(pct, 99.9), 1),
                                    "speed_mb_s": round(speed, 2),
                                })
                            last_update = now

            if cancel_ev.is_set():
                with self._lock:
                    self._downloads[mid]["status"] = "cancelled"
                return

            if cat.get("sha256"):
                with self._lock:
                    self._downloads[mid].update({"status": "checking", "percent": 99.9, "speed_mb_s": 0.0})
                if total and part.stat().st_size != total:
                    raise RuntimeError("The connection ended early. Download again to continue where it stopped")
                if local_runtime.sha256(part) != cat["sha256"].lower():
                    part.unlink(missing_ok=True)
                    raise RuntimeError("The file did not match its checksum and was removed. Download it again")
            os.replace(part, dest)
            final_size = dest.stat().st_size
            with self._lock:
                self._downloads[mid].update({
                    "status": "completed",
                    "downloaded_bytes": final_size,
                    "total_bytes": final_size,
                    "downloaded_mb": round(final_size / (1024 * 1024), 1),
                    "total_mb": round(final_size / (1024 * 1024), 1),
                    "percent": 100.0,
                    "speed_mb_s": 0.0,
                    "path": str(dest.resolve()),
                    "error": None,
                })
        except Exception as exc:
            with self._lock:
                self._downloads[mid].update({
                    "status": "error",
                    "speed_mb_s": 0.0,
                    "error": str(exc),
                })

    def delete_model(self, model_id_or_path: str) -> dict[str, Any]:
        path, mid = self._resolve_model_path(model_id_or_path)
        if not path or not path.is_file():
            return {"ok": False, "error": f"Model not found: {model_id_or_path}"}
        if not path.resolve().is_relative_to(self.models_dir.resolve()):
            return {"ok": False, "error": "That model belongs to another app. Remove it there"}
        with self._lock:
            if self._active_model_path and Path(self._active_model_path).resolve() == path.resolve():
                self.stop_server()
        try:
            path.unlink()
            return {"ok": True, "deleted": mid, "path": str(path)}
        except OSError as exc:
            return {"ok": False, "error": str(exc)}

    # ------------------------------------------------------------------ #
    # Server lifecycle
    # ------------------------------------------------------------------ #
    def _drain_output(self, proc: subprocess.Popen) -> None:
        stream = proc.stdout
        if not stream:
            return
        try:
            for line in stream:
                text = line.rstrip()
                if text:
                    self._log_tail.append(text)
        except Exception:
            pass

    def start_server(
        self,
        model_id_or_path: str | None = None,
        ctx_size: int = DEFAULT_CTX_SIZE,
        ngl: int = DEFAULT_NGL,
        port: int = DEFAULT_PORT,
        timeout: float = 180.0,
    ) -> dict[str, Any]:
        self._ensure_probed()
        if not self._binary:
            msg = "llama-server binary not found on PATH or in WinGet packages."
            self._last_error = msg
            return {"ok": False, "error": msg}

        model_path, resolved_id = self._resolve_model_path(model_id_or_path)
        if not model_path or not model_path.is_file():
            msg = f"GGUF model not found: {model_id_or_path or '(none installed)'}"
            self._last_error = msg
            return {"ok": False, "error": msg}

        port = int(port or DEFAULT_PORT)
        ctx_size = int(ctx_size or DEFAULT_CTX_SIZE)
        ngl = int(ngl if ngl is not None else DEFAULT_NGL)

        with self._lock:
            if (
                self._proc is not None
                and self._proc.poll() is None
                and self._active_model_path == str(model_path)
                and self.port == port
                and self.ctx_size == ctx_size
                and self.ngl == ngl
                and self._health_ok(port=port, timeout=1.0)
            ):
                return {
                    "ok": True,
                    "already_running": True,
                    "port": port,
                    "model": resolved_id,
                    "model_path": str(model_path),
                    "device": self._best_device["label"] if self._best_device else "CPU",
                }

            self.stop_server()
            busy = local_runtime.clear_port(port)
            if busy:
                self._last_error = busy
                return {"ok": False, "error": busy}
            self.port = port
            self.ctx_size = ctx_size
            self.ngl = ngl
            self._log_tail.clear()
            self._last_error = None

            cmd: list[str] = [
                self._binary,
                "-m", str(model_path),
                "--host", "127.0.0.1",
                "--port", str(port),
            ]
            if self._best_device:
                # with "fit", llama.cpp itself moves only as many layers to the card as it can hold
                cmd.extend(["--device", self._best_device["id"]])
                cmd.extend(["--fit", "on"] if self._supports("--fit") else ["-ngl", str(ngl)])
            cmd.extend([
                "--ctx-size", str(ctx_size),
                "--flash-attn", "on",
                "--cache-type-k", "q8_0", "--cache-type-v", "q8_0",
                "--parallel", "1",
                "--jinja",
            ])
            if self._supports("--sleep-idle-seconds"):
                cmd.extend(["--sleep-idle-seconds", str(IDLE_SECONDS)])

            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=_CREATE_NO_WINDOW,
                    env=local_runtime.environment(self._binary),
                )
            except Exception as exc:
                self._last_error = f"Failed to launch llama-server: {exc}"
                return {"ok": False, "error": self._last_error}

            self._proc = proc
            self._job = local_runtime.die_with_nix(proc)
            self._active_model_id = resolved_id
            self._active_model_path = str(model_path)
            threading.Thread(
                target=self._drain_output,
                args=(proc,),
                name="llamacpp-log-drain",
                daemon=True,
            ).start()

        deadline = time.monotonic() + max(5.0, float(timeout))
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                tail = "\n".join(list(self._log_tail)[-12:])
                msg = f"llama-server exited early (code {proc.returncode}). {tail}".strip()
                with self._lock:
                    self._proc = None
                    self._active_model_id = None
                    self._active_model_path = None
                    self._last_error = msg
                return {"ok": False, "error": msg}
            if self._health_ok(port=port, timeout=1.0):
                return {
                    "ok": True,
                    "port": port,
                    "model": resolved_id,
                    "model_path": str(model_path),
                    "device": self._best_device["label"] if self._best_device else "CPU",
                }
            time.sleep(0.35)

        self.stop_server()
        tail = "\n".join(list(self._log_tail)[-10:])
        msg = f"Timed out waiting for llama-server /health on port {port}. {tail}".strip()
        self._last_error = msg
        return {"ok": False, "error": msg}

    def stop_server(self) -> dict[str, Any]:
        with self._lock:
            proc = self._proc
            self._proc = None
            self._active_model_id = None
            self._active_model_path = None

        if proc is None:
            return {"ok": True, "stopped": False}

        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)
        except Exception:
            pass
        return {"ok": True, "stopped": True}

    # ------------------------------------------------------------------ #
    # OpenAI-compatible streaming chat completions
    # ------------------------------------------------------------------ #
    def chat_stream(
        self,
        messages: list[dict[str, Any]],
        model: str | None = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
        tools: list[dict[str, Any]] | None = None,
        timeout: float = 300.0,
    ) -> Generator[dict[str, Any], None, None]:
        """Stream text deltas and tool calls from ``http://127.0.0.1:<port>/v1/chat/completions``.

        Always bypasses system HTTP/HTTPS proxies via ``ProxyHandler({})``.
        If ``llama-server`` is not running (or running a different local model),
        it is started automatically when ``model`` resolves to an installed GGUF.
        """
        if model:
            target_path, target_id = self._resolve_model_path(model)
            if target_path and (
                not self.is_running()
                or (self._active_model_path and Path(self._active_model_path).resolve() != target_path.resolve())
            ):
                res = self.start_server(str(target_path), ctx_size=self.ctx_size, ngl=self.ngl, port=self.port)
                if not res.get("ok"):
                    raise RuntimeError(res.get("error") or "Failed to start llama-server")
        elif not self.is_running():
            res = self.start_server(None, ctx_size=self.ctx_size, ngl=self.ngl, port=self.port)
            if not res.get("ok"):
                raise RuntimeError(res.get("error") or "llama-server is not running and no local model is installed")

        payload: dict[str, Any] = {
            "model": model or self._active_model_id or "local",
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        if tools:
            payload["tools"] = tools

        url = f"http://127.0.0.1:{self.port}/v1/chat/completions"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
            },
            method="POST",
        )

        tool_calls_acc: dict[int, dict[str, Any]] = {}
        finish_reason: str | None = None
        usage: dict[str, Any] | None = None

        with _DIRECT_OPENER.open(req, timeout=timeout) as resp:
            for raw_line in resp:
                line = raw_line.decode("utf-8", "replace").strip()
                if not line or line.startswith(":"):
                    continue
                if not line.startswith("data:"):
                    continue
                chunk_str = line[5:].strip()
                if chunk_str == "[DONE]":
                    break
                try:
                    event = json.loads(chunk_str)
                except json.JSONDecodeError:
                    continue

                if event.get("usage"):
                    usage = event["usage"]

                choices = event.get("choices") or []
                if not choices:
                    continue
                choice = choices[0]
                if choice.get("finish_reason"):
                    finish_reason = choice["finish_reason"]

                delta = choice.get("delta") or {}
                reasoning = delta.get("reasoning_content")
                if reasoning:
                    yield {"type": "reasoning", "text": reasoning}

                content = delta.get("content")
                if content:
                    yield {"type": "text", "text": content}

                tc_deltas = delta.get("tool_calls") or []
                for tc in tc_deltas:
                    idx = int(tc.get("index", 0))
                    slot = tool_calls_acc.setdefault(
                        idx,
                        {
                            "id": "",
                            "type": "function",
                            "function": {"name": "", "arguments": ""},
                        },
                    )
                    if tc.get("id"):
                        slot["id"] = tc["id"]
                    if tc.get("type"):
                        slot["type"] = tc["type"]
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        slot["function"]["name"] += fn["name"]
                    if fn.get("arguments"):
                        slot["function"]["arguments"] += fn["arguments"]

        if tool_calls_acc:
            ordered = [tool_calls_acc[i] for i in sorted(tool_calls_acc)]
            yield {"type": "tool_calls", "tool_calls": ordered}

        yield {"type": "done", "finish_reason": finish_reason, "usage": usage}


_ENGINE_LOCK = threading.Lock()
_ENGINE_INSTANCE: LlamaCppEngine | None = None


def get_llamacpp_engine() -> LlamaCppEngine:
    """Return the process-wide singleton ``LlamaCppEngine`` instance."""
    global _ENGINE_INSTANCE
    if _ENGINE_INSTANCE is None:
        with _ENGINE_LOCK:
            if _ENGINE_INSTANCE is None:
                eng = LlamaCppEngine()
                atexit.register(eng.stop_server)
                _ENGINE_INSTANCE = eng
    return _ENGINE_INSTANCE
