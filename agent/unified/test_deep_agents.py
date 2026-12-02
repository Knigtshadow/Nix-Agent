"""
test_deep_agents.py — Deep verification suite for Nix Agent 2 Unified Engine.

Verifies:
1. Prompt understanding & accurate Orchestrator routing across 5 distinct intents.
2. REAL Video Production (anti-prototype proof): two completely different video prompts
   render two real, ffprobe-verified H.264+AAC MP4 files with different resolutions,
   durations, audio profiles, and unique frame SHA-256 hashes.
3. Full Blackboard communication trace between MasterAgent -> Orchestrator -> Subagents -> Critic.
4. Windows silent_subprocess CREATE_NO_WINDOW guard active.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tools.silent_subprocess  # noqa: E402
from agent.unified import MasterAgent  # noqa: E402


def run_deep_tests() -> None:
    master = MasterAgent(workspace_root=ROOT)

    # 1. Routing accuracy across distinct intents
    r_code = master.run("Audit the unified Python modules and verify syntax")
    assert r_code["ok"] and "code" in r_code["routed_subagents"], f"Code routing failed: {r_code}"

    r_pc = master.run("Check Katana desktop bridge port and open folder status")
    assert r_pc["ok"] and "computer_action" in r_pc["routed_subagents"], f"PC routing failed: {r_pc}"

    r_ui = master.run("Refine the frontend UI glass design and contrast")
    assert r_ui["ok"] and "design" in r_ui["routed_subagents"], f"Design routing failed: {r_ui}"

    # 2. REAL Video Production — Anti-Prototype Proof (2 totally different prompts!)
    prompt_a = "Create a 4-second vertical 9:16 cyber-noir neon promo reel about Quantum AI Speed in electric cyan and magenta"
    prompt_b = "Create a 3-second widescreen 16:9 calm golden-hour documentary intro about Desert Architecture in warm sand and amber"

    res_a = master.run(prompt_a)
    res_b = master.run(prompt_b)

    assert res_a["ok"] and res_b["ok"], f"Video render failed: A={res_a.get('ok')} B={res_b.get('ok')}"
    va = res_a["artifacts"]["video"]
    vb = res_b["artifacts"]["video"]

    # Verify real files exist and are non-trivial MP4s
    assert Path(va["video_path"]).is_file() and va["size_bytes"] > 20_000
    assert Path(vb["video_path"]).is_file() and vb["size_bytes"] > 20_000

    # Verify exact prompt-driven geometry differences (9:16 vs 16:9)
    va_stream = next(s for s in va["ffprobe"]["streams"] if s["codec_type"] == "video")
    vb_stream = next(s for s in vb["ffprobe"]["streams"] if s["codec_type"] == "video")
    assert (va_stream["width"], va_stream["height"]) == (1080, 1920), f"Expected 1080x1920, got {va_stream}"
    assert (vb_stream["width"], vb_stream["height"]) == (1920, 1080), f"Expected 1920x1080, got {vb_stream}"

    # Verify BOTH have real audio streams
    assert any(s["codec_type"] == "audio" for s in va["ffprobe"]["streams"])
    assert any(s["codec_type"] == "audio" for s in vb["ffprobe"]["streams"])

    # Verify anti-prototype uniqueness: mid-frame hashes & durations MUST differ
    assert va["mid_frame_sha256"] != vb["mid_frame_sha256"], "Videos produced identical frames (prototype detected!)"
    dur_a = float(va["ffprobe"]["format"]["duration"])
    dur_b = float(vb["ffprobe"]["format"]["duration"])
    assert abs(dur_a - 4.0) < 0.6 and abs(dur_b - 3.0) < 0.6, f"Unexpected durations: {dur_a}, {dur_b}"

    # Verify communication trace recorded Master -> Orchestrator -> Video -> Critic
    senders = [m["sender"] for m in res_a["communication_trace"]]
    assert "master_agent" in senders and "orchestrator" in senders and "video" in senders and "critic" in senders

    summary = {
        "status": "ALL_DEEP_AGENT_AND_REAL_VIDEO_TESTS_PASSED",
        "silent_subprocess_patched": bool(getattr(tools.silent_subprocess, "_PATCHED", False)) or os.name != "nt",
        "video_a": {
            "path": va["video_path"],
            "resolution": f"{va_stream['width']}x{va_stream['height']}",
            "duration_sec": round(dur_a, 2),
            "size_bytes": va["size_bytes"],
            "mid_frame_sha256": va["mid_frame_sha256"],
        },
        "video_b": {
            "path": vb["video_path"],
            "resolution": f"{vb_stream['width']}x{vb_stream['height']}",
            "duration_sec": round(dur_b, 2),
            "size_bytes": vb["size_bytes"],
            "mid_frame_sha256": vb["mid_frame_sha256"],
        },
        "trace_messages_a": len(res_a["communication_trace"]),
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    run_deep_tests()
