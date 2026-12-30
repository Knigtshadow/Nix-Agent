"""How a prompt too long for the command line reaches Antigravity CLI.

A bare ``--print`` with the prompt on standard input exits with "flag needs an argument",
so long prompts go as one stream-json ``user`` message (checked against CLI 1.6.6).
"""
import json

STREAM_INPUT_FLAGS = ["--input-format", "stream-json"]


def stdin_message(prompt: str) -> str:
    return json.dumps({"event": "user", "message": {"role": "user", "content": prompt}}) + "\n"
