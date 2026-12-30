"""Google sign-in used only to call Gemini models.

Separate from the app's own login (agent/google_auth.py): its own OAuth client, which the
user creates in their Google Cloud project, and its own token file under data/auth/.
Without it, calls fall back to the Gemini API key already saved in Orion.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
BASE = "https://generativelanguage.googleapis.com/v1beta/openai"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPES = ("https://www.googleapis.com/auth/generative-language.retriever "
          "https://www.googleapis.com/auth/cloud-platform")
PREFIX = "gemini-direct/"
EFFORTS = ("low", "medium", "high")
_NOT_CHAT = ("embedding", "image", "tts", "audio", "live", "robotics", "computer-use", "omni", "aqa")

_lock = threading.RLock()
_pending: dict[str, tuple[str, str, float]] = {}  # state -> (PKCE verifier, redirect uri, started)
_models: dict = {"at": 0.0, "ids": []}


def _file(name: str) -> Path:
    return DATA / "auth" / name


def _read(name: str) -> dict:
    try:
        return json.loads(_file(name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(name: str, value: dict) -> None:
    path = _file(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def client() -> dict:
    raw = _read("gemini_client_secret.json")
    return raw.get("installed") or {}


def save_client(raw: dict) -> None:
    """Keep the "Desktop app" client file downloaded from the Google Cloud console."""
    found = (raw or {}).get("installed") or {}
    if not found.get("client_id") or not found.get("client_secret") or not found.get("project_id"):
        raise ValueError('not a "Desktop app" OAuth client file from the Google Cloud console')
    _write("gemini_client_secret.json", {"installed": {k: found[k] for k in ("client_id", "client_secret", "project_id")}})


def start_signin(redirect_uri: str) -> str:
    """The Google consent page to open. The user signs in there themselves."""
    conf = client()
    if not conf:
        raise ValueError("add your own OAuth client file first")
    verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(24)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    with _lock:
        for old, (_v, _r, at) in list(_pending.items()):
            if time.time() - at > 900:
                del _pending[old]
        _pending[state] = (verifier, redirect_uri, time.time())
    return AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": conf["client_id"], "redirect_uri": redirect_uri, "response_type": "code",
        "scope": SCOPES, "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
        "access_type": "offline", "prompt": "consent",
    })


def _token_request(fields: dict) -> dict:
    request = urllib.request.Request(TOKEN_URL, urllib.parse.urlencode(fields).encode(),
                                     {"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        try:
            reason = json.loads(exc.read()).get("error", "")
        except ValueError:
            reason = ""
        raise RuntimeError(f"Google refused the sign-in ({reason or exc.code})") from None


def finish_signin(code: str, state: str) -> None:
    with _lock:
        found = _pending.pop(state, None)
    if not found or time.time() - found[2] > 900:
        raise ValueError("this sign-in link is unknown or expired; start again")
    conf = client()
    token = _token_request({"code": code, "client_id": conf["client_id"], "client_secret": conf["client_secret"],
                            "redirect_uri": found[1], "grant_type": "authorization_code", "code_verifier": found[0]})
    if not token.get("refresh_token"):
        raise RuntimeError("Google sent no refresh token; remove the app's access and sign in again")
    _store(token, token["refresh_token"])


def _store(token: dict, refresh_token: str) -> None:
    _write("gemini_model_token.json", {"access_token": token["access_token"], "refresh_token": refresh_token,
                                       "expires_at": time.time() + int(token.get("expires_in") or 3600)})
    _models.update(at=0.0, ids=[])


def access_token(force: bool = False) -> str:
    """A live access token, refreshed when it is about to expire; "" when not signed in."""
    with _lock:
        saved, conf = _read("gemini_model_token.json"), client()
        if not saved.get("refresh_token") or not conf:
            return ""
        if not force and saved.get("expires_at", 0) - 60 > time.time():
            return saved["access_token"]
        token = _token_request({"refresh_token": saved["refresh_token"], "client_id": conf["client_id"],
                                "client_secret": conf["client_secret"], "grant_type": "refresh_token"})
        _store(token, token.get("refresh_token") or saved["refresh_token"])
        return token["access_token"]


def sign_out() -> None:
    """Forget the model sign-in. The app's own login is not touched."""
    with _lock:
        _file("gemini_model_token.json").unlink(missing_ok=True)
        _models.update(at=0.0, ids=[])


def api_key() -> str:
    saved = _read_keys()
    return (saved.get("gemini_api_key") or os.environ.get("GEMINI_API_KEY") or "").strip()


def _read_keys() -> dict:
    try:
        import sys

        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import cognitive_core

        return cognitive_core.load_provider_keys(DATA)
    except Exception:  # noqa: BLE001
        return {}


def source() -> str:
    if _read("gemini_model_token.json").get("refresh_token") and client():
        return "oauth"
    return "api_key" if api_key() else ""


def auth_headers(force_refresh: bool = False) -> dict:
    if source() == "oauth":
        return {"Authorization": f"Bearer {access_token(force_refresh)}", "x-goog-user-project": client()["project_id"]}
    key = api_key()
    if not key:
        raise RuntimeError("Gemini models are not connected: sign in or add a Gemini API key in Settings")
    return {"Authorization": f"Bearer {key}"}


def status(check: bool = False) -> dict:
    """What is connected; with `check`, also whether Google accepts it."""
    error = ""
    if check and source():
        try:
            list_models()
        except Exception as exc:  # noqa: BLE001
            code = getattr(exc, "code", None)
            error = f"Google refused it (HTTP {code})" if code else "Could not reach Google"
    return {"error": error, "source": source(), "client_added": bool(client()), "project_id": client().get("project_id", ""),
            "signed_in": source() == "oauth"}


def split_model(model: str) -> tuple[str, str]:
    """ "gemini-direct/<name>[-effort]" -> (name, effort or "")."""
    name = model[len(PREFIX):] if model.startswith(PREFIX) else model
    found = re.fullmatch(r"(.+)-(low|medium|high)", name)
    return (found[1], found[2]) if found else (name, "")


def list_models(max_age: float = 600.0) -> list[str]:
    """Chat model names Google offers this sign-in or key."""
    with _lock:
        if _models["ids"] and time.time() - _models["at"] < max_age:
            return list(_models["ids"])
    request = urllib.request.Request(f"{BASE}/models", headers=auth_headers())
    with urllib.request.urlopen(request, timeout=20) as response:
        data = json.loads(response.read()).get("data") or []
    ids = []
    for item in data:
        name = str(item.get("id") or "").removeprefix("models/")
        if name.startswith("gemini-") and not any(word in name for word in _NOT_CHAT):
            ids.append(name)
    with _lock:
        _models.update(at=time.time(), ids=ids)
    return list(ids)


def catalog() -> list[dict]:
    """Picker rows: one per model and thinking effort."""
    if not source():
        return []
    rows = []
    for name in list_models():
        thinks = re.match(r"gemini-(2\.5|3|4|helium|hydrogen|neon|carbon|argon)", name)
        for effort in EFFORTS if thinks else ("",):
            label = "Gemini API " + name.removeprefix("gemini-").replace("-", " ").title()
            rows.append({
                "id": PREFIX + name + (f"-{effort}" if effort else ""),
                "name": label + (f" ({effort.title()})" if effort else ""),
                "provider": "gemini-direct", "provider_group": "gemini", "engine": "claude_agent_sdk",
                "auth_source": source(), "requires_api_key": False, "usable": True,
                "role": "Google API · runs the Orion agent",
            })
    return rows
