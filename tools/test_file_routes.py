#!/usr/bin/env python3
"""The path-taking API routes only serve allowed folders, to signed-in users.

Runs the real Handler on an ephemeral loopback port against a throwaway
project tree, so no real project data is ever served or read.

    python tools/test_file_routes.py
"""
from __future__ import annotations

import http.client
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server  # noqa: E402

# the gate asks every API call for this start's token
TOKEN = {"X-Orion-Token": server.SECURITY_KERNEL.session_token} if server.SECURITY_KERNEL else {}
SECRET = b"TOP-SECRET"
MEDIA = b"0123456789"

MEDIA_ROUTE = "/api/media/file"
TEXT_ROUTES = ("/api/file", "/api/storage/file")
OUTPUT_ROUTES = ("/api/artifact/file", "/api/adk/artifact")
ALL_ROUTES = (MEDIA_ROUTE,) + TEXT_ROUTES + OUTPUT_ROUTES

OUTPUT_FILES = (
    ".orion_uploads/clip.mp4",
    ".orion_adk_outputs/artifacts/shot.png",
    "data/adk/outputs/task/render.mp4",
    "data/unified_outputs/videos/reel.mp4",
    "data/brain/conv/screen.png",
)
WORKSPACE_MEDIA = ("assets/logo.png", "projects/app/icon.svg")

PRIVATE_FILES = (
    "data/auth/antigravity.json",
    "data/auth/avatar.png",
    "data/orion.db",
    "data/private.png",
    ".env",
    ".orion/rules/rule.md",
    ".git/logo.png",
    "projects/.hidden/a.png",
    ".orion_uploads/.env",
    ".orion_uploads/signing.pem",
    "data/brain/conv/.tokens.json",
    "firebase/serviceAccountKey.json",
    "projects/client_secret_123.json",
)


class FileRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        base = Path(cls._tmp.name).resolve()
        cls.root = base / "project"
        cls.outside = base / "outside"
        cls.home = base / "home"
        for rel in OUTPUT_FILES + WORKSPACE_MEDIA:
            cls._write(cls.root / rel, MEDIA)
        cls._write(cls.root / "projects/notes.txt", b"notes")
        for rel in PRIVATE_FILES:
            cls._write(cls.root / rel, SECRET)
        cls._write(cls.outside / "secret.png", SECRET)
        cls._write(cls.outside / "secret.txt", SECRET)
        cls._write(cls.home / ".ssh/id_rsa", SECRET)
        cls._write(cls.home / "photo.png", SECRET)
        cls._write(cls.home / ".gemini/antigravity/brain/c1/pic.png", MEDIA)

        cls._patches = [
            mock.patch.object(server, "ROOT", cls.root),
            mock.patch.object(server, "WORKSPACE", cls.root),
            mock.patch.object(server, "get_google_auth", None),
            mock.patch.dict(os.environ, {"HOME": str(cls.home), "USERPROFILE": str(cls.home)}),
        ]
        for p in cls._patches:
            p.start()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()
        for p in reversed(cls._patches):
            p.stop()
        cls._tmp.cleanup()

    @staticmethod
    def _write(path: Path, body: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)

    def get(self, route: str, path: str, headers: dict | None = None) -> tuple[int, bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=10)
        try:
            conn.request("GET", f"{route}?path={quote(path, safe='')}", headers={**TOKEN, **(headers or {})})
            res = conn.getresponse()
            return res.status, res.read()
        finally:
            conn.close()

    def assert_refused(self, paths, routes=ALL_ROUTES) -> None:
        for route in routes:
            for path in paths:
                with self.subTest(route=route, path=path):
                    status, body = self.get(route, path)
                    self.assertIn(status, (403, 404))
                    self.assertNotIn(SECRET, body)

    def test_media_plays_from_output_folders_and_workspace(self) -> None:
        for rel in OUTPUT_FILES + WORKSPACE_MEDIA:
            for path in (rel, str(self.root / rel)):
                with self.subTest(path=path):
                    self.assertEqual(self.get(MEDIA_ROUTE, path), (200, MEDIA))
        gemini = self.home / ".gemini/antigravity/brain/c1/pic.png"
        self.assertEqual(self.get(MEDIA_ROUTE, str(gemini)), (200, MEDIA))

    def test_media_range_requests_work(self) -> None:
        got = self.get(MEDIA_ROUTE, ".orion_uploads/clip.mp4", {"Range": "bytes=2-5"})
        self.assertEqual(got, (206, b"2345"))
        for spec, want in (("bytes=-3", (206, b"789")), ("bytes=7-", (206, b"789")),
                           ("bytes=50-", (416, b"")), ("bytes=abc", (200, MEDIA))):
            with self.subTest(range=spec):
                self.assertEqual(self.get(MEDIA_ROUTE, ".orion_uploads/clip.mp4", {"Range": spec}), want)

    def test_artifacts_load_from_output_folders(self) -> None:
        for route in OUTPUT_ROUTES:
            for rel in OUTPUT_FILES:
                if route == "/api/artifact/file" and rel.endswith(".mp4"):
                    continue
                with self.subTest(route=route, path=rel):
                    self.assertEqual(self.get(route, str(self.root / rel)), (200, MEDIA))
        self.assertEqual(self.get("/api/artifact/file", "shot.png"), (200, MEDIA))

    def test_workspace_text_files_still_open(self) -> None:
        for route in TEXT_ROUTES:
            with self.subTest(route=route):
                status, body = self.get(route, "projects/notes.txt")
                self.assertEqual(status, 200)
                self.assertIn(b"notes", body)

    def test_media_route_serves_only_media(self) -> None:
        self.assert_refused(("projects/notes.txt",), routes=(MEDIA_ROUTE,))

    def test_private_files_are_refused(self) -> None:
        self.assert_refused(PRIVATE_FILES)
        self.assert_refused(str(self.root / rel) for rel in PRIVATE_FILES)

    def test_paths_outside_the_allowed_folders_are_refused(self) -> None:
        for route in ALL_ROUTES:
            self.assert_refused((
                str(self.outside / "secret.png"),
                str(self.outside / "secret.txt"),
                str(self.home / "photo.png"),
                str(self.home / ".ssh/id_rsa"),
                "~/photo.png",
                "../outside/secret.png",
            ), routes=(route,))

    def test_traversal_and_case_variants_are_refused(self) -> None:
        self.assert_refused((
            ".orion_uploads/../data/auth/antigravity.json",
            ".orion_uploads/../data/auth/avatar.png",
            "assets/../../outside/secret.png",
            "data/brain/../auth/avatar.png",
            "data\\brain\\..\\auth\\avatar.png",
            "DATA/AUTH/ANTIGRAVITY.JSON",
            "Data/Auth/Avatar.PNG",
            "Projects/.HIDDEN/a.png",
            "FIREBASE/ServiceAccountKey.JSON",
        ))

    def test_windows_path_tricks_are_refused(self) -> None:
        absolute = str(self.root / "data/auth/avatar.png")
        self.assert_refused((
            "\\\\127.0.0.1\\nope\\secret.png",
            "//127.0.0.1/nope/secret.png",
            "\\\\?\\" + absolute,
            "\\\\.\\" + absolute,
            "data/auth/avatar.png.",
            "data./auth/avatar.png",
            "data /auth/avatar.png",
            "data/auth/avatar.png::$DATA",
            ".orion_uploads/clip.mp4:hidden",
            "data/auth/avatar.png\0.mp4",
        ))

    @unittest.skipUnless(os.name == "nt", "junctions are a Windows feature")
    def test_junction_out_of_an_output_folder_is_refused(self) -> None:
        link = self.root / ".orion_uploads" / "link"
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(self.root / "data" / "auth")],
                       check=True, capture_output=True)
        try:
            self.assert_refused((".orion_uploads/link/avatar.png",))
        finally:
            os.rmdir(link)

    def test_routes_require_sign_in(self) -> None:
        class SignedOut:
            def is_auth_required(self):
                return True

            def get_session(self, *a, **kw):
                return {"authenticated": False}

            def get_persistent_session(self):
                return None

        with mock.patch.object(server, "get_google_auth", lambda: SignedOut()):
            for route in ALL_ROUTES:
                with self.subTest(route=route):
                    self.assertEqual(self.get(route, ".orion_uploads/clip.mp4")[0], 401)


if __name__ == "__main__":
    unittest.main()
