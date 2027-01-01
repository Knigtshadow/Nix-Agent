#!/usr/bin/env python3
"""A prompt too long for the command line must reach Antigravity CLI through stream-json."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "agent"))
import antigravity_exact_engine as engine  # noqa: E402
import orion_cli_engine  # noqa: E402,F401  (same input helper; must import)

e = engine.get_exact_engine()

short, piped = e.build_command(binary="agy", prompt="hi", model="m", cwd=ROOT)
assert not piped and "--print=hi" in short and "--input-format" not in short

long_prompt = "line one\n" + "é" * 5000
cmd, piped = e.build_command(binary="agy", prompt=long_prompt, model="m", cwd=ROOT)
assert piped
assert "--print" not in cmd, "a bare --print makes the CLI exit: flag needs an argument"
assert cmd[cmd.index("--input-format") + 1] == "stream-json"

assert int(cmd[cmd.index("--print-timeout") + 1].rstrip("s")) >= 3600, "long turns must not be cut off at ten minutes"

line = engine.stdin_message(long_prompt)
assert line.endswith("\n") and line.count("\n") == 1
assert json.loads(line) == {"event": "user", "message": {"role": "user", "content": long_prompt}}
# Live round trip, only on request: it uses the signed-in account.
if "--live" in sys.argv:
    done = [x for x in e.stream_turn("test-long", "Reply with OK only. " + "x" * 5000, "gemini-4-neon-low", cwd=ROOT / ".cache" / "tmp" / "agyprobe", permission_mode="default")]
    print(str(done[-1])[:300])
print("OK")
