"""Two subagents working at once keep their own steps, and their words stay out of the main answer."""
import asyncio, pathlib, sys, types, unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT)]
import claude_agent_sdk
import claude_agent_engine as engine


def make(kind, **fields):
    return type(kind, (), {})() if not fields else type(kind, (types.SimpleNamespace,), {})(**fields)


def stream(event, parent=None):
    return make("StreamEvent", event=event, parent_tool_use_id=parent)


def start(tid, name, parent=None, index=1):
    return stream({"type": "content_block_start", "index": index, "content_block": {"type": "tool_use", "id": tid, "name": name}}, parent)


def args(text, parent=None, index=1):
    return stream({"type": "content_block_delta", "index": index, "delta": {"type": "input_json_delta", "partial_json": text}}, parent)


def say(text, parent=None):
    return stream({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}}, parent)


def stop(parent=None, index=1):
    return stream({"type": "content_block_stop", "index": index}, parent)


def result(tid, text, parent=None):
    return make("UserMessage", parent_tool_use_id=parent,
                content=[make("ToolResultBlock", tool_use_id=tid, content=text, is_error=False)])


SCRIPT = [
    say("I will split this."),
    start("A", "Agent"), args('{"description": "one"}'), stop(),
    start("B", "Agent", index=2), args('{"description": "two"}', index=2), stop(index=2),
    say("secret chatter", "A"),
    # both subagents stream a call at the same block index, interleaved
    start("a1", "mcp__orion__read_file", "A"), start("b1", "mcp__orion__read_file", "B"),
    args('{"path": "one.txt"}', "A"), args('{"path": "two.txt"}', "B"), stop("A"), stop("B"),
    result("a1", "edit_file error: old_text not found", "A"), result("b1", "fine", "B"),
    result("A", "one done"), result("B", "two done"),
    say("All done."),
    make("ResultMessage", result="All done.", usage={}, is_error=False, num_turns=1, total_cost_usd=0),
]


class SubagentEvents(unittest.TestCase):
    def setUp(self):
        self.events, self.saved = [], []

        async def fake_query(**_):
            for m in SCRIPT:
                yield m

        deps = {"emit": lambda k, d: self.events.append((k, d)), "workspace": str(ROOT), "tool_output_cap": 4000,
                "add_message": lambda cid, role, content, **kw: self.saved.append((role, content, kw)),
                "cancel": None, "orchestrate": True}
        with mock.patch.dict(engine._DEPS, deps), mock.patch.object(claude_agent_sdk, "query", fake_query):
            asyncio.run(engine._run_async("c1", "go", deps["emit"], False, "Medium", 5, None, "sys"))

    def test_steps_belong_to_the_subagent_that_took_them(self):
        full = {d["id"]: d for k, d in self.events if k == "tool" and d["args"]}
        self.assertEqual((full["a1"]["parent"], full["a1"]["args"]), ("A", {"path": "one.txt"}))
        self.assertEqual((full["b1"]["parent"], full["b1"]["args"]), ("B", {"path": "two.txt"}))
        self.assertNotIn("parent", full["A"])

    def test_subagent_text_is_not_part_of_the_answer(self):
        self.assertEqual("".join(d["text"] for k, d in self.events if k == "delta"), "I will split this.All done.")

    def test_a_tool_that_reports_an_error_is_marked_failed(self):
        ok = {d["id"]: d["ok"] for k, d in self.events if k == "tool_result"}
        self.assertEqual(ok, {"a1": False, "b1": True, "A": True, "B": True})

    def test_text_between_steps_is_saved_once(self):
        texts = [c for role, c, _ in self.saved if role == "assistant" and c]
        self.assertEqual(texts, ["I will split this.", "All done."])
        calls = [kw["tool_calls"][0] for _, _, kw in self.saved if kw.get("tool_calls")]
        self.assertEqual([c.get("parent") for c in calls], ["A", "B", None, None])


if __name__ == "__main__":
    unittest.main()
