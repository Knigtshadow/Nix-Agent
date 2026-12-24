"""Universal Anthropic /v1/messages Gateway for Nix Agent 2 (Claude, Google CLI agy, Nous OAuth hermes, E:\Model Vulkan1)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional

DEFAULT_NIX_GATEWAY_PORT = 18443
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _wrap_anthropic(model: str, text: str) -> Dict[str, Any]:
    return {
        "id": f"msg_{uuid.uuid4().hex[:16]}",
        "type": "message",
        "role": "assistant",
        "model": model or "nix-claude-sdk",
        "content": [{"type": "text", "text": text}],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 0, "output_tokens": max(1, len(text) // 4)},
    }


def _flatten_prompt(body: Dict[str, Any]) -> str:
    parts: List[str] = []
    sys_p = body.get("system")
    if isinstance(sys_p, str) and sys_p.strip():
        parts.append(f"[SYSTEM]: {sys_p}")
    for m in body.get("messages", []):
        c = m.get("content", "")
        if isinstance(c, list):
            c = "\n".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
        if c:
            parts.append(f"[{m.get('role', 'user').upper()}]: {c}")
    return "\n\n".join(parts)


class NixUniversalGateway:
    """Standalone Anthropic /v1/messages router for Nix Agent 2's ClaudeSDKClient."""

    def __init__(self, port: int = DEFAULT_NIX_GATEWAY_PORT, provider: str = "antigravity_cli", model: str = "gemini-4-neon-medium") -> None:
        self.port = port
        self.provider = provider
        self.model = model
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> bool:
        if self._server is not None:
            return True
        gw = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send(self, code: int, payload: Dict[str, Any]) -> None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                if self.path in ("/health", "/"):
                    self._send(200, {"ok": True, "provider": gw.provider, "model": gw.model})
                    return
                self._send(404, {"error": "not found"})

            def do_POST(self) -> None:
                n = int(self.headers.get("Content-Length", "0") or "0")
                body = json.loads((self.rfile.read(n) if n > 0 else b"{}").decode("utf-8", errors="ignore"))
                if self.path.rstrip("/") != "/v1/messages":
                    self._send(404, {"error": "not found"})
                    return
                prompt = _flatten_prompt(body)
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                if gw.provider == "antigravity_cli":
                    exe = shutil.which("agy.exe") or shutil.which("agy")
                    cmd = [exe, "-p", prompt, "--output-format", "text", "--model", gw.model] if exe else []
                    out = subprocess.run(cmd, capture_output=True, text=True, timeout=90, creationflags=flags).stdout if cmd else "agy not found"
                    self._send(200, _wrap_anthropic(gw.model, out.strip()))
                    return
                if gw.provider == "hermes_cli":
                    exe = shutil.which("hermes.exe") or shutil.which("hermes")
                    cmd = [exe, "chat", "--query-file", "-", "--oneshot", "--yolo"] if exe else []
                    out = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=90, creationflags=flags).stdout if cmd else "hermes not found"
                    self._send(200, _wrap_anthropic(gw.model, out.strip()))
                    return
                # Local llama-server fallback (127.0.0.1:18432)
                req = urllib.request.Request(
                    "http://127.0.0.1:18432/v1/chat/completions",
                    data=json.dumps({"model": gw.model or "local", "messages": [{"role": "user", "content": prompt}]}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with _OPENER.open(req, timeout=120) as r:
                    data = json.loads(r.read().decode("utf-8", errors="ignore"))
                self._send(200, _wrap_anthropic(gw.model, data["choices"][0]["message"]["content"]))

        self._server = ThreadingHTTPServer(("127.0.0.1", self.port), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True, name="NixClaudeGateway")
        self._thread.start()
        return True

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
            self._thread = None
