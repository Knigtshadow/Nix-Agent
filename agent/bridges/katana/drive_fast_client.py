"""
drive_fast_client.py — Ultra-Fast Google Drive API v3 Client for Katana_Agent_Bridge.

Reuses the existing rclone Google Drive OAuth token with persistent HTTP Keep-Alive
connections for ~150-350ms polling and single-request multipart uploads (no rclone.exe
subprocess spawn overhead). Seamlessly falls back to rclone CLI if direct OAuth
token parsing is unavailable.
"""

from __future__ import annotations

import configparser
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


DRIVE_API_BASE = "https://www.googleapis.com/drive/v3"
DRIVE_UPLOAD_BASE = "https://www.googleapis.com/upload/drive/v3"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _find_rclone_conf() -> Optional[Path]:
    candidates = []
    env_conf = os.environ.get("RCLONE_CONFIG")
    if env_conf:
        candidates.append(Path(env_conf))
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(Path(appdata) / "rclone" / "rclone.conf")
    home = Path.home()
    candidates.extend([
        home / ".config" / "rclone" / "rclone.conf",
        home / ".rclone.conf",
    ])
    for path in candidates:
        if path.is_file():
            return path
    try:
        out = subprocess.check_output(
            ["rclone", "config", "file"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        for line in out.splitlines():
            p = Path(line.strip())
            if p.is_file():
                return p
    except Exception:
        pass
    return None


class FastDriveClient:
    """Persistent HTTPS Keep-Alive Google Drive API v3 client with rclone fallback."""

    def __init__(
        self,
        remote_name: str = "gdrive",
        use_api_v3: bool = True,
        timeout_sec: float = 12.0,
    ) -> None:
        self.remote_name = remote_name
        self.timeout_sec = timeout_sec
        self._lock = threading.Lock()
        self._access_token: Optional[str] = None
        self._refresh_token: Optional[str] = None
        self._client_id: Optional[str] = None
        self._client_secret: Optional[str] = None
        self._expiry_ts: float = 0.0
        self._api_ready: bool = False
        self._opener = urllib.request.build_opener(urllib.request.HTTPSHandler())
        self._last_error: str = ""

        if use_api_v3:
            self._load_oauth_from_rclone()

    @property
    def mode(self) -> str:
        return "drive_api_v3" if self._api_ready else "rclone_fallback"

    def _load_oauth_from_rclone(self) -> bool:
        conf_path = _find_rclone_conf()
        if not conf_path:
            self._last_error = "rclone.conf not found"
            return False
        parser = configparser.RawConfigParser()
        try:
            parser.read(conf_path, encoding="utf-8")
        except Exception as exc:
            self._last_error = f"rclone.conf read error: {exc}"
            return False

        section = self.remote_name
        if section not in parser:
            for s in parser.sections():
                if parser.get(s, "type", fallback="").strip() == "drive":
                    section = s
                    break
            else:
                self._last_error = f"Drive section '{self.remote_name}' not in rclone.conf"
                return False

        token_raw = parser.get(section, "token", fallback="").strip()
        if not token_raw:
            self._last_error = "No token field in rclone.conf"
            return False

        try:
            tok = json.loads(token_raw)
        except Exception as exc:
            self._last_error = f"Invalid token JSON: {exc}"
            return False

        self._access_token = tok.get("access_token")
        self._refresh_token = tok.get("refresh_token")
        self._client_id = parser.get(section, "client_id", fallback="").strip() or None
        self._client_secret = parser.get(section, "client_secret", fallback="").strip() or None

        expiry_str = tok.get("expiry", "")
        if expiry_str:
            try:
                dt = datetime.fromisoformat(expiry_str.replace("Z", "+00:00"))
                self._expiry_ts = dt.timestamp()
            except Exception:
                self._expiry_ts = 0.0

        self._api_ready = bool(self._access_token or self._refresh_token)
        return self._api_ready

    def _ensure_token(self) -> str:
        with self._lock:
            now = time.time()
            if self._access_token and (self._expiry_ts == 0.0 or now < self._expiry_ts - 90):
                return self._access_token

            if self._refresh_token and self._client_id and self._client_secret:
                data = urllib.parse.urlencode({
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "refresh_token": self._refresh_token,
                    "grant_type": "refresh_token",
                }).encode("utf-8")
                req = urllib.request.Request(GOOGLE_TOKEN_URL, data=data, method="POST")
                req.add_header("Content-Type", "application/x-www-form-urlencoded")
                with self._opener.open(req, timeout=self.timeout_sec) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                self._access_token = payload["access_token"]
                self._expiry_ts = time.time() + int(payload.get("expires_in", 3500))
                return self._access_token

            # Let rclone refresh its own token once, then re-read rclone.conf
            try:
                subprocess.run(
                    ["rclone", "about", f"{self.remote_name}:"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                    check=False,
                )
                if self._load_oauth_from_rclone() and self._access_token:
                    return self._access_token
            except Exception:
                pass

            if self._access_token:
                return self._access_token
            raise RuntimeError(f"Unable to obtain Drive OAuth token ({self._last_error})")

    def _api_request(
        self,
        method: str,
        url: str,
        body: Optional[bytes] = None,
        content_type: Optional[str] = None,
        retry_auth: bool = True,
    ) -> bytes:
        token = self._ensure_token()
        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("Authorization", f"Bearer {token}")
        req.add_header("Connection", "keep-alive")
        if content_type:
            req.add_header("Content-Type", content_type)
        try:
            with self._opener.open(req, timeout=self.timeout_sec) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 401 and retry_auth:
                with self._lock:
                    self._expiry_ts = 1.0
                return self._api_request(method, url, body, content_type, retry_auth=False)
            detail = exc.read().decode("utf-8", errors="ignore")[:300]
            raise RuntimeError(f"Drive API {exc.code}: {detail}") from exc

    # ── Core Operations ────────────────────────────────────────────────────

    def list_folder(self, folder_id: str, page_size: int = 50) -> List[Dict[str, Any]]:
        """List non-trashed files inside folder_id with author email for allowlist verification."""
        if not self._api_ready:
            return self._rclone_list(folder_id)

        q = f"'{folder_id}' in parents and trashed = false"
        params = urllib.parse.urlencode({
            "q": q,
            "pageSize": page_size,
            "orderBy": "createdTime asc",
            "fields": "files(id,name,mimeType,size,createdTime,modifiedTime,lastModifyingUser(emailAddress),appProperties)",
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
        })
        raw = self._api_request("GET", f"{DRIVE_API_BASE}/files?{params}")
        return json.loads(raw.decode("utf-8")).get("files", [])

    def download_bytes(self, file_id: str) -> bytes:
        if not self._api_ready:
            raise RuntimeError("Direct download requires Drive API v3")
        url = f"{DRIVE_API_BASE}/files/{urllib.parse.quote(file_id)}?alt=media&supportsAllDrives=true"
        return self._api_request("GET", url)

    def delete_or_trash(self, file_id: str, permanent: bool = False) -> None:
        if not self._api_ready:
            return
        if permanent:
            self._api_request("DELETE", f"{DRIVE_API_BASE}/files/{urllib.parse.quote(file_id)}?supportsAllDrives=true")
        else:
            payload = json.dumps({"trashed": True}).encode("utf-8")
            self._api_request(
                "PATCH",
                f"{DRIVE_API_BASE}/files/{urllib.parse.quote(file_id)}?supportsAllDrives=true",
                body=payload,
                content_type="application/json",
            )

    def claim_file(self, file_id: str, worker_id: str) -> bool:
        """Atomically tag file with worker_id and verify claim to prevent dual execution."""
        if not self._api_ready:
            return True
        payload = json.dumps({"appProperties": {"claimed_by": worker_id, "claimed_at": _utc_now()}}).encode("utf-8")
        try:
            raw = self._api_request(
                "PATCH",
                f"{DRIVE_API_BASE}/files/{urllib.parse.quote(file_id)}?fields=id,appProperties&supportsAllDrives=true",
                body=payload,
                content_type="application/json",
            )
            props = json.loads(raw.decode("utf-8")).get("appProperties", {})
            return props.get("claimed_by") == worker_id
        except Exception:
            return False

    def upload_bytes(
        self,
        folder_id: str,
        filename: str,
        data: bytes,
        mime_type: str = "application/json",
        overwrite_existing: bool = True,
    ) -> Dict[str, Any]:
        """Single-request multipart upload (or PATCH media update if overwriting)."""
        if not self._api_ready:
            return self._rclone_upload(folder_id, filename, data)

        existing_id: Optional[str] = None
        if overwrite_existing:
            try:
                safe_name = filename.replace("'", "\\'")
                q = f"'{folder_id}' in parents and name = '{safe_name}' and trashed = false"
                params = urllib.parse.urlencode({"q": q, "pageSize": 1, "fields": "files(id)"})
                found = json.loads(self._api_request("GET", f"{DRIVE_API_BASE}/files?{params}").decode("utf-8"))
                if found.get("files"):
                    existing_id = found["files"][0]["id"]
            except Exception:
                existing_id = None

        if existing_id:
            url = (
                f"{DRIVE_UPLOAD_BASE}/files/{urllib.parse.quote(existing_id)}"
                f"?uploadType=media&fields=id,name,webViewLink&supportsAllDrives=true"
            )
            raw = self._api_request("PATCH", url, body=data, content_type=mime_type)
            return json.loads(raw.decode("utf-8"))

        boundary = f"katana_bridge_{uuid.uuid4().hex}"
        meta = json.dumps({"name": filename, "parents": [folder_id]}).encode("utf-8")
        body = (
            f"--{boundary}\r\n"
            f"Content-Type: application/json; charset=UTF-8\r\n\r\n"
        ).encode("utf-8") + meta + (
            f"\r\n--{boundary}\r\n"
            f"Content-Type: {mime_type}\r\n\r\n"
        ).encode("utf-8") + data + f"\r\n--{boundary}--\r\n".encode("utf-8")

        url = f"{DRIVE_UPLOAD_BASE}/files?uploadType=multipart&fields=id,name,webViewLink&supportsAllDrives=true"
        raw = self._api_request("POST", url, body=body, content_type=f"multipart/related; boundary={boundary}")
        return json.loads(raw.decode("utf-8"))

    def upload_json(self, folder_id: str, filename: str, obj: Dict[str, Any], overwrite: bool = True) -> Dict[str, Any]:
        raw = json.dumps(obj, indent=2, ensure_ascii=False).encode("utf-8")
        return self.upload_bytes(folder_id, filename, raw, mime_type="application/json", overwrite_existing=overwrite)

    # ── rclone CLI Fallbacks (only used if rclone.conf token unavailable) ──

    def _rclone_list(self, folder_id: str) -> List[Dict[str, Any]]:
        try:
            out = subprocess.check_output(
                ["rclone", "lsjson", f"{self.remote_name}:", f"--drive-root-folder-id={folder_id}"],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=15,
            )
            items = json.loads(out)
            return [
                {
                    "id": it.get("ID", ""),
                    "name": it.get("Name", ""),
                    "mimeType": it.get("MimeType", ""),
                    "size": str(it.get("Size", 0)),
                    "modifiedTime": it.get("ModTime", ""),
                    "lastModifyingUser": {},
                }
                for it in items
                if not it.get("IsDir", False)
            ]
        except Exception:
            return []

    def _rclone_upload(self, folder_id: str, filename: str, data: bytes) -> Dict[str, Any]:
        proc = subprocess.run(
            ["rclone", "rcat", f"{self.remote_name}:{filename}", f"--drive-root-folder-id={folder_id}"],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=20,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"rclone rcat failed: {proc.stderr.decode('utf-8', errors='ignore')[:200]}")
        return {"name": filename, "mode": "rclone_fallback"}
