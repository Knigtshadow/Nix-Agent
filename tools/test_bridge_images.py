"""Pictures reach the model, a model that cannot see still answers, and the helper tool stays short."""
import io
import os
import sys
from urllib.error import HTTPError

sys.path.insert(0, os.path.dirname(__file__))
import claude_agent_engine as engine
import local_anthropic_bridge as bridge

picture = {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "QUJD"}}
messages = bridge._to_openai_messages([{"role": "user", "content": [
    {"type": "tool_result", "tool_use_id": "c1", "content": [{"type": "text", "text": "sheet"}, picture]}]}])
assert [m["role"] for m in messages] == ["tool", "user"]
assert messages[1]["content"][1]["image_url"]["url"] == "data:image/jpeg;base64,QUJD"

sent = []


def fake(request, timeout=0):
    sent.append(request.data.decode())
    if "image_url" in sent[-1]:
        raise HTTPError(request.full_url, 400, "no vision", {}, io.BytesIO(b""))
    return "ok"


real, bridge.urlopen = bridge.urlopen, fake
try:
    assert bridge._open_upstream({"model": "x", "messages": messages}, sleep=lambda _: None) == "ok"
finally:
    bridge.urlopen = real
assert len(sent) == 2 and "cannot see images" in sent[1]

tools = bridge._to_openai_tools([{"name": "Agent", "description": "a" * 9000, "input_schema": {}}])
assert tools[0]["function"]["description"] == bridge.AGENT_TOOL_BRIEF

os.environ["ORION_CLAUDE_CLI"] = "X:/claude.exe"
assert engine._cli_path() == "X:/claude.exe"
del os.environ["ORION_CLAUDE_CLI"]
assert engine._cli_path() is None or "amr22" not in open(engine.__file__, encoding="utf-8").read()
print("OK bridge images")
