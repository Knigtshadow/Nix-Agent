#!/usr/bin/env python3
"""A long system prompt must not go on the command line (Windows stops at 32,767 characters).

    python tools/test_long_prompt.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claude_agent_engine as engine  # noqa: E402


class LongPrompt(unittest.TestCase):
    def test_prompt_is_passed_as_a_file_and_removed(self):
        prompt = "أ rule\n" * 8000
        seen = {}

        async def query(*, prompt, options):
            seen["spec"] = options.system_prompt
            seen["text"] = Path(options.system_prompt["path"]).read_text(encoding="utf-8")
            return
            yield  # an async generator with no messages

        with mock.patch("claude_agent_sdk.query", query), mock.patch.dict(engine._DEPS, {"workspace": "."}):
            asyncio.run(engine._run_async("c1", "hi", lambda *a: None, False, "medium", 2, None, "أ rule\n" * 8000))
        self.assertEqual(seen["spec"]["type"], "file")
        self.assertEqual(seen["text"], prompt)
        self.assertFalse(os.path.exists(seen["spec"]["path"]))


if __name__ == "__main__":
    unittest.main()
