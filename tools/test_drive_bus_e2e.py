"""Automated E2E verification for LocalPromptEnhancer + Google Drive Bus + HealerSubagent."""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

_THIS_DIR = Path(__file__).resolve().parent
_AGENT_DIR = _THIS_DIR.parent / "agent"
if _AGENT_DIR.is_dir() and str(_AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(_AGENT_DIR))
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

try:
    from adk_engine.prompt_enhancer import LocalPromptEnhancer
    from adk_engine.drive_bus import DriveBus
except ImportError:
    from prompt_enhancer import LocalPromptEnhancer  # type: ignore
    from drive_bus import DriveBus  # type: ignore


def test_1_local_prompt_enhancer():
    enh = LocalPromptEnhancer()
    plan = enh.interpret_and_enhance("Build a three.js glowing task timeline and fix python server routes")
    assert "code" in plan.domains and "design" in plan.domains
    assert len(plan.groups) == 3
    assert "OBJECTIVE:" in plan.enhanced_prompt
    assert "no prototypes" in plan.enhanced_prompt.lower()


def test_2_drive_bus_lifecycle_and_self_healing():
    with tempfile.TemporaryDirectory() as td:
        bus = DriveBus(td, sync_to_drive=False)

        def _runner(grp, sub):
            if sub["id"] == "st_exec_1" and not sub.get("healing_attempt"):   # fails once, the healer retry works
                return {"ok": False, "error": "Simulated damaged subtask output"}
            if sub.get("healing_attempt"):
                return {"ok": True, "output": f"Recovered {sub['title']}"}
            return {"ok": True, "output": f"Verified {sub['title']}"}

        job = bus.submit_job(
            "Refactor backend API and verify tests",
            origin="tablet",
            execute_locally=True,
            subtask_runner=_runner,
        )
        jid = job["job_id"]

        # Stream SSE frames until completion
        events = []
        for frame in bus.stream_job_sse(jid, poll_seconds=0.05, max_wait_seconds=10.0):
            txt = frame.decode("utf-8")
            for line in txt.splitlines():
                if line.startswith("data: "):
                    events.append(json.loads(line[6:]))

        assert len(events) >= 2
        final = events[-1]
        assert final["status"] == "done"
        # Confirm HealerSubagent repaired st_exec_1 automatically
        exec_grp = next(g for g in final["groups"] if g["id"] == "grp_execute")
        st1 = next(s for s in exec_grp["subtasks"] if s["id"] == "st_exec_1")
        assert st1["healer_agent"] == "HealerSubagent"
        assert st1["status"] == "done"
        assert "Recovered" in st1["output"]
        assert (Path(td) / "drive_bus" / "outbox" / f"{jid}.json").is_file()


if __name__ == "__main__":
    test_1_local_prompt_enhancer()
    print("PASS: test_1_local_prompt_enhancer")
    test_2_drive_bus_lifecycle_and_self_healing()
    print("PASS: test_2_drive_bus_lifecycle_and_self_healing")
    print("ALL 2/2 DRIVE BUS & PROMPT ENHANCER E2E TESTS PASSED")
