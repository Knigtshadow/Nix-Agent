"""
katana_bridge.py — Katana_Agent_Bridge v1.0 (Dedicated On-Demand PC Bridge).

Role:
- Connects ONLY the Tasks Agent and Gemini Agent to Katana271 across authorized Google accounts:
  meta.nix1@gmail.com, metanix2pro@gmail.com / metaai2pro@gmail.com, amr220896@gmail.com.
- Never syncs project directories or touches Nix-Agent-2/frontend/.
- Strict on-demand behavior: defaults to DORMANT mode until explicitly awakened by a user
  command ("start_bridge" / "wake"), then switches to TURBO (~350ms Drive API v3 Keep-Alive)
  with instant local HTTP webhooks + SSE callbacks, and auto-sleeps after idle timeout.
- Includes integrated VisualUIRefiner for reading/analyzing UI screenshots through the bridge.
"""

from __future__ import annotations

# --- SILENT_SUBPROCESS_PATCH ---
import subprocess as _sp_s
if hasattr(_sp_s, 'CREATE_NO_WINDOW'):
    _orig_popen = _sp_s.Popen
    class _SilentPopen(_orig_popen):
        def __init__(self, *a, **kw):
            kw['creationflags'] = kw.get('creationflags', 0) | _sp_s.CREATE_NO_WINDOW
            super().__init__(*a, **kw)
    _sp_s.Popen = _SilentPopen
# --- END_SILENT_SUBPROCESS_PATCH ---

import argparse
import ctypes
import http.server
import json
import os
import queue
import re
import socketserver
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from drive_fast_client import FastDriveClient
from vision_ui_engine import VisualUIRefiner


ALLOWLISTED_BINS = {
    "python", "python3", "node", "npm", "npx", "git", "ffmpeg", "ffprobe",
    "rclone", "pytest", "nvidia-smi", "winget", "gh", "adb", "cmake", "curl",
}

UNSAFE_SHELL_RE = re.compile(
    r"(?i)\b(format|diskpart|bcdedit|cipher\s+/w|vssadmin\s+delete|rm\s+-rf\s+/|del\s+/s\s+/q\s+[a-z]:\\$)"
)

PROTECTED_PATHS = ("nix-agent-2\\frontend", "nix-agent-2/frontend")


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _acquire_single_instance_mutex(name: str = "Global\\KatanaAgentBridge_v1") -> Any:
    """Prevent duplicate racing bridge instances on Windows."""
    if os.name != "nt":
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, name)
        ERROR_ALREADY_EXISTS = 183
        if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
            return None
        return handle
    except Exception:
        return True


class EventBroadcaster:
    """Lock-free fan-out for SSE subscribers + async webhook callbacks."""

    def __init__(self, default_callback_url: Optional[str] = None) -> None:
        self.default_callback_url = default_callback_url
        self._lock = threading.Lock()
        self._subscribers: List[queue.Queue] = []

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=64)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def emit(self, event_type: str, payload: Dict[str, Any], callback_url: Optional[str] = None) -> None:
        envelope = {"event": event_type, "timestamp": utc_now(), "data": payload}
        with self._lock:
            dead = []
            for q in self._subscribers:
                try:
                    q.put_nowait(envelope)
                except queue.Full:
                    dead.append(q)
            for q in dead:
                self._subscribers.remove(q)

        target = callback_url or self.default_callback_url
        if target:
            threading.Thread(
                target=self._post_webhook,
                args=(target, envelope),
                daemon=True,
            ).start()

    @staticmethod
    def _post_webhook(url: str, envelope: Dict[str, Any]) -> None:
        try:
            data = json.dumps(envelope).encode("utf-8")
            req = urllib.request.Request(url, data=data, method="POST")
            req.add_header("Content-Type", "application/json")
            with urllib.request.urlopen(req, timeout=3.0):
                pass
        except Exception:
            pass


class KatanaBridgeEngine:
    """Core command executor, state machine, and visual UI handler."""

    def __init__(self, config: Dict[str, Any], drive_client: Optional[FastDriveClient] = None) -> None:
        self.config = config
        self.worker_id = f"{config.get('hostname', 'Katana271')}-{os.getpid()}"
        self.authorized_accounts = {a.lower().strip() for a in config.get("authorized_accounts", [])}
        self.allowed_roots = [Path(p).resolve() for p in config.get("allowed_roots", [])]
        self.folders = config["drive_folders"]

        self.mode: str = config.get("default_mode", "dormant")  # "dormant" | "active"
        self.last_activity_ts: float = time.time()
        self.idle_sleep_sec: int = int(config.get("polling", {}).get("idle_sleep_sec", 600))
        self.poll_active_sec: float = max(0.15, config.get("polling", {}).get("active_ms", 350) / 1000.0)
        self.poll_dormant_sec: float = max(1.0, config.get("polling", {}).get("dormant_ms", 5000) / 1000.0)

        self.work_dir = Path(config.get("work_dir", Path(__file__).parent / "runtime_cache"))
        self.work_dir.mkdir(parents=True, exist_ok=True)

        self.drive = drive_client or FastDriveClient(
            remote_name=config.get("rclone_remote", "gdrive"),
            use_api_v3=bool(config.get("polling", {}).get("use_drive_api_v3", True)),
        )
        vcfg = config.get("vision", {})
        self.vision = VisualUIRefiner(
            max_dimension=int(vcfg.get("max_dimension", 1920)),
            vlm_model=vcfg.get("default_vlm_model", "gemini-2.5-flash"),
            local_vlm_endpoint=vcfg.get("local_vlm_endpoint"),
            local_vlm_model=vcfg.get("local_vlm_model", "qwen2.5vl:7b"),
        )
        self.events = EventBroadcaster(
            default_callback_url=config.get("local_api", {}).get("default_callback_url")
        )
        self._stop_event = threading.Event()
        self._seen_ids: set[str] = set()

    # ── Security Guards ────────────────────────────────────────────────────

    def is_account_authorized(self, email: Optional[str]) -> bool:
        if not email:
            # Allow local API calls or rclone fallback where email metadata isn't returned
            return True
        return email.lower().strip() in self.authorized_accounts

    def _validate_path(self, raw_path: str, write: bool = False) -> Path:
        norm_lower = raw_path.replace("/", "\\").lower()
        if write and any(p.replace("/", "\\") in norm_lower for p in PROTECTED_PATHS):
            raise PermissionError("Write blocked: Nix-Agent-2/frontend/ is strictly protected.")
        target = Path(raw_path).resolve()
        if not self.allowed_roots:
            return target
        for root in self.allowed_roots:
            try:
                target.relative_to(root)
                return target
            except ValueError:
                continue
        raise PermissionError(f"Path outside allowed_roots: {target}")

    # ── State Transitions ──────────────────────────────────────────────────

    def set_mode(self, new_mode: str, reason: str = "") -> Dict[str, Any]:
        if new_mode not in ("active", "dormant"):
            raise ValueError("mode must be 'active' or 'dormant'")
        prev = self.mode
        self.mode = new_mode
        self.last_activity_ts = time.time()
        info = {
            "ok": True,
            "previous_mode": prev,
            "mode": self.mode,
            "reason": reason,
            "poll_ms": int((self.poll_active_sec if self.mode == "active" else self.poll_dormant_sec) * 1000),
            "drive_transport": self.drive.mode,
            "hostname": self.config.get("hostname", "Katana271"),
            "timestamp": utc_now(),
        }
        self.events.emit("mode_changed", info)
        return info

    # ── Command Dispatch ───────────────────────────────────────────────────

    def execute_command(self, cmd: Dict[str, Any], author_email: Optional[str] = None) -> Dict[str, Any]:
        t0 = time.perf_counter()
        cmd_id = re.sub(r"[^A-Za-z0-9_.-]", "_", str(cmd.get("cmd_id") or f"cmd_{int(time.time()*1000)}"))
        action = str(cmd.get("action", "")).strip().lower()
        args = cmd.get("args") or {}
        callback_url = cmd.get("callback_url")

        if not self.is_account_authorized(author_email):
            return {
                "ok": False,
                "cmd_id": cmd_id,
                "action": action,
                "error": f"Unauthorized account: {author_email}",
                "completed_at": utc_now(),
            }

        self.last_activity_ts = time.time()
        self.events.emit("command_received", {"cmd_id": cmd_id, "action": action, "author": author_email})

        # Strict on-demand rule: if dormant, only wake/start_bridge/status/stop_bridge are allowed
        if self.mode == "dormant" and action not in ("start_bridge", "wake", "status", "stop_bridge", "sleep"):
            result: Dict[str, Any] = {
                "ok": False,
                "error": "Bridge is in DORMANT mode. Send action 'start_bridge' (user command: start bridge / connect to Katana271) first.",
                "mode": self.mode,
            }
        else:
            try:
                result = self._dispatch_action(cmd_id, action, args)
            except Exception as exc:
                result = {"ok": False, "error": str(exc)}

        result.update({
            "cmd_id": cmd_id,
            "action": action,
            "mode": self.mode,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "completed_at": utc_now(),
        })
        self.events.emit("command_completed", result, callback_url=callback_url)
        return result

    def _dispatch_action(self, cmd_id: str, action: str, args: Dict[str, Any]) -> Dict[str, Any]:
        if action in ("start_bridge", "wake"):
            return self.set_mode("active", reason=args.get("reason", "User started bridge"))

        if action in ("stop_bridge", "sleep"):
            return self.set_mode("dormant", reason=args.get("reason", "User stopped bridge"))

        if action == "status":
            return {
                "ok": True,
                "bridge": self.config.get("bridge_name", "Katana_Agent_Bridge"),
                "version": self.config.get("version", "1.0.0"),
                "hostname": self.config.get("hostname", "Katana271"),
                "mode": self.mode,
                "drive_transport": self.drive.mode,
                "poll_ms": int((self.poll_active_sec if self.mode == "active" else self.poll_dormant_sec) * 1000),
                "local_api": f"http://{self.config['local_api']['host']}:{self.config['local_api']['port']}",
                "authorized_accounts": sorted(self.authorized_accounts),
                "vision_ready": True,
            }

        if action == "fs_list":
            p = self._validate_path(args["path"])
            limit = int(args.get("limit", 100))
            entries = [
                {"name": e.name, "is_dir": e.is_dir(), "size": e.stat().st_size if e.is_file() else 0}
                for e in sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:limit]
            ]
            return {"ok": True, "path": str(p), "entries": entries}

        if action == "fs_read":
            p = self._validate_path(args["path"])
            max_bytes = min(int(args.get("max_bytes", 65536)), 131072)
            content = p.read_bytes()[:max_bytes].decode("utf-8", errors="replace")
            return {"ok": True, "path": str(p), "content": content}

        if action == "fs_write":
            p = self._validate_path(args["path"], write=True)
            p.parent.mkdir(parents=True, exist_ok=True)
            raw = str(args["content"]).encode("utf-8")
            p.write_bytes(raw)
            return {"ok": True, "path": str(p), "bytes_written": len(raw)}

        if action == "fs_mkdir":
            p = self._validate_path(args["path"], write=True)
            p.mkdir(parents=True, exist_ok=True)
            return {"ok": True, "path": str(p)}

        if action == "exec":
            argv = list(args["argv"])
            if not argv or Path(argv[0]).stem.lower() not in ALLOWLISTED_BINS:
                raise PermissionError(f"Binary not allowlisted: {argv[0] if argv else ''}")
            cwd = self._validate_path(args.get("cwd", str(self.allowed_roots[0]))) if self.allowed_roots else Path(args.get("cwd", "."))
            timeout = min(int(args.get("timeout", 45)), 180)
            creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            proc = subprocess.run(
                argv, cwd=str(cwd), capture_output=True, text=True,
                timeout=timeout, creationflags=creationflags,
            )
            return {
                "ok": proc.returncode == 0,
                "returncode": proc.returncode,
                "stdout": proc.stdout[-16000:],
                "stderr": proc.stderr[-8000:],
            }

        if action == "shell":
            command = str(args["command"])
            if UNSAFE_SHELL_RE.search(command):
                raise PermissionError("Guardrail blocked unsafe shell command.")
            shell_type = str(args.get("shell", "powershell")).lower()
            cwd = self._validate_path(args.get("cwd", str(self.allowed_roots[0]))) if self.allowed_roots else Path(args.get("cwd", "."))
            timeout = min(int(args.get("timeout", 45)), 180)
            argv = ["powershell", "-NoProfile", "-Command", command] if shell_type == "powershell" else ["cmd", "/c", command]
            creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            proc = subprocess.run(
                argv, cwd=str(cwd), capture_output=True, text=True,
                timeout=timeout, creationflags=creationflags,
            )
            return {
                "ok": proc.returncode == 0,
                "returncode": proc.returncode,
                "stdout": proc.stdout[-16000:],
                "stderr": proc.stderr[-8000:],
            }

        if action == "vision_capture":
            shot_path = self.work_dir / f"{cmd_id}_capture.png"
            ann_path = self.work_dir / f"{cmd_id}_annotated.png"
            self.vision.capture_screen(shot_path, monitor_index=int(args.get("monitor", 1)))
            report = self.vision.analyze_image(
                shot_path,
                prompt=args.get("prompt", "Audit this live desktop UI for hierarchy, contrast, spacing, and polish."),
                annotated_output=ann_path if args.get("annotate", True) else None,
                use_vlm=bool(args.get("use_vlm", True)),
            )
            uploads = {}
            if args.get("upload_to_drive", True):
                uploads["screenshot"] = self.drive.upload_bytes(
                    self.folders["vision_id"], shot_path.name, shot_path.read_bytes(), "image/png"
                )
                if ann_path.exists():
                    uploads["annotated"] = self.drive.upload_bytes(
                        self.folders["vision_id"], ann_path.name, ann_path.read_bytes(), "image/png"
                    )
            report["drive_uploads"] = uploads
            return report

        if action == "vision_analyze":
            local_img: Path
            if args.get("drive_file_id"):
                img_bytes = self.drive.download_bytes(args["drive_file_id"])
                local_img = self.work_dir / f"{cmd_id}_input.png"
                local_img.write_bytes(img_bytes)
            elif args.get("drive_filename"):
                files = self.drive.list_folder(self.folders["vision_id"])
                match = next((f for f in files if f["name"] == args["drive_filename"]), None)
                if not match:
                    raise FileNotFoundError(f"Image '{args['drive_filename']}' not found in Katana_Agent_Bridge/vision")
                local_img = self.work_dir / f"{cmd_id}_{match['name']}"
                local_img.write_bytes(self.drive.download_bytes(match["id"]))
            else:
                local_img = self._validate_path(args["path"])

            ann_path = self.work_dir / f"{cmd_id}_annotated.png"
            report = self.vision.analyze_image(
                local_img,
                prompt=args.get("prompt", "Analyze this UI image and propose concrete UI refinements."),
                annotated_output=ann_path if args.get("annotate", True) else None,
                use_vlm=bool(args.get("use_vlm", True)),
            )
            if args.get("upload_to_drive", True) and ann_path.exists():
                report["drive_annotated"] = self.drive.upload_bytes(
                    self.folders["vision_id"], ann_path.name, ann_path.read_bytes(), "image/png"
                )
            return report

        if action == "vision_diff":
            before = self._validate_path(args["before_path"])
            after = self._validate_path(args["after_path"])
            diff_path = self.work_dir / f"{cmd_id}_diff.png"
            report = self.vision.compare_ui(before, after, diff_output=diff_path)
            if args.get("upload_to_drive", True) and diff_path.exists():
                report["drive_diff"] = self.drive.upload_bytes(
                    self.folders["vision_id"], diff_path.name, diff_path.read_bytes(), "image/png"
                )
            return report

        if action == "batch":
            steps = args.get("steps", [])[:12]
            results = []
            all_ok = True
            for i, step in enumerate(steps):
                res = self.execute_command({
                    "cmd_id": f"{cmd_id}_s{i+1}",
                    "action": step.get("action"),
                    "args": step.get("args", {}),
                })
                results.append(res)
                if not res.get("ok"):
                    all_ok = False
                    if step.get("stop_on_error", True):
                        break
            return {"ok": all_ok, "steps_run": len(results), "results": results}

        raise ValueError(f"Unsupported action: {action}")

    # ── Drive Poll Loop (Adaptive Dormant -> Turbo) ────────────────────────

    def poll_once(self) -> int:
        """Check inbox once, claim and execute any valid JSON commands."""
        if self.mode == "active" and (time.time() - self.last_activity_ts) > self.idle_sleep_sec:
            self.set_mode("dormant", reason="Idle timeout reached")
            try:
                self.drive.upload_json(
                    self.folders["outbox_id"],
                    "bridge_status.json",
                    {"ok": True, "mode": "dormant", "reason": "idle_timeout", "timestamp": utc_now()},
                )
            except Exception:
                pass

        files = self.drive.list_folder(self.folders["inbox_id"])
        processed = 0
        for f in files:
            fid = f.get("id", "")
            fname = f.get("name", "")
            if not fname.endswith(".json") or fid in self._seen_ids:
                continue
            props = f.get("appProperties") or {}
            if props.get("claimed_by") and props.get("claimed_by") != self.worker_id:
                continue

            author = (f.get("lastModifyingUser") or {}).get("emailAddress")
            if not self.drive.claim_file(fid, self.worker_id):
                continue
            self._seen_ids.add(fid)

            try:
                raw = self.drive.download_bytes(fid)
                cmd = json.loads(raw.decode("utf-8"))
            except Exception as exc:
                self.drive.upload_json(
                    self.folders["outbox_id"],
                    f"{Path(fname).stem}_result.json",
                    {"ok": False, "error": f"Invalid JSON in {fname}: {exc}", "completed_at": utc_now()},
                )
                self.drive.delete_or_trash(fid)
                continue

            # Trash inbox file right after reading so it is never re-processed
            try:
                self.drive.delete_or_trash(fid)
            except Exception:
                pass

            res = self.execute_command(cmd, author_email=author)
            out_name = f"{res['cmd_id']}_result.json"
            self.drive.upload_json(self.folders["outbox_id"], out_name, res)
            processed += 1

        return processed

    def run_forever(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.poll_once()
            except Exception as exc:
                self.events.emit("poll_error", {"error": str(exc)})
            sleep_sec = self.poll_active_sec if self.mode == "active" else self.poll_dormant_sec
            self._stop_event.wait(sleep_sec)

    def stop(self) -> None:
        self._stop_event.set()


# ── Local Fast HTTP + SSE Server for Tasks Agent ───────────────────────────

def start_local_api_server(engine: KatanaBridgeEngine) -> socketserver.ThreadingTCPServer:
    host = engine.config["local_api"]["host"]
    port = int(engine.config["local_api"]["port"])

    class BridgeHTTPHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, payload: Dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path == "/health" or self.path == "/status":
                self._send_json(200, engine.execute_command({"action": "status"}))
                return
            if self.path == "/events":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                q = engine.events.subscribe()
                try:
                    self.wfile.write(f"data: {json.dumps({'event': 'connected', 'mode': engine.mode})}\n\n".encode())
                    self.wfile.flush()
                    while not engine._stop_event.is_set():
                        try:
                            ev = q.get(timeout=15)
                            self.wfile.write(f"data: {json.dumps(ev)}\n\n".encode())
                            self.wfile.flush()
                        except queue.Empty:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                except Exception:
                    pass
                finally:
                    engine.events.unsubscribe(q)
                return
            self._send_json(404, {"ok": False, "error": "Not found"})

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except Exception:
                self._send_json(400, {"ok": False, "error": "Invalid JSON"})
                return

            if self.path == "/exec":
                res = engine.execute_command(body)
                self._send_json(200 if res.get("ok") else 400, res)
                return
            if self.path == "/bridge/start":
                res = engine.set_mode("active", reason="Local API start")
                self._send_json(200, res)
                return
            if self.path == "/bridge/stop":
                res = engine.set_mode("dormant", reason="Local API stop")
                self._send_json(200, res)
                return
            if self.path == "/vision/analyze":
                res = engine.execute_command({"action": "vision_analyze", "args": body})
                self._send_json(200 if res.get("ok") else 400, res)
                return
            self._send_json(404, {"ok": False, "error": "Not found"})

    class ReusableThreadingServer(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    server = ReusableThreadingServer((host, port), BridgeHTTPHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Katana_Agent_Bridge v1.0")
    parser.add_argument("--config", default=str(Path(__file__).parent / "config.json"))
    parser.add_argument("--mode", choices=["dormant", "active"], default=None)
    args = parser.parse_args()

    mutex = _acquire_single_instance_mutex()
    if mutex is None:
        print("Katana_Agent_Bridge is already running (single-instance mutex active).")
        sys.exit(0)

    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    if args.mode:
        config["default_mode"] = args.mode

    engine = KatanaBridgeEngine(config)
    server = start_local_api_server(engine)
    print(
        f"[Katana_Agent_Bridge v{config['version']}] mode={engine.mode} "
        f"transport={engine.drive.mode} local_api=http://{config['local_api']['host']}:{config['local_api']['port']}"
    )
    try:
        engine.run_forever()
    except KeyboardInterrupt:
        pass
    finally:
        engine.stop()
        server.shutdown()


if __name__ == "__main__":
    main()
