"""A stand-in for `agy acp` in tests: one command that needs permission."""
import json
import sys


def send(message):
    print(json.dumps({"jsonrpc": "2.0", **message}), flush=True)


def update(**body):
    send({"method": "session/update", "params": {"sessionId": "s1", "update": body}})


prompt_id = None
for line in sys.stdin:
    message = json.loads(line)
    method = message.get("method")
    if method in ("initialize", "session/set_model", "session/load"):
        send({"id": message["id"], "result": {}})
    elif method == "session/new":
        send({"id": message["id"], "result": {"sessionId": "s1"}})
    elif method == "session/prompt":
        prompt_id = message["id"]
        call = {"toolCallId": "c1", "name": "run_command", "args": {"CommandLine": "echo hi"}}
        update(sessionUpdate="tool_call", status="in_progress", **call)
        send({"id": 77, "method": "session/request_permission", "params": {"toolCall": call, "options": [
            {"optionId": "allow", "kind": "allow_once"}, {"optionId": "deny", "kind": "reject_once"}]}})
    elif message.get("id") == 77:
        allowed = message["result"]["outcome"].get("optionId") == "allow"
        update(sessionUpdate="tool_call_update", toolCallId="c1", status="completed" if allowed else "failed",
               content=[{"type": "content", "content": {"type": "text", "text": "hi" if allowed else "no"}}])
        update(sessionUpdate="agent_message_chunk", content={"type": "text", "text": "done"})
        send({"id": prompt_id, "result": {"stopReason": "end_turn"}})
