"""Orion Live through the real request handler, with a stand-in for Google."""
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import gemini_live as gl
import server
from fake_live import FakeLive

LOUD, QUIET = b"\x00\x20" * 1600, b"\x00\x00" * 1600


class RoutesTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeLive()
        self.http = server.SinglePortHTTPServer(("127.0.0.1", 0), server.Handler)
        self.port = self.http.server_address[1]
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.fake.stop); self.addCleanup(self.http.server_close); self.addCleanup(self.http.shutdown)
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        for p in (mock.patch.dict("os.environ", ORION_LIVE_ENGINE="gemini"), mock.patch.object(gl, "URL", self.fake.url), mock.patch.object(server.cog, "get_gemini_api_key", return_value="k"),
                  mock.patch.object(server, "_ensure_anthropic_bridge", return_value=False), mock.patch.object(server.Handler, "_require_google_auth", return_value=False),
                  mock.patch.object(gl, "chats", side_effect=lambda f, c: []), mock.patch.object(gl, "finish", side_effect=lambda s, f, x, real=gl.finish: real(s, Path(tmp.name), x))):
            p.start(); self.addCleanup(p.stop)

    def call(self, method, path, body=None, token=True, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=8)
        if token:
            headers["X-Orion-Token"] = server.SECURITY_KERNEL._session_token
        c.request(method, path, body if isinstance(body, (bytes, type(None))) else json.dumps(body), headers)
        return c.getresponse()

    def test_a_talk_from_start_to_transcript(self):
        d = json.load(self.call("POST", "/api/live/start", {"voice": "Puck"}))
        self.assertTrue(d["ok"], d)
        events = self.call("GET", "/api/live/events?id=" + d["id"])
        for pcm in (LOUD, QUIET):
            self.assertTrue(json.load(self.call("POST", "/api/live/audio?id=" + d["id"], pcm))["ok"])
        kinds = []
        while "turn" not in kinds:
            line = events.readline().decode()
            if line.startswith("event: "):
                kinds.append(line[7:].strip())
        self.assertIn("audio", kinds)
        self.assertEqual([x["role"] for x in json.load(self.call("POST", "/api/live/end", {"id": d["id"]}))["lines"]], ["user", "voice"])

    def test_strangers_are_refused(self):
        self.assertEqual(self.call("POST", "/api/live/start", {}, token=False).status, 401)
        self.assertEqual(self.call("POST", "/api/live/start", {}, Origin="https://evil.example").status, 403)
        self.assertEqual(self.fake.setups, [])

    def test_offline_mode_never_connects(self):
        with mock.patch.object(server.SECURITY_KERNEL, "get_policy", return_value={"offline_mode": True, "local_only": True}):
            self.assertEqual(json.load(self.call("POST", "/api/live/start", {}))["code"], "offline")
        self.assertEqual(self.fake.setups, [])


if __name__ == "__main__":
    unittest.main()
