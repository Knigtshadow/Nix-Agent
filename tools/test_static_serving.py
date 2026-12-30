#!/usr/bin/env python3
"""Static file serving is limited to Frontend/ and assets/.

Runs the real Handler on an ephemeral loopback port against a throwaway
project tree, so no real project data is ever served or read.

    python tools/test_static_serving.py
"""
from __future__ import annotations

import http.client
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server  # noqa: E402

SECRET = b"TOP-SECRET"

ALLOWED_FILES = {
    "Frontend/index.html": "/Frontend-index",
    "Frontend/bootstrap.js": "bootstrap",
    "Frontend/css/app.css": "css",
    "Frontend/js/core.js": "core",
    "Frontend/swarm_board/index.html": "swarm",
    "Frontend/assets/only-in-frontend.svg": "fe-asset",
    "assets/orion-logo.png": "logo",
    "assets/icons/icon.svg": "icon",
}

PRIVATE_FILES = (
    "data/auth/antigravity.json",
    "logs/bridge_audit.jsonl",
    ".orion/rules/rule.md",
    ".env",
    ".gitignore",
    "tools/server.py",
    "agent/engine.py",
    "package.json",
    "README.md",
    "data.js",
    "Frontend/.env",
    "assets/.hidden",
)


class StaticServingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name)
        for rel, body in ALLOWED_FILES.items():
            cls._write(rel, body.encode())
        for rel in PRIVATE_FILES:
            cls._write(rel, SECRET)
        cls._real_root = server.ROOT
        server.ROOT = cls.root
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()
        server.ROOT = cls._real_root
        cls._tmp.cleanup()

    @classmethod
    def _write(cls, rel: str, body: bytes) -> None:
        path = cls.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)

    def get(self, path: str) -> tuple[int, bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=10)
        try:
            conn.request("GET", path)
            res = conn.getresponse()
            return res.status, res.read()
        finally:
            conn.close()

    def assert_refused(self, paths) -> None:
        for path in paths:
            with self.subTest(path=path):
                status, body = self.get(path)
                self.assertIn(status, (403, 404))
                self.assertNotIn(SECRET, body)

    def test_root_serves_the_frontend_index(self) -> None:
        self.assertEqual(self.get("/"), (200, b"/Frontend-index"))

    def test_frontend_and_asset_urls_load(self) -> None:
        cases = {
            "/index.html": b"/Frontend-index",
            "/bootstrap.js?v=2": b"bootstrap",
            "/css/app.css": b"css",
            "/js/core.js": b"core",
            "/Frontend/css/app.css": b"css",
            "/swarm_board/index.html?swarm=1": b"swarm",
            "/assets/orion-logo.png": b"logo",
            "/assets/icons/icon.svg": b"icon",
            "/assets/only-in-frontend.svg": b"fe-asset",
        }
        for path, body in cases.items():
            with self.subTest(path=path):
                self.assertEqual(self.get(path), (200, body))

    def test_files_outside_the_allowlist_are_refused(self) -> None:
        self.assert_refused("/" + rel for rel in PRIVATE_FILES)

    def test_case_variants_are_refused(self) -> None:
        self.assert_refused((
            "/DATA/auth/antigravity.json",
            "/Data/Auth/Antigravity.JSON",
            "/LOGS/bridge_audit.jsonl",
            "/.ORION/rules/rule.md",
            "/Tools/Server.py",
            "/FRONTEND/.ENV",
        ))

    def test_traversal_is_refused(self) -> None:
        self.assert_refused((
            "/../data/auth/antigravity.json",
            "/assets/../data/auth/antigravity.json",
            "/Frontend/../data/auth/antigravity.json",
            "/css/../../data/auth/antigravity.json",
            "/assets/%2e%2e/data/auth/antigravity.json",
            "/assets/..%2fdata%2fauth%2fantigravity.json",
            "/assets\\..\\data\\auth\\antigravity.json",
            "/assets/..\\data\\auth\\antigravity.json",
            "/Frontend/..%5cdata%5cauth%5cantigravity.json",
            "/assets/.../data/auth/antigravity.json",
        ))

    def test_windows_path_tricks_are_refused(self) -> None:
        absolute = (self.root / "data/auth/antigravity.json").as_posix()
        self.assert_refused((
            "/" + absolute,
            "/assets/" + absolute,
            "/data/auth/antigravity.json.",
            "/data/auth/antigravity.json::$DATA",
            "/Frontend/.env::$DATA",
            "/Frontend/.env.",
            "/\\\\127.0.0.1\\nope\\file",
            "/assets/orion-logo.png%00.txt",
        ))


if __name__ == "__main__":
    unittest.main()
