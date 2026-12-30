import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import desktop_history as history  # noqa: E402

CID = "11111111-2222-3333-4444-555555555555"


class HistoryTests(unittest.TestCase):
    def test_lists_desktop_chats_and_reads_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            con = sqlite3.connect(home / "conversation_summaries.db")
            con.execute("create table conversation_summaries(conversation_id, title, preview, step_count, "
                        "last_modified_time, app_data_dir, parent_conversation_id)")
            con.execute("insert into conversation_summaries values(?, 'T', '', 2, '2026-01-01 10:00:00', 'antigravity', '')", (CID,))
            con.execute("insert into conversation_summaries values('x', 'cli', '', 2, '2026-01-02', 'antigravity-cli', '')")
            con.commit()
            con.close()
            log = history.transcript_path(CID, home)
            log.parent.mkdir(parents=True)
            log.write_text("\n".join(json.dumps(s) for s in [
                {"type": "USER_INPUT", "content": "<USER_REQUEST>\nhi\n</USER_REQUEST>\n<META>x</META>"},
                {"type": "GENERIC", "content": "tool noise"},
                {"type": "PLANNER_RESPONSE", "content": "hello"}]), encoding="utf-8")
            self.assertEqual([c["id"] for c in history.list_chats(home)], [CID])
            self.assertEqual([m["text"] for m in history.read_chat(CID, home)["messages"]], ["hi", "hello"])

    def test_refuses_path_like_ids(self):
        with self.assertRaises(ValueError):
            history.read_chat("../../secrets")


if __name__ == "__main__":
    unittest.main()
