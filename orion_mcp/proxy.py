"""OpenAI-compatible HTTP gateway for Orion MCP (stdlib only)."""

from __future__ import annotations

import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from .client import OrionClient, OrionClientError

log = logging.getLogger(__name__)


MAX_BODY_BYTES = 10 * 1024 * 1024  # 10 MiB request body cap
_LOCAL_ORIGINS = ("http://127.0.0.1", "http://localhost", "https://127.0.0.1", "https://localhost")


class OrionProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    client: OrionClient | None = None

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: N802
        log.info("%s - %s", self.address_string(), fmt % args)

    def _allowed_origin(self) -> str | None:
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return None
        for prefix in _LOCAL_ORIGINS:
            if origin == prefix or origin.startswith(prefix + ":"):
                return origin
        return None

    def _send_cors_headers(self) -> None:
        origin = self._allowed_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")

    def _json(self, status: int, payload: object) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._send_cors_headers()
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _read_body(self) -> dict[str, Any]:
        raw_len = (self.headers.get("Content-Length") or "0").strip()
        try:
            length = int(raw_len)
        except ValueError as exc:
            raise ValueError(f"Invalid Content-Length header: {raw_len}") from exc
        if length < 0:
            raise ValueError("Content-Length must be non-negative")
        if length > MAX_BODY_BYTES:
            raise OverflowError(f"Request body exceeds limit of {MAX_BODY_BYTES} bytes")
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            obj = json.loads(raw.decode("utf-8"))
            return obj if isinstance(obj, dict) else {}
        except ValueError as exc:
            raise ValueError(f"Invalid JSON body: {exc}") from exc

    def _require_client(self) -> OrionClient:
        if self.client is None:
            raise OrionClientError("OrionClient not initialized")
        return self.client

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._send_cors_headers()
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        try:
            cli = self._require_client()
            if path == "/health":
                self._json(200, cli.health())
                return
            if path == "/auth/status":
                self._json(200, cli.auth_status())
                return
            if path == "/v1/models":
                refresh = (qs.get("refresh") or ["0"])[0] in ("1", "true", "yes")
                inc_int = (qs.get("include_internal") or ["0"])[0] in ("1", "true", "yes")
                models = cli.get_available_models(force_refresh=refresh, include_internal=inc_int)
                data = []
                for m in models:
                    d = m.to_dict()
                    d["object"] = "model"
                    d["owned_by"] = f"orion:{m.provider}"
                    data.append(d)
                self._json(200, {"object": "list", "data": data})
                return
            self._json(404, {"error": {"message": "not found", "type": "not_found"}})
        except OrionClientError as exc:
            self._json(401, {"error": {"message": str(exc), "type": "auth_error"}})
        except Exception as exc:  # noqa: BLE001
            log.exception("GET %s failed", path)
            self._json(500, {"error": {"message": str(exc), "type": "server_error"}})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            cli = self._require_client()
            body = self._read_body()
        except OverflowError as exc:
            self._json(413, {"error": {"message": str(exc), "type": "request_too_large"}})
            return
        except ValueError as exc:
            self._json(400, {"error": {"message": str(exc), "type": "invalid_request_error"}})
            return
        except Exception as exc:  # noqa: BLE001
            self._json(500, {"error": {"message": str(exc), "type": "server_error"}})
            return

        try:
            if path == "/auth/login":
                res = cli.sign_in(
                    force=bool(body.get("force", False)),
                    mode=str(body.get("mode") or "auto"),
                    is_gcp_tos=bool(body.get("is_gcp_tos", False)),
                )
                self._json(200, res)
                return
            if path == "/auth/logout":
                self._json(200, cli.sign_out())
                return
            if path == "/v1/chat/completions":
                messages = body.get("messages")
                if not isinstance(messages, list) or not messages:
                    self._json(400, {"error": {"message": "messages array is required", "type": "invalid_request_error"}})
                    return
                stream = bool(body.get("stream", False))
                if not stream:
                    resp = cli.chat_completions(
                        messages=messages,
                        model=body.get("model"),
                        tools=body.get("tools"),
                        max_tokens=body.get("max_tokens"),
                        temperature=body.get("temperature"),
                    )
                    self._json(200, resp)
                    return

                chunk_iter = iter(
                    cli.stream_chat_completions(
                        messages=messages,
                        model=body.get("model"),
                        tools=body.get("tools"),
                        max_tokens=body.get("max_tokens"),
                        temperature=body.get("temperature"),
                    )
                )
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("X-Accel-Buffering", "no")
                self.send_header("Connection", "close")
                self._send_cors_headers()
                self.end_headers()
                self.close_connection = True
                for chunk in chunk_iter:
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode("utf-8"))
                    self.wfile.flush()
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
                return

            self._json(404, {"error": {"message": "not found", "type": "not_found"}})
        except OrionClientError as exc:
            self._json(502, {"error": {"message": str(exc), "type": "upstream_error"}})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as exc:  # noqa: BLE001
            log.exception("POST %s failed", path)
            self._json(500, {"error": {"message": str(exc), "type": "server_error"}})


def make_proxy_server(
    client: OrionClient,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> ThreadingHTTPServer:
    class _BoundHandler(OrionProxyHandler):
        pass

    _BoundHandler.client = client
    srv = ThreadingHTTPServer((host, port), _BoundHandler)
    srv.daemon_threads = True
    return srv


def run_proxy(cfg: dict[str, Any], *, host: str | None = None, port: int | None = None) -> None:
    proxy_cfg = cfg.get("proxy", {})
    bind_host = host or str(proxy_cfg.get("host") or "127.0.0.1")
    bind_port = int(port if port is not None else proxy_cfg.get("port", 8765))
    client = OrionClient(cfg)
    srv = make_proxy_server(client, bind_host, bind_port)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    log.info("orion-mcp HTTP proxy listening on http://%s:%d", bind_host, bind_port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
