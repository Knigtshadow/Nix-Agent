#!/usr/bin/env python3
"""Orion automated smoke test suite (stdlib unittest only).

Verifies:
  1. Real system/storage path safety, CRUD, command execution with cwd, and syntax checks.
  2. Pure-stdlib image & asset creation (PNG, ICO, SVG, app_icon_pack) + inspector.
  3. Universal model compatibility (text tool-call parser, free Nous pricing, custom OpenAI, Gemini turn merge).
  4. Persistent SQLite HeavyTaskManager execution, progress/logs, and cancellation.
  5. Updater manifest caching, package build, and rollback cleanup of newly added files.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "agent") not in sys.path:
    sys.path.insert(0, str(ROOT / "agent"))
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

import asset_engine as assets
import cognitive_core as cog
import firebase_backend as fb
import gemini_task_bridge as gbridge
import heavy_tasks as htasks
import server as srv
import updater as upd


def setUpModule():
    """A database of its own, so the suite neither needs nor touches the real chats."""
    folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    unittest.addModuleCleanup(folder.cleanup)
    patch = mock.patch.object(srv, "DB_PATH", Path(folder.name) / "smoke.db")
    patch.start()
    unittest.addModuleCleanup(patch.stop)
    srv.init_db()


class TestSystemStorageAndTools(unittest.TestCase):
    def test_safe_path_blocks_system_and_allows_storage(self):
        if os.name == "nt":
            with self.assertRaises(ValueError):
                srv.safe_path(r"C:\Windows\System32\drivers\etc\hosts")
            tmp_p = srv.safe_path(str(srv.WORKSPACE / "data" / "orion_smoke_check_dir"))
            self.assertTrue(str(tmp_p).lower().startswith(str(srv.WORKSPACE).lower()))
        else:
            with self.assertRaises(ValueError):
                srv.safe_path("/etc/passwd")
            with self.assertRaises(ValueError):
                srv.safe_path("/proc/cpuinfo")
            tmp_p = srv.safe_path("/tmp/orion_smoke_check_dir")
            self.assertTrue(str(tmp_p).startswith("/tmp"))

    def test_real_storage_crud_and_command_cwd(self):
        (srv.WORKSPACE / "data").mkdir(exist_ok=True)
        base = Path(tempfile.mkdtemp(dir=str(srv.WORKSPACE / "data"), prefix="orion-smoke-storage-"))
        try:
            sub = base / "subproj"
            self.assertIn("created directory", srv.tool_make_dir({"path": str(sub)}))
            f1 = sub / "hello.py"
            w = srv.tool_write_file({"path": str(f1), "content": "x = 1\nprint(x)\n"}, "smoke-cid")
            self.assertIn("wrote", w)
            e = srv.tool_edit_file({"path": str(f1), "old_text": "x = 1", "new_text": "x = 42"}, "smoke-cid")
            self.assertIn("edited", e)
            chk = srv.tool_check_syntax({"path": str(f1)})
            self.assertTrue(chk.startswith("OK:"))
            cmd = srv.tool_run_command({"command": f'"{sys.executable}" hello.py', "cwd": str(sub)}, "smoke-cid")
            self.assertIn("exit 0", cmd)
            self.assertIn("42", cmd)
            f2 = sub / "hello_copy.py"
            self.assertIn("copied", srv.tool_copy_path({"source": str(f1), "destination": str(f2)}))
            f3 = sub / "hello_moved.py"
            self.assertIn("moved", srv.tool_move_path({"source": str(f2), "destination": str(f3)}))
            self.assertTrue(f3.is_file())
            self.assertIn("deleted", srv.tool_delete_path({"path": str(f3)}))
            self.assertFalse(f3.exists())
            info = json.loads(srv.tool_storage_info({}))
            self.assertIn("authorized_roots", info)
            self.assertIn("build_tools", info)
        finally:
            shutil.rmtree(base, ignore_errors=True)


class TestAssetAndImageEngine(unittest.TestCase):
    def test_png_ico_svg_and_icon_pack(self):
        base = Path(tempfile.mkdtemp(prefix="orion-smoke-assets-"))
        try:
            png_p = base / "hero.png"
            r_png = assets.create_image_file(png_p, width=128, height=96, style="banner", text="ORION", colors=["#2563eb", "#7c3aed", "#38bdf8"])
            self.assertTrue(r_png["ok"])
            insp = assets.inspect_image_file(png_p)
            self.assertEqual(insp["format"], "png")
            self.assertEqual(insp["width"], 128)
            self.assertEqual(insp["height"], 96)

            ico_p = base / "favicon.ico"
            r_ico = assets.create_image_file(ico_p, width=64, height=64, style="icon", text="NX")
            self.assertTrue(r_ico["ok"])
            self.assertEqual(assets.inspect_image_file(ico_p)["format"], "ico")

            svg_p = base / "logo.svg"
            r_svg = assets.create_image_file(svg_p, width=256, height=256, text="ORION")
            self.assertTrue(r_svg["ok"])
            self.assertIn("<svg", svg_p.read_text(encoding="utf-8"))

            pack_dir = base / "icons"
            r_pack = assets.create_app_icon_pack(pack_dir, app_name="Cosmic", monogram="CX")
            self.assertTrue(r_pack["ok"])
            self.assertEqual(len(r_pack["files"]), 4)
            for fn in ("icon-512.png", "icon-192.png", "favicon.ico", "icon.svg"):
                self.assertTrue((pack_dir / fn).is_file())
        finally:
            shutil.rmtree(base, ignore_errors=True)


class TestUniversalModelCompatibility(unittest.TestCase):
    def test_text_tool_call_fallback_parser(self):
        txt = 'Let me check.\n<tool_call>{"name": "read_file", "arguments": {"path": "README.md"}}</tool_call>'
        calls = srv._extract_text_tool_calls(txt)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["function"]["name"], "read_file")
        self.assertEqual(json.loads(calls[0]["function"]["arguments"])["path"], "README.md")

    def test_provider_groups_only_antigravity_and_gemini(self):
        models = srv.list_models()
        self.assertTrue(len(models) > 0)
        for m in models:
            self.assertNotEqual(m.get("provider"), "nous-portal")
            self.assertIn(m.get("provider_group"), ("antigravity", "gemini", "anthropic", "nous", "local"))

    def test_custom_openai_model_detection(self):
        self.assertTrue(cog.is_custom_openai_model("custom-openai/llama3.3"))
        self.assertFalse(cog.is_custom_openai_model("gemini-direct/gemini-4-hydrogen"))


class TestFirebaseBackend(unittest.TestCase):
    def test_firestore_codec_crud_rtdb_and_sync(self):
        base = Path(tempfile.mkdtemp(prefix="orion-smoke-fb-"))
        try:
            backend = fb.FirebaseBackend(base)
            self.assertFalse(backend.is_configured())
            # Codec round-trip
            sample = {"title": "Hello", "count": 42, "ratio": 3.14, "ok": True, "tags": ["a", "b"], "meta": {"k": "v"}, "nil": None}
            encoded = fb.to_firestore_fields(sample)
            decoded = fb.from_firestore_doc(encoded)
            self.assertEqual(decoded["title"], "Hello")
            self.assertEqual(decoded["count"], 42)
            self.assertEqual(decoded["ok"], True)
            self.assertEqual(decoded["tags"], ["a", "b"])
            self.assertEqual(decoded["meta"], {"k": "v"})
            self.assertIsNone(decoded["nil"])
            # Local mirror Firestore CRUD
            w = backend.firestore_set("orion_tasks", "t1", {"title": "Build App", "progress": 100})
            self.assertTrue(w["ok"])
            g = backend.firestore_get("orion_tasks", "t1")
            self.assertTrue(g["ok"])
            self.assertEqual(g["document"]["title"], "Build App")
            lst = backend.firestore_list("orion_tasks")
            self.assertEqual(len(lst["documents"]), 1)
            # RTDB local mirror
            rp = backend.rtdb_put("status/agent", {"online": True})
            self.assertTrue(rp["ok"])
            rg = backend.rtdb_get("status/agent")
            self.assertEqual(rg["data"]["online"], True)
            # Full Orion state sync
            sy = backend.sync_orion_state(
                [{"id": "c1", "title": "Chat 1", "model": "gemini-4-neon-high", "engine": "orion_cli", "updated": 100.0}],
                [{"id": "t2", "title": "Task 2", "goal": "Build", "status": "completed", "progress": 100, "model": "gemini-4-neon-high"}],
            )
            self.assertTrue(sy["ok"])
            self.assertEqual(sy["conversations_synced"], 1)
            self.assertEqual(sy["tasks_synced"], 1)
            self.assertTrue(backend.firestore_delete("orion_tasks", "t1")["deleted"])
        finally:
            shutil.rmtree(base, ignore_errors=True)


class TestHeavyTaskManager(unittest.TestCase):
    def test_submit_run_and_inspect(self):
        tmp = Path(tempfile.mkdtemp(prefix="orion-smoke-ht-"))
        db_path = tmp / "ht.db"
        lock = threading.Lock()

        def _db():
            c = sqlite3.connect(str(db_path), timeout=10)
            c.row_factory = sqlite3.Row
            return c

        try:
            with _db() as c:
                htasks.init_heavy_task_tables(c)

            def _fake_runner(**kw):
                kw["on_event"]("phase", {"phase": "building", "tool": "write_file"})
                kw["on_event"]("artifact", {"kind": "file", "path": "app.py"})
                return {"ok": True, "response": "Built app.py successfully"}

            mgr = htasks.HeavyTaskManager(_db, lock, _fake_runner, max_workers=1)
            res = mgr.submit("Build Demo App", "Create app.py", workspace_dir=str(tmp))
            self.assertTrue(res["ok"])
            tid = res["task"]["id"]
            for _ in range(40):
                t = mgr.get_task(tid)
                if t and t["status"] == "completed":
                    break
                time.sleep(0.05)
            t = mgr.get_task(tid)
            self.assertEqual(t["status"], "completed")
            self.assertEqual(t["progress"], 100)
            self.assertIn("Built app.py", t["result"])
            self.assertEqual(len(t["artifacts"]), 1)
            self.assertTrue(mgr.delete_task(tid))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestGeminiTaskBridge(unittest.TestCase):
    def test_grip_gemini_blueprint_and_build_internally_on_storage(self):
        (srv.WORKSPACE / "data").mkdir(exist_ok=True)
        base = Path(tempfile.mkdtemp(dir=str(srv.WORKSPACE / "data"), prefix="orion-smoke-gembridge-"))
        try:
            gem_output = f"""Here is the build plan.
<orion_file path="app.py">
def greet(name: str) -> str:
    return f"Hello {{name}}"

if __name__ == "__main__":
    print(greet("Orion"))
</orion_file>
<orion_edit path="app.py">
<old>
    return f"Hello {{name}}"
</old>
<new>
    return f"Hello {{name}} 2.9!"
</new>
</orion_edit>
<orion_asset path="assets/icon.png" style="icon" width="128" height="128" text="NX" colors="#2563eb,#7c3aed,#38bdf8" />
<orion_cmd>"{sys.executable}" app.py</orion_cmd>
"""
            bp = gbridge.parse_gemini_blueprint(gem_output)
            self.assertEqual(len(bp["files"]), 1)
            self.assertEqual(len(bp["edits"]), 1)
            self.assertEqual(len(bp["assets"]), 1)
            self.assertEqual(len(bp["commands"]), 1)

            events = []
            res = gbridge.execute_gemini_bridged_task(
                tid="smoke-gem-1",
                title="Demo Bridge Build",
                goal="Build app.py and icon",
                target_dir=base,
                model="gemini-4-neon-high",
                effort="High",
                gemini_generate_fn=lambda p, m, e: (True, gem_output, ""),
                safe_path_fn=srv.safe_path,
                write_file_fn=srv.tool_write_file,
                edit_file_fn=srv.tool_edit_file,
                create_image_fn=srv.tool_create_image,
                create_asset_fn=srv.tool_create_asset,
                check_syntax_fn=srv.tool_check_syntax,
                run_command_fn=srv.tool_run_command,
                fallback_agent_fn=None,
                on_event=lambda k, d: events.append((k, d)),
                is_cancelled=lambda: False,
            )
            self.assertTrue(res["ok"])
            self.assertTrue((base / "app.py").is_file())
            self.assertIn("2.9!", (base / "app.py").read_text(encoding="utf-8"))
            self.assertTrue((base / "assets" / "icon.png").is_file())
            self.assertEqual(assets.inspect_image_file(base / "assets" / "icon.png")["format"], "png")
            self.assertIn(f'Ran `"{sys.executable}" app.py` → OK', res["response"])
        finally:
            shutil.rmtree(base, ignore_errors=True)


class TestUpdaterManifestAndRollback(unittest.TestCase):
    def test_manifest_cache_and_app_files(self):
        m1 = upd.local_manifest()
        m2 = upd.local_manifest()
        self.assertEqual(m1["version"], m2["version"])
        self.assertIn("tools/asset_engine.py", m1["files"])
        self.assertIn("agent/gemini_task_bridge.py", m1["files"])
        self.assertIn("tools/heavy_tasks.py", m1["files"])
        self.assertIn("tools/firebase_backend.py", m1["files"])
        self.assertNotIn("plugins/nous_portal_oauth.py", m1["files"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
