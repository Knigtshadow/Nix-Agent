"""Comprehensive verification suite for Katana_Agent_Bridge v1.0 + VisualUIRefiner."""

from __future__ import annotations

import http.server
import json
import socketserver
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from PIL import Image, ImageDraw

from katana_bridge import KatanaBridgeEngine, start_local_api_server
from vision_ui_engine import VisualUIRefiner


class _FakeDrive:
    """In-memory Drive transport for deterministic unit/integration testing."""

    mode = "drive_api_v3_test"

    def __init__(self) -> None:
        self.inbox: list[dict] = []
        self.outbox: dict[str, bytes] = {}
        self.vision: dict[str, bytes] = {}
        self.blobs: dict[str, bytes] = {}

    def list_folder(self, folder_id: str, page_size: int = 50):
        if folder_id == "INBOX":
            return list(self.inbox)
        return [{"id": k, "name": k} for k in self.vision]

    def claim_file(self, file_id: str, worker_id: str) -> bool:
        return True

    def download_bytes(self, file_id: str) -> bytes:
        return self.blobs[file_id]

    def delete_or_trash(self, file_id: str, permanent: bool = False) -> None:
        self.inbox = [f for f in self.inbox if f["id"] != file_id]

    def upload_bytes(self, folder_id: str, filename: str, data: bytes, mime_type="application/json", overwrite_existing=True):
        if folder_id == "OUTBOX":
            self.outbox[filename] = data
        else:
            self.vision[filename] = data
            self.blobs[filename] = data
        return {"id": filename, "name": filename}

    def upload_json(self, folder_id: str, filename: str, obj: dict, overwrite=True):
        return self.upload_bytes(folder_id, filename, json.dumps(obj).encode("utf-8"))


def _make_sample_ui(path: Path, accent_shift: bool = False) -> None:
    img = Image.new("RGB", (960, 540), (15, 23, 42))
    draw = ImageDraw.Draw(img)
    # Header
    draw.rectangle([0, 0, 960, 64], fill=(30, 41, 59))
    draw.text((24, 24), "Nix Workspace Header", fill=(248, 250, 252))
    # Sidebar
    draw.rectangle([0, 64, 210, 540], fill=(22, 33, 54))
    draw.text((20, 96), "Navigation", fill=(148, 163, 184))
    # Card 1 (high contrast)
    draw.rectangle([240, 92, 620, 290], fill=(30, 41, 59), outline=(56, 189, 248), width=2)
    draw.text((264, 120), "Primary Task Card", fill=(255, 255, 255))
    # Card 2 (deliberately low contrast to test WCAG detection)
    card2_fill = (55, 65, 81) if not accent_shift else (99, 102, 241)
    draw.rectangle([648, 92, 928, 290], fill=card2_fill)
    draw.text((668, 120), "Low Contrast Subtext", fill=(75, 85, 99))
    img.save(path, format="PNG")


def run_tests() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        drive = _FakeDrive()

        # Spin up a tiny webhook receiver to test real HTTP callbacks
        received_callbacks: list[dict] = []

        class HookHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def do_POST(self):
                n = int(self.headers.get("Content-Length", "0"))
                received_callbacks.append(json.loads(self.rfile.read(n).decode("utf-8")))
                self.send_response(200)
                self.end_headers()

        hook_srv = socketserver.TCPServer(("127.0.0.1", 0), HookHandler)
        hook_port = hook_srv.server_address[1]
        threading.Thread(target=hook_srv.serve_forever, daemon=True).start()

        cfg = {
            "bridge_name": "Katana_Agent_Bridge",
            "version": "1.0.0",
            "hostname": "Katana271",
            "authorized_accounts": ["meta.nix1@gmail.com", "metanix2pro@gmail.com", "amr220896@gmail.com"],
            "drive_folders": {"root_id": "ROOT", "inbox_id": "INBOX", "outbox_id": "OUTBOX", "vision_id": "VISION"},
            "default_mode": "dormant",
            "polling": {"active_ms": 200, "dormant_ms": 2000, "idle_sleep_sec": 300},
            "local_api": {"host": "127.0.0.1", "port": 0, "default_callback_url": f"http://127.0.0.1:{hook_port}/cb"},
            "allowed_roots": [str(tmp_path)],
            "work_dir": str(tmp_path / "cache"),
        }
        engine = KatanaBridgeEngine(cfg, drive_client=drive)

        # 1. Dormant blocks normal actions until user sends start_bridge
        r1 = engine.execute_command({"cmd_id": "t1", "action": "fs_list", "args": {"path": str(tmp_path)}}, "meta.nix1@gmail.com")
        assert not r1["ok"] and "DORMANT" in r1["error"], f"Expected dormant block, got {r1}"

        # 2. Unauthorized account is rejected
        r2 = engine.execute_command({"cmd_id": "t2", "action": "start_bridge"}, "stranger@example.com")
        assert not r2["ok"] and "Unauthorized" in r2["error"], f"Expected unauthorized block, got {r2}"

        # 3. Authorized account wakes bridge -> active turbo mode
        r3 = engine.execute_command({"cmd_id": "t3", "action": "start_bridge"}, "amr220896@gmail.com")
        assert r3["ok"] and engine.mode == "active", f"Wake failed: {r3}"

        # 4. File write + protected frontend guard
        r4 = engine.execute_command({"cmd_id": "t4", "action": "fs_write", "args": {"path": str(tmp_path / "hello.txt"), "content": "fast"}}, "meta.nix1@gmail.com")
        assert r4["ok"] and (tmp_path / "hello.txt").read_text() == "fast"
        r4_guard = engine.execute_command({"cmd_id": "t4g", "action": "fs_write", "args": {"path": str(tmp_path / "Nix-Agent-2/frontend/app.js"), "content": "nope"}})
        assert not r4_guard["ok"] and "protected" in r4_guard["error"].lower()

        # 5. Visual UI Engine: analyze + annotate + before/after diff
        ui_before = tmp_path / "ui_before.png"
        ui_after = tmp_path / "ui_after.png"
        _make_sample_ui(ui_before, accent_shift=False)
        _make_sample_ui(ui_after, accent_shift=True)

        r5 = engine.execute_command({
            "cmd_id": "vis1",
            "action": "vision_analyze",
            "args": {"path": str(ui_before), "use_vlm": False, "upload_to_drive": True},
        }, "metanix2pro@gmail.com")
        assert r5["ok"], f"vision_analyze failed: {r5}"
        assert r5["metrics"]["theme"] == "dark"
        assert len(r5["regions"]) >= 1
        assert "vis1_annotated.png" in drive.vision

        r6 = engine.execute_command({
            "cmd_id": "vis_diff1",
            "action": "vision_diff",
            "args": {"before_path": str(ui_before), "after_path": str(ui_after), "upload_to_drive": True},
        }, "meta.nix1@gmail.com")
        assert r6["ok"] and r6["changed_pixels_pct"] > 5.0 and "vis_diff1_diff.png" in drive.vision

        # 6. Drive inbox poll end-to-end
        cmd_bytes = json.dumps({"cmd_id": "poll1", "action": "status"}).encode("utf-8")
        drive.blobs["f1"] = cmd_bytes
        drive.inbox.append({"id": "f1", "name": "poll1.json", "lastModifyingUser": {"emailAddress": "meta.nix1@gmail.com"}})
        assert engine.poll_once() == 1
        assert "poll1_result.json" in drive.outbox
        assert len(drive.inbox) == 0

        # 7. Sleep returns to dormant
        r7 = engine.execute_command({"cmd_id": "t7", "action": "stop_bridge"}, "meta.nix1@gmail.com")
        assert r7["ok"] and engine.mode == "dormant"

        # 8. Webhook callbacks delivered
        time.sleep(0.25)
        assert len(received_callbacks) >= 3, f"Expected callbacks, got {len(received_callbacks)}"

        # 9. Local HTTP API server check
        api_srv = start_local_api_server(engine)
        api_port = api_srv.server_address[1]
        with urllib.request.urlopen(f"http://127.0.0.1:{api_port}/status", timeout=3) as resp:
            st = json.loads(resp.read().decode("utf-8"))
            assert st["ok"] and st["vision_ready"] is True
        api_srv.shutdown()
        hook_srv.shutdown()

    print("ALL_9_BRIDGE_AND_VISION_TESTS_PASSED")


if __name__ == "__main__":
    run_tests()
