"""Provider registry, durable sign-in and real model discovery for Nix-Agent-2.

Focused on two clean, uncluttered built-in providers:

  * antigravity  Google / Antigravity (Gemini models via agy CLI / OAuth)
  * llamacpp     Local (llama.cpp) GGUF models on local GPU/CPU

Credentials and model caches live under ``data/auth`` inside this project so a
sign-in survives closing and reopening the app.

Stdlib only — no third-party dependencies required.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

AUTH_DIR = ROOT / "data" / "auth"
AUTH_DIR.mkdir(parents=True, exist_ok=True)
TOKENS_FILE = AUTH_DIR / "tokens.json"
PENDING_FILE = AUTH_DIR / "pending.json"
CACHE_FILE = AUTH_DIR / "model_cache.json"

PROVIDER_NAMES = {
    "antigravity": "Google / Antigravity",
    "llamacpp": "Local (llama.cpp)",
}
PROVIDER_IDS = tuple(PROVIDER_NAMES)

_CACHE_TTL = 600  # seconds


def _llamacpp():
    try:
        from agent.llamacpp_engine import get_llamacpp_engine
    except ImportError:
        from llamacpp_engine import get_llamacpp_engine
    return get_llamacpp_engine()


# --------------------------------------------------------------------------- #
# small json helpers
# --------------------------------------------------------------------------- #
def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default
    except Exception:
        return default


def _write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")
    try:
        os.replace(tmp, path)
    except OSError:
        tmp.replace(path)


def _http(url: str, headers: dict | None = None, timeout: int = 20) -> dict:
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _post_form(url: str, fields: dict, timeout: int = 30) -> dict:
    data = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(
        url, data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))





# --------------------------------------------------------------------------- #
# public token helpers
# --------------------------------------------------------------------------- #
def _tokens() -> dict:
    data = _read(TOKENS_FILE, {})
    return data if isinstance(data, dict) else {}


def set_token(provider: str, token: dict) -> None:
    data = _tokens()
    data[provider] = token
    _write(TOKENS_FILE, data)


_ANTIGRAVITY_FLAG = AUTH_DIR / "antigravity.json"


def antigravity_signed_in() -> bool:
    data = _read(_ANTIGRAVITY_FLAG, {})
    return bool(data.get("signedIn"))


def set_antigravity_signed_in(value: bool) -> None:
    _write(_ANTIGRAVITY_FLAG, {
        "signedIn": bool(value),
        "at": int(time.time()),
    })


def clear_token(provider: str) -> None:
    data = _tokens()
    data.pop(provider, None)
    _write(TOKENS_FILE, data)


# --------------------------------------------------------------------------- #
# model discovery
# --------------------------------------------------------------------------- #
def _agy_binary() -> str | None:
    env = (os.environ.get("NIX_AGY_BIN") or "").strip()
    if env and Path(env).is_file():
        return env
    found = shutil.which("agy")
    if found:
        return found
    local = Path.home() / "AppData" / "Local" / "agy" / "bin" / "agy.exe"
    return str(local) if local.is_file() else None


def _agy_models() -> list[dict]:
    """Real model catalog from the installed Gemini/Antigravity application."""
    exe = _agy_binary()
    if not exe:
        return []
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    try:
        proc = subprocess.run(
            [exe, "models"], capture_output=True, text=True, timeout=45,
            creationflags=flags, encoding="utf-8", errors="replace",
        )
    except Exception:
        return []
    text = proc.stdout or proc.stderr or ""
    models = []
    for line in text.splitlines():
        line = line.strip()
        if not line or "\t" not in line:
            continue
        mid, label = line.split("\t", 1)
        if mid.strip() and "orchestrator" not in mid.lower():
            models.append({"id": mid.strip(), "label": label.strip() or mid.strip()})
    return models


def _discover_antigravity() -> list[dict]:
    """Every model supported by the signed-in Antigravity account (agy catalog)."""
    if not antigravity_signed_in():
        return []
    return [{**m, "provider": "antigravity"} for m in _agy_models()]


def _discover_llamacpp() -> list[dict]:
    """Installed local GGUF models managed by ``agent/llamacpp_engine.py``."""
    return _llamacpp().list_models()


_DISCOVER = {
    "antigravity": _discover_antigravity,
    "llamacpp": _discover_llamacpp,
}


def discover(provider: str, force: bool = False) -> list[dict]:
    provider = (provider or "").strip().lower()
    if provider not in _DISCOVER:
        return []
    # Local GGUF discovery is fast and changes immediately on download/delete.
    if provider == "llamacpp":
        try:
            return _discover_llamacpp()
        except Exception:
            return []
    cache = _read(CACHE_FILE, {})
    entry = cache.get(provider) or {}
    if not force and entry.get("models") and time.time() - float(entry.get("ts", 0)) < _CACHE_TTL:
        return entry["models"]
    try:
        models = _DISCOVER[provider]()
    except Exception:
        models = entry.get("models", [])
    cache[provider] = {"models": models, "ts": time.time()}
    _write(CACHE_FILE, cache)
    return models


def all_models(force: bool = False) -> dict[str, list[dict]]:
    return {p: discover(p, force=force) for p in PROVIDER_IDS}


# --------------------------------------------------------------------------- #
# status + sign-in
# --------------------------------------------------------------------------- #
def status(provider: str) -> dict:
    provider = (provider or "").strip().lower()
    models = discover(provider)
    result = {
        "id": provider,
        "name": PROVIDER_NAMES.get(provider, provider),
        "connected": False,
        "models": len(models),
        "detail": "",
    }
    if provider == "antigravity":
        signed = antigravity_signed_in()
        result["connected"] = bool(signed and _agy_binary() and models)
        result["detail"] = (
            "Signed in — models attached to your account" if result["connected"]
            else ("Signed in — no models available" if signed else "Not signed in — use Sign in")
        )
        result["signin_url"] = "https://antigravity.google.com/"
    elif provider == "llamacpp":
        st = _llamacpp().status()
        installed_bin = bool(st.get("installed"))
        running = bool(st.get("running"))
        device_name = st.get("device_name") or "CPU"
        result["connected"] = bool(installed_bin and (running or len(models) > 0))
        result["installed"] = installed_bin
        result["running"] = running
        result["device"] = st.get("device")
        result["device_name"] = device_name
        result["active_model"] = st.get("active_model")
        result["port"] = st.get("port")
        result["mode"] = "local"
        if not installed_bin:
            result["detail"] = "llama-server not found — install llama.cpp"
        elif running:
            result["detail"] = f"Running {st.get('active_model') or 'local model'} on {device_name}"
        elif models:
            result["detail"] = f"{len(models)} local model(s) ready on {device_name}"
        else:
            result["detail"] = f"Ready on {device_name} — download a local GGUF model"
    return result


def statuses() -> list[dict]:
    return [status(p) for p in PROVIDER_IDS]


def begin_signin(provider: str, base_url: str) -> dict:
    """Start a sign-in. Returns a URL for the browser plus provider metadata.

    ``base_url`` is this server's origin, e.g. http://127.0.0.1:8081
    """
    provider = (provider or "").strip().lower()
    if provider not in PROVIDER_IDS:
        return {"ok": False, "error": "unknown provider"}
    if provider == "antigravity":
        # Reuse the app's existing nix_mcp browser OAuth / daemon login.
        return {
            "ok": True, "provider": provider,
            "url": "https://antigravity.google.com/",
            "mode": "existing-oauth",
            "endpoint": "/api/auth/login",
        }
    if provider == "llamacpp":
        return {
            "ok": True,
            "provider": provider,
            "mode": "local",
            "detail": "Local llama.cpp runs on your machine and requires no sign-in.",
        }
    return {"ok": False, "error": f"Unknown provider: {provider}"}


def signout(provider: str) -> dict:
    provider = (provider or "").strip().lower()
    if provider == "antigravity":
        set_antigravity_signed_in(False)
    elif provider == "llamacpp":
        try:
            _llamacpp().stop_server()
        except Exception:
            pass
    clear_token(provider)
    cache = _read(CACHE_FILE, {})
    cache.pop(provider, None)
    _write(CACHE_FILE, cache)
    return {"ok": True, "provider": provider}


def refresh_all() -> dict:
    """Called at app launch — refresh sessions and reload every provider's models."""
    results = {}
    results["providers"] = statuses()
    results["models"] = {k: len(v) for k, v in all_models(force=True).items()}
    return results
