"""HTTP/SSE API server (stdlib only). Also serves the two bundled frontends."""
from __future__ import annotations
import io, json, mimetypes, queue, re, time, urllib.parse, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__, config as _config
from .agents import catalog
from .engine import Engine, FINAL
from .policy import PolicyError

MAX_BODY = 1_000_000
RUN_ID = re.compile(r"^r_[0-9a-f]+$")


def make_server(engine: Engine, host: str | None = None, port: int | None = None) -> ThreadingHTTPServer:
    cfg = engine.cfg
    root = _config.PROJECT_ROOT
    mounts = {"/studio": root / "frontend-studio", "/forge": root / "frontend-forge", "/atelier": root / "frontend-atelier"} if cfg["serve_frontends"] else {}

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "OrionCore/" + __version__

        def log_message(self, *a):
            return None

        # ---- helpers ----
        def _cors(self):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

        def _json(self, code, body):
            data = json.dumps(body, default=str).encode()
            self.send_response(code); self._cors()
            self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff"); self.end_headers(); self.wfile.write(data)

        def _authed(self, qs) -> bool:
            tok = cfg["api_token"]
            if not tok:
                return True
            got = self.headers.get("Authorization", "").removeprefix("Bearer ").strip() or (qs.get("token", [""])[0])
            return got == tok

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise ValueError("body too large")
            raw = self.rfile.read(n) if n else b""
            return json.loads(raw or b"{}")

        def do_OPTIONS(self):
            self.send_response(204); self._cors(); self.send_header("Content-Length", "0"); self.end_headers()

        # ---- routing ----
        def do_GET(self):
            u = urllib.parse.urlparse(self.path); qs = urllib.parse.parse_qs(u.query); path = u.path.rstrip("/") or "/"
            try:
                if not path.startswith("/api"):
                    return self._static(path)
                if path == "/api/health":
                    return self._json(200, {"ok": True, "version": __version__, "llm": engine.router.status(), "online": engine.router.available(),
                                            "auth": bool(cfg["api_token"])})
                if not self._authed(qs):
                    return self._json(401, {"error": "unauthorized"})
                if path == "/api/agents":
                    return self._json(200, catalog())
                if path == "/api/skills":
                    engine.skills.discover()
                    return self._json(200, [s.public() for s in engine.skills.skills.values()])
                if path == "/api/usage":
                    return self._json(200, engine.store.usage_summary())
                if path == "/api/metrics":
                    return self._json(200, engine.store.metrics())
                if path == "/api/memory":
                    rows = engine.store.search(qs.get("q", [""])[0], limit=int(qs.get("limit", ["10"])[0]))
                    return self._json(200, [{k: r[k] for k in ("id", "kind", "title", "body", "tags", "hits")} for r in rows])
                if path == "/api/runs":
                    return self._json(200, engine.store.list_runs())
                m = re.fullmatch(r"/api/runs/([^/]+)(?:/(events|files|file|zip))?", path)
                if m and RUN_ID.match(m.group(1)):
                    rid, sub = m.groups()
                    run = engine.store.get_run(rid)
                    if not run:
                        return self._json(404, {"error": "run not found"})
                    if sub is None:
                        run["events"] = engine.store.get_events(rid)
                        return self._json(200, run)
                    if sub == "events":
                        return self._sse(rid, int(qs.get("after", [self.headers.get("Last-Event-ID") or "0"])[0] or 0))
                    ws = engine.run_workspace(rid)
                    if sub == "files":
                        from .tools import ToolRuntime
                        return self._json(200, ToolRuntime(ws, cfg).list_files())
                    if sub == "file":
                        return self._file(ws, qs.get("path", [""])[0])
                    if sub == "zip":
                        return self._zip(ws, rid)
                self._json(404, {"error": "not found"})
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as e:
                self._json(500, {"error": f"{type(e).__name__}: {e}"})

        def do_POST(self):
            u = urllib.parse.urlparse(self.path); qs = urllib.parse.parse_qs(u.query); path = u.path.rstrip("/")
            try:
                if not self._authed(qs):
                    return self._json(401, {"error": "unauthorized"})
                body = self._body()
                if path == "/api/runs":
                    rid = engine.start(str(body.get("goal", "")), str(body.get("agent", "auto")), body.get("options") or {})
                    return self._json(202, {"run_id": rid})
                m = re.fullmatch(r"/api/runs/([^/]+)/(cancel|approve|resume|outcome)", path)
                if m and RUN_ID.match(m.group(1)):
                    rid, action = m.groups()
                    if action == "resume":
                        return self._json(200, {"ok": engine.resume(rid)})
                    if action == "outcome":
                        return self._json(200, engine.record_outcome(rid, float(body.get("score", 0)), body.get("metrics")))
                    if action == "cancel":
                        return self._json(200, {"ok": engine.cancel(rid)})
                    return self._json(200, {"ok": engine.approve(rid, str(body.get("step", "")), bool(body.get("approve", True)))})
                m = re.fullmatch(r"/api/memory/(\d+)/feedback", path)
                if m:
                    engine.store.feedback(int(m.group(1)), float(body.get("delta", 0))); return self._json(200, {"ok": True})
                m = re.fullmatch(r"/api/skills/([\w-]+)/promote", path)
                if m:
                    return self._json(200, {"ok": engine.skills.promote(m.group(1))})
                self._json(404, {"error": "not found"})
            except (ValueError, json.JSONDecodeError) as e:
                self._json(400, {"error": str(e)})
            except Exception as e:
                self._json(500, {"error": f"{type(e).__name__}: {e}"})

        # ---- responses ----
        def _sse(self, rid, after):
            q = engine.subscribe(rid)
            try:
                self.send_response(200); self._cors()
                self.send_header("Content-Type", "text/event-stream"); self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close"); self.end_headers()
                last = after; finished = False
                for ev in engine.store.get_events(rid, after):          # replay (subscribe happened first => no gaps)
                    self._ev(ev); last = ev["seq"]; finished = finished or ev["kind"] == "run_done"
                while not finished:
                    try:
                        ev = q.get(timeout=15)
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n"); self.wfile.flush(); continue
                    if ev["seq"] <= last:
                        continue
                    self._ev(ev); last = ev["seq"]; finished = ev["kind"] == "run_done"
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                engine.unsubscribe(rid, q); self.close_connection = True

        def _ev(self, ev):
            self.wfile.write(f"id: {ev['seq']}\nevent: {ev['kind']}\ndata: {json.dumps(ev['data'], default=str)}\n\n".encode()); self.wfile.flush()

        def _raw(self, code, data: bytes, ctype: str, extra=None):
            self.send_response(code); self._cors()
            self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers(); self.wfile.write(data)

        def _file(self, ws: Path, rel: str):
            from .policy import Policy
            try:
                p = Policy(ws).resolve(rel)
            except PolicyError as e:
                return self._json(400, {"error": str(e)})
            if not p.is_file():
                return self._json(404, {"error": "no such file"})
            ctype = mimetypes.guess_type(p.name)[0] or "text/plain"
            if p.suffix in (".py", ".md", ".json", ".js", ".css", ".txt", ".sh"):
                ctype = "text/plain" if p.suffix != ".json" else "application/json"
            extra = {"Content-Security-Policy": "sandbox allow-scripts"} if p.suffix in (".html", ".svg") else {}
            self._raw(200, p.read_bytes(), ctype + ("; charset=utf-8" if ctype.startswith("text/") else ""), extra)

        def _zip(self, ws: Path, rid: str):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for p in sorted(ws.rglob("*")):
                    if p.is_file() and not p.is_symlink() and "__pycache__" not in p.parts:
                        z.write(p, p.relative_to(ws))
            self._raw(200, buf.getvalue(), "application/zip", {"Content-Disposition": f'attachment; filename="{rid}.zip"'})

        def _static(self, path):
            if path == "/":
                if not cfg["serve_frontends"]:
                    return self._json(200, {"service": "orion-3", "status": "ok", "frontend": "http://127.0.0.1:8084/"})
                html = ('<!doctype html><meta charset=utf-8><title>Orion</title><body style="font-family:system-ui;background:#0b0d14;color:#e6e8f2;'
                        'padding:40px"><h1>Orion</h1><p><a style=color:#ffd166 href=/studio/>Orion Studio</a> (creative) · '
                        '<a style=color:#7aa2ff href=/forge/>Orion Forge</a> (coder) · <a style=color:#c792ea href=/atelier/>Orion Atelier</a> (code + motion + 3D) · <a style=color:#aab href=/api/health>health</a></p>').encode()
                return self._raw(200, html, "text/html; charset=utf-8")
            for prefix, base in mounts.items():
                if path == prefix or path.startswith(prefix + "/"):
                    rel = path[len(prefix):].lstrip("/") or "index.html"
                    p = (base / rel).resolve()
                    if base.resolve() not in p.parents and p != base.resolve():
                        return self._json(403, {"error": "forbidden"})
                    if p.is_dir():
                        p = p / "index.html"
                    if not p.is_file():
                        return self._json(404, {"error": "not found"})
                    ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
                    return self._raw(200, p.read_bytes(), ctype + ("; charset=utf-8" if ctype.startswith("text/") or ctype.endswith("javascript") else ""))
            self._json(404, {"error": "not found"})

    srv = ThreadingHTTPServer((host or cfg["host"], cfg["port"] if port is None else port), H)
    srv.daemon_threads = True
    return srv
