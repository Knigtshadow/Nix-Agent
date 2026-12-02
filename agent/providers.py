"""Provider registry, durable sign-in and real model discovery for Nix-Agent-2.

Three independent providers are supported, each with its OWN credential and
its OWN dynamically discovered model list:

  * nous         Nous Portal (local Hermes proxy on 127.0.0.1:8645)
  * antigravity  Antigravity / agy CLI (Gemini 4 Neon, Carbon, Hydrogen, ...)

Credentials and model caches live under ``data/auth`` inside this project so a
sign-in survives closing and reopening the app. The Gemini token is also
refreshed from the local Google session when it expires.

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
    "nous": "Nous Portal",
    "antigravity": "Antigravity",
}
PROVIDER_IDS = tuple(PROVIDER_NAMES)

NOUS_PROXY = os.environ.get("NIX_PROXY", "http://127.0.0.1:8645").rstrip("/")

_CACHE_TTL = 600  # seconds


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
def _discover_nous() -> list[dict]:
    data = _http(NOUS_PROXY + "/v1/models", timeout=20)
    models = []
    for m in data.get("data", []):
        mid = str(m.get("id") or "")
        if not mid or mid.endswith(":batch"):
            continue
        # Nous Portal: show ONLY free models (the user's explicit requirement).
        pricing = m.get("pricing") or {}
        free = (
            str(pricing.get("prompt", "")) == "0"
            and str(pricing.get("completion", "")) == "0"
        ) or mid.endswith(":free")
        if not free:
            continue
        models.append({
            "id": mid,
            "label": m.get("name") or mid,
            "provider": "nous",
            "context": m.get("context_length") or m.get("contextLength") or 0,
        })
    return models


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


_DISCOVER = {
    "nous": _discover_nous,
    "antigravity": _discover_antigravity,
}


def discover(provider: str, force: bool = False) -> list[dict]:
    provider = (provider or "").strip().lower()
    if provider not in _DISCOVER:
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
def _nous_signed_in() -> bool:
    try:
        data = _http(NOUS_PROXY + "/v1/models", timeout=6)
        return bool(data.get("data"))
    except Exception:
        return False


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
    if provider == "nous":
        result["connected"] = _nous_signed_in()
        result["detail"] = (
            "Signed in via Nous Portal / Hermes" if result["connected"]
            else "Not signed in — use Sign in with Nous Portal"
        )
        result["signin_url"] = "nous-oauth"
    elif provider == "antigravity":
        signed = antigravity_signed_in()
        result["connected"] = bool(signed and _agy_binary() and models)
        result["detail"] = (
            "Signed in — models attached to your account" if result["connected"]
            else ("Signed in — no models available" if signed else "Not signed in — use Sign in")
        )
        result["signin_url"] = "https://antigravity.google.com/"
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
    if provider == "nous":
        return {
            "ok": True, "provider": provider,
            "url": "https://portal.nousresearch.com",
            "command": ["hermes", "auth", "add", "nous", "--type", "oauth"],
            "mode": "cli-browser",
        }
    if provider == "antigravity":
        # Reuse the app's existing nix_mcp browser OAuth / daemon login.
        return {
            "ok": True, "provider": provider,
            "url": "https://antigravity.google.com/",
            "mode": "existing-oauth",
            "endpoint": "/api/auth/login",
        }
    return {"ok": False, "error": f"Unknown provider: {provider}"}


def signout(provider: str) -> dict:
    provider = (provider or "").strip().lower()
    if provider == "antigravity":
        set_antigravity_signed_in(False)
    if provider == "nous":
        try:
            subprocess.run(["hermes", "auth", "logout", "nous"], capture_output=True,
                           text=True, timeout=30,
                           creationflags=0x08000000 if os.name == "nt" else 0)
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
    try:
        subprocess.run(["hermes", "auth", "refresh", "nous"], capture_output=True,
                       text=True, timeout=20,
                       creationflags=0x08000000 if os.name == "nt" else 0)
    except Exception:
        pass
    results["providers"] = statuses()
    results["models"] = {k: len(v) for k, v in all_models(force=True).items()}
    return results
