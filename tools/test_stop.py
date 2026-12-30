#!/usr/bin/env python3
"""Stop must end a run even when the model never answers.

    python tools/test_stop.py
"""
from __future__ import annotations

import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claude_agent_engine as engine  # noqa: E402


class Stop(unittest.TestCase):
    def test_silent_model_is_stopped(self):
        async def silent(*, prompt, options):
            import asyncio

            await asyncio.sleep(60)
            yield  # never reached in time

        events, pressed = [], threading.Event()
        threading.Timer(1.0, pressed.set).start()
        started = time.monotonic()
        with mock.patch("claude_agent_sdk.query", silent):
            engine.run_claude_agent_sdk_agent(
                "c-stop", "hi", "", "default", lambda name, data: events.append(name), deps={"system_prompt": "x", "workspace": ".", "cancel": lambda _: pressed.is_set()})
        self.assertLess(time.monotonic() - started, 15)
        self.assertIn("stopped", events)
        self.assertNotIn("error", events)


if __name__ == "__main__":
    unittest.main()
