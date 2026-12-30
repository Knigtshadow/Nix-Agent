#!/usr/bin/env python3
"""The Anthropic bridge calls the model once per turn and keeps tool order valid.

Runs the real bridge handler against a fake OpenAI upstream on loopback.

    python tools/test_anthropic_bridge.py
"""
from __future__ import annotations

import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))
import local_anthropic_bridge as bridge  # noqa: E402

CALLS: list[dict] = []
FAIL_FIRST: list[int] = []


class Upstream(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        CALLS.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        if FAIL_FIRST:
            self.send_response(FAIL_FIRST.pop())
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        chunks = [
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "f", "arguments": "{}"}}]}}]},
            {"choices": [{"delta": {"content": "hi"}, "finish_reason": "tool_calls"}]},
        ]
        body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body.encode())


def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class BridgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.up, cls.br = serve(Upstream), serve(bridge.Handler)
        bridge.UPSTREAM = f"http://127.0.0.1:{cls.up.server_port}"
        bridge.log = lambda msg: None

    @classmethod
    def tearDownClass(cls):
        cls.up.shutdown()
        cls.br.shutdown()

    def setUp(self):
        CALLS.clear()

    def ask(self):
        body = {"model": "vendor/model:free", "stream": True, "messages": [{"role": "user", "content": "x"}]}
        req = Request(f"http://127.0.0.1:{self.br.server_port}/v1/messages", data=json.dumps(body).encode())
        with urlopen(req, timeout=10) as r:
            return [json.loads(l[5:]) for l in r.read().decode().splitlines() if l.startswith("data:")]

    def test_one_upstream_call_per_turn(self):
        self.ask()
        self.assertEqual(len(CALLS), 1)

    def test_text_delta_uses_text_block_index_when_tool_comes_first(self):
        events = self.ask()
        kinds = {e["index"]: e["content_block"]["type"] for e in events if e["type"] == "content_block_start"}
        delta = next(e for e in events if e.get("delta", {}).get("type") == "text_delta")
        self.assertEqual(kinds[delta["index"]], "text")

    def test_retries_after_rate_limit(self):
        FAIL_FIRST.append(429)
        self.assertTrue(any(e["type"] == "message_stop" for e in self.ask()))
        self.assertEqual(len(CALLS), 2)

    def test_tool_results_follow_tool_calls_before_extra_text(self):
        out = bridge._to_openai_messages([
            {"role": "assistant", "content": [{"type": "tool_use", "id": "c1", "name": "f", "input": {}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": "ok"},
                                         {"type": "text", "text": "reminder"}]},
        ])
        self.assertEqual([m["role"] for m in out], ["assistant", "tool", "user"])


if __name__ == "__main__":
    unittest.main()
