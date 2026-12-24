"""Authentication, Google sign-in, and daemon discovery for nix-mcp."""
from __future__ import annotations

import atexit
import base64
import ctypes
import hashlib
import html
import json
import os
import secrets
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

DEFAULT_OAUTH_CLIENT_ID = "1071006060591-tmhssin2h21lcre235vtolojh4g403ep.apps.googleusercontent.com"
DEFAULT_OAUTH_SCOPES = (
    "https://www.googleapis.com/auth/cloud-platform",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/cclog",
    "https://www.googleapis.com/auth/experimentsandconfigs",
    "https://www.googleapis.com/auth/aicode",
)
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"
LS_API_SERVER_URL = "https://generativelanguage.googleapis.com"
LS_CLOUD_CODE_ENDPOINT = "https://daily-cloudcode-pa.googleapis.com"


def mask_token(token: str | None) -> str:
    if not token:
        return ""
    s = str(token).strip()
    if len(s) <= 6:
        return "*" * len(s)
    return f"{s[:3]}{'*' * min(12, len(s) - 6)}{s[-3:]}"


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return code.value == STILL_ACTIVE
            return True
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@dataclass
class DaemonEndpoint:
    pid: int
    http_port: int
    https_port: int
    csrf_token: str
    ls_version: str = ""
    source: str = "discovered"

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.http_port}"

    def rpc(self, method: str, payload: dict[str, Any] | None = None, timeout: float = 15.0) -> dict[str, Any]:
        url = f"{self.base_url}/exa.language_server_pb.LanguageServerService/{method}"
        body = json.dumps(payload or {}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Connect-Protocol-Version": "1",
                "x-codeium-csrf-token": self.csrf_token,
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw.strip() else {}


def discover_daemons(daemon_dir: str | Path) -> list[DaemonEndpoint]:
    dpath = Path(daemon_dir).expanduser()
    if not dpath.is_dir():
        return []
    files = sorted(dpath.glob("hub_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    out: list[DaemonEndpoint] = []
    for f in files:
        try:
            meta = json.loads(f.read_text(encoding="utf-8", errors="replace"))
        except Exception:  # noqa: BLE001
            continue
        pid = int(meta.get("pid") or 0)
        http_port = int(meta.get("httpPort") or 0)
        https_port = int(meta.get("httpsPort") or 0)
        csrf = str(meta.get("csrfToken") or "")
        if not (pid and http_port and csrf):
            continue
        if not _pid_alive(pid):
            continue
        out.append(
            DaemonEndpoint(
                pid=pid,
                http_port=http_port,
                https_port=https_port,
                csrf_token=csrf,
                ls_version=str(meta.get("lsVersion") or ""),
                source=str(f),
            )
        )
    return out


class DaemonManager:
    """Finds or launches a Nix Agent Language Server daemon."""

    def __init__(self, cfg: dict[str, Any]):
        self.cfg = cfg
        self._lock = threading.Lock()
        self._cached: DaemonEndpoint | None = None
        self._spawned_proc: subprocess.Popen[bytes] | None = None
        atexit.register(self.shutdown)

    def _probe(self, ep: DaemonEndpoint) -> bool:
        try:
            ep.rpc("GetAuthStatus", {}, timeout=2.5)
            return True
        except Exception:  # noqa: BLE001
            return False

    def get_daemon(self, *, allow_launch: bool = True) -> DaemonEndpoint | None:
        with self._lock:
            if self._cached and _pid_alive(self._cached.pid) and self._probe(self._cached):
                return self._cached
            self._cached = None

            candidates = discover_daemons(self.cfg.get("daemon_dir", ""))
            first_alive: DaemonEndpoint | None = None
            for ep in candidates:
                try:
                    auth = ep.rpc("GetAuthStatus", {}, timeout=2.5)
                    if first_alive is None:
                        first_alive = ep
                    if auth.get("authResult", {}).get("hasValidAuth"):
                        self._cached = ep
                        return ep
                except Exception:  # noqa: BLE001
                    continue
            if first_alive is not None:
                self._cached = first_alive
                return first_alive

            if allow_launch and self.cfg.get("auto_launch_ls", True):
                launched = self._launch_standalone()
                if launched:
                    self._cached = launched
                    return launched
            return None

    def _launch_standalone(self) -> DaemonEndpoint | None:
        ls_bin = str(self.cfg.get("ls_binary") or "").strip()
        if not ls_bin or not Path(ls_bin).is_file():
            return None
        http_port = _free_port()
        https_port = _free_port()
        csrf = str(uuid.uuid4())
        args = [
            ls_bin,
            "--standalone",
            "--headless",
            "--override_ide_name", "antigravity",
            "--subclient_type", "hub",
            "--override_ide_version", "2.33.0",
            "--override_user_agent_name", "antigravity",
            "--http_server_port", str(http_port),
            "--https_server_port", str(https_port),
            "--csrf_token", csrf,
            "--app_data_dir", "antigravity",
            "--api_server_url", LS_API_SERVER_URL,
            "--cloud_code_endpoint", LS_CLOUD_CODE_ENDPOINT,
        ]
        creationflags = 0x08000000 if os.name == "nt" else 0
        proc = subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
        self._spawned_proc = proc
        ep = DaemonEndpoint(
            pid=proc.pid,
            http_port=http_port,
            https_port=https_port,
            csrf_token=csrf,
            ls_version="standalone",
            source="spawned",
        )
        deadline = time.time() + 18.0
        while time.time() < deadline:
            if proc.poll() is not None:
                return None
            if self._probe(ep):
                return ep
            time.sleep(0.35)
        return None

    def reset_cache(self, *, logout_rpc: bool = True) -> None:
        with self._lock:
            ep = self._cached
            self._cached = None
        if logout_rpc and ep is not None:
            try:
                ep.rpc("Logout", {}, timeout=3.0)
            except Exception:  # noqa: BLE001
                pass
        self.shutdown()

    def shutdown(self) -> None:
        proc = self._spawned_proc
        self._spawned_proc = None
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:  # noqa: BLE001
                try:
                    proc.kill()
                except Exception:  # noqa: BLE001
                    pass


_DPAPI_PREFIX = "dpapi:"
_SENSITIVE_TOKEN_KEYS = ("access_token", "refresh_token", "client_secret")


def _dpapi_protect(plaintext: str) -> str:
    if os.name != "nt" or not plaintext or plaintext.startswith(_DPAPI_PREFIX):
        return plaintext
    try:
        import base64
        import ctypes
        from ctypes import wintypes

        class _DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

        raw = plaintext.encode("utf-8")
        in_buf = ctypes.create_string_buffer(raw, len(raw))
        in_blob = _DATA_BLOB(len(raw), in_buf)
        out_blob = _DATA_BLOB()
        if ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(in_blob), None, None, None, None, 0x01, ctypes.byref(out_blob)
        ):
            try:
                protected = ctypes.string_at(out_blob.pbData, out_blob.cbData)
                return _DPAPI_PREFIX + base64.b64encode(protected).decode("ascii")
            finally:
                ctypes.windll.kernel32.LocalFree(out_blob.pbData)
    except Exception:  # noqa: BLE001
        pass
    return plaintext


def _dpapi_unprotect(value: str) -> str:
    if os.name != "nt" or not isinstance(value, str) or not value.startswith(_DPAPI_PREFIX):
        return value
    try:
        import base64
        import ctypes
        from ctypes import wintypes

        class _DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

        raw = base64.b64decode(value[len(_DPAPI_PREFIX) :])
        in_buf = ctypes.create_string_buffer(raw, len(raw))
        in_blob = _DATA_BLOB(len(raw), in_buf)
        out_blob = _DATA_BLOB()
        if ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(in_blob), None, None, None, None, 0x01, ctypes.byref(out_blob)
        ):
            try:
                return ctypes.string_at(out_blob.pbData, out_blob.cbData).decode("utf-8")
            finally:
                ctypes.windll.kernel32.LocalFree(out_blob.pbData)
    except Exception:  # noqa: BLE001
        pass
    return ""


class OAuthCredentialStore:
    """Manages standalone OAuth2 credentials at ``~/.nix-mcp/auth.json``.

    On Windows, sensitive token fields are encrypted at rest with DPAPI
    (``CryptProtectData``, current-user scope) while remaining backward-compatible
    with existing plaintext files.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser()

    def exists(self) -> bool:
        return self.path.is_file()

    def load(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return {}
            out = dict(data)
            for k in _SENSITIVE_TOKEN_KEYS:
                if isinstance(out.get(k), str) and out[k].startswith(_DPAPI_PREFIX):
                    out[k] = _dpapi_unprotect(out[k])
            return out
        except Exception:  # noqa: BLE001
            return {}

    def save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        to_write = dict(data)
        for k in _SENSITIVE_TOKEN_KEYS:
            if isinstance(to_write.get(k), str) and to_write[k]:
                to_write[k] = _dpapi_protect(to_write[k])
        self.path.write_text(json.dumps(to_write, indent=2), encoding="utf-8")
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def clear(self) -> bool:
        if self.path.is_file():
            self.path.unlink()
            return True
        return False

    def is_expired(self, data: dict[str, Any], buffer_sec: int = 90) -> bool:
        exp = data.get("expires_at")
        if exp is None:
            return False
        try:
            return float(exp) - buffer_sec <= time.time()
        except (TypeError, ValueError):
            return False

    def refresh_if_needed(self) -> dict[str, Any]:
        data = self.load()
        if not data or not data.get("access_token"):
            return {}
        if not self.is_expired(data):
            return data
        refresh_tok = data.get("refresh_token")
        client_id = data.get("client_id") or os.environ.get("ANTIGRAVITY_OAUTH_CLIENT_ID")
        if not refresh_tok or not client_id:
            return data
        form: dict[str, str] = {
            "client_id": client_id,
            "refresh_token": refresh_tok,
            "grant_type": "refresh_token",
        }
        client_secret = data.get("client_secret") or os.environ.get("ANTIGRAVITY_OAUTH_CLIENT_SECRET")
        if client_secret:
            form["client_secret"] = client_secret
        req = urllib.request.Request(
            GOOGLE_TOKEN_URL,
            data=urllib.parse.urlencode(form).encode("utf-8"),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                tok = json.loads(resp.read().decode("utf-8"))
            data["access_token"] = tok.get("access_token", data["access_token"])
            if tok.get("expires_in"):
                data["expires_at"] = time.time() + float(tok["expires_in"])
            if tok.get("scope"):
                data["scope"] = tok["scope"]
            self.save(data)
        except Exception:  # noqa: BLE001
            pass
        return data


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def oauth_pkce_sign_in(
    store: OAuthCredentialStore,
    *,
    client_id: str | None = None,
    client_secret: str | None = None,
    scopes: tuple[str, ...] = DEFAULT_OAUTH_SCOPES,
    timeout: float = 180.0,
    open_browser: bool = True,
    select_account: bool = True,
) -> dict[str, Any]:
    cid = (client_id or os.environ.get("ANTIGRAVITY_OAUTH_CLIENT_ID") or DEFAULT_OAUTH_CLIENT_ID).strip()
    csec = (client_secret or os.environ.get("ANTIGRAVITY_OAUTH_CLIENT_SECRET") or "").strip()
    verifier, challenge = _pkce_pair()
    state = secrets.token_urlsafe(24)
    result: dict[str, Any] = {}
    done_ev = threading.Event()

    class _CallbackHandler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlsplit(self.path)
            if parsed.path != "/auth/callback":
                self.send_response(404)
                self.end_headers()
                self.wfile.write(b"Not found")
                return
            qs = urllib.parse.parse_qs(parsed.query)
            if (qs.get("state") or [None])[0] != state:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"Invalid OAuth state")
                return
            if "error" in qs:
                result["error"] = (qs.get("error") or ["oauth_error"])[0]
                page = f"<h1>Sign-in failed</h1><p>{html.escape(str(result['error']))}</p>"
                self.send_response(400)
            else:
                result["code"] = (qs.get("code") or [""])[0]
                page = "<h1>Signed in to Nix Agent MCP</h1><p>You can close this browser tab.</p>"
                self.send_response(200)
            body = f"<!doctype html><html><body style='font-family:system-ui;margin:3em'>{page}</body></html>".encode("utf-8")
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            done_ev.set()

    httpd = HTTPServer(("127.0.0.1", 0), _CallbackHandler)
    port = httpd.server_address[1]
    redirect_uri = f"http://127.0.0.1:{port}/auth/callback"

    auth_params = {
        "client_id": cid,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(scopes),
        "access_type": "offline",
        "prompt": "select_account consent" if select_account else "consent",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state,
    }
    auth_url = f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(auth_params)}"

    def _serve() -> None:
        while not done_ev.is_set():
            httpd.handle_request()

    httpd.timeout = 0.5
    t = threading.Thread(target=_serve, daemon=True)
    t.start()
    try:
        if open_browser:
            webbrowser.open(auth_url)
        if not done_ev.wait(timeout):
            raise TimeoutError(f"OAuth sign-in timed out after {int(timeout)}s. URL: {auth_url}")
        if result.get("error"):
            raise RuntimeError(f"Google OAuth returned error: {result['error']}")
        code = result.get("code")
        if not code:
            raise RuntimeError("Missing authorization code in OAuth callback")

        form: dict[str, str] = {
            "client_id": cid,
            "code": code,
            "code_verifier": verifier,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        }
        if csec:
            form["client_secret"] = csec
        req = urllib.request.Request(
            GOOGLE_TOKEN_URL,
            data=urllib.parse.urlencode(form).encode("utf-8"),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                tok = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")[:400]
            raise RuntimeError(f"OAuth token exchange failed (HTTP {e.code}): {detail}") from e

        email = ""
        name = ""
        access_token = tok.get("access_token", "")
        if access_token:
            try:
                ureq = urllib.request.Request(
                    GOOGLE_USERINFO_URL,
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                with urllib.request.urlopen(ureq, timeout=10) as ur:
                    uinfo = json.loads(ur.read().decode("utf-8"))
                email = str(uinfo.get("email") or "")
                name = str(uinfo.get("name") or "")
            except Exception:  # noqa: BLE001
                pass

        saved = {
            "client_id": cid,
            "access_token": access_token,
            "refresh_token": tok.get("refresh_token", ""),
            "token_type": tok.get("token_type", "Bearer"),
            "scope": tok.get("scope", " ".join(scopes)),
            "expires_at": time.time() + float(tok.get("expires_in") or 3600),
            "email": email,
            "name": name,
            "updated_at": time.time(),
        }
        store.save(saved)
        return {
            "ok": True,
            "mode": "oauth_pkce",
            "email": email,
            "name": name,
            "auth_url": auth_url,
            "masked_token": mask_token(access_token),
        }
    finally:
        done_ev.set()
        try:
            httpd.server_close()
        except Exception:  # noqa: BLE001
            pass


def ls_sign_in_browser(
    daemon: DaemonEndpoint,
    *,
    is_gcp_tos: bool = False,
    additional_scopes: list[str] | None = None,
    timeout: float = 180.0,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"isGcpTos": bool(is_gcp_tos)}
    if additional_scopes:
        payload["additionalScopes"] = list(additional_scopes)
    res = daemon.rpc("LoginWithBrowser", payload, timeout=timeout)
    auth_res = res.get("authResult", {})
    status = daemon.rpc("GetUserStatus", {}, timeout=10.0)
    us = status.get("userStatus", {})
    plan = us.get("planStatus", {}).get("planInfo", {})
    return {
        "ok": bool(auth_res.get("hasValidAuth", True)),
        "mode": "language_server",
        "email": us.get("email") or "",
        "name": us.get("name") or "",
        "plan": plan.get("planName") or "",
        "teams_tier": plan.get("teamsTier") or "",
        "granted_scopes": auth_res.get("grantedScopes") or [],
    }
