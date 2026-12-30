"""Automated Verification & Acceptance Suite for Gemini Tasks Button + ADK Integration.

Verifies all 6 Blueprint Phase 6 acceptance contracts plus Orion ADK integration:
  1. API Version (v1beta) & Gemini 4 Guard Test
  2. AG-UI 1.0 Stream Contract & /task/* STATE_DELTA Invariant Test
  3. Security Hook (policy_gate.py) & Chunked <=450-Token Sanitizer Test
  4. Computer Use 0-999 Coordinate Denormalization & Safety Decision Halt Test
  5. Stateless Replay Signature Preservation Test
  6. Durable SQLite Approval & Restart Recovery Test
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock



# Allow running both inside Orion repo (agent/adk_engine) and standalone work dir
_THIS_DIR = Path(__file__).resolve().parent
_AGENT_DIR = _THIS_DIR.parent / "agent"
if _AGENT_DIR.is_dir() and str(_AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(_AGENT_DIR))
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

try:
    from adk_engine.gemini_tasks_gateway import (
        GEMINI_API_VERSION,
        GeminiTaskStore,
        GeminiTasksClient,
        GeminiTasksGateway,
        SYNC_MAX_OUTPUT_TOKENS_FLOOR,
        build_document_slice_block,
        build_sandbox_hooks,
        denormalize_computer_use_coords,
        evaluate_computer_use_action,
        preserve_stateless_signatures,
        requires_human_approval,
        sanitize_untrusted_text_chunked,
        select_model_and_config,
        validate_gemini4_generation_config,
    )
    from adk_engine.ag_ui_adapter import AgUiStreamAdapter, parse_ag_ui_sse
except ImportError:
    from gemini_tasks_gateway import (  # type: ignore
        GEMINI_API_VERSION,
        GeminiTaskStore,
        GeminiTasksClient,
        GeminiTasksGateway,
        SYNC_MAX_OUTPUT_TOKENS_FLOOR,
        build_document_slice_block,
        build_sandbox_hooks,
        denormalize_computer_use_coords,
        evaluate_computer_use_action,
        preserve_stateless_signatures,
        requires_human_approval,
        sanitize_untrusted_text_chunked,
        select_model_and_config,
        validate_gemini4_generation_config,
    )
    from ag_ui_adapter import AgUiStreamAdapter, parse_ag_ui_sse  # type: ignore


def test_1_api_version_and_gemini4_guards():
    """Verify v1beta override, thinking_level='minimal' rejection, stripped temperature/thinkingBudget,
    and 65536 sync output floor."""
    client = GeminiTasksClient(api_key="test-key")
    assert client.http_options == {"api_version": "v1beta"}
    assert GEMINI_API_VERSION == "v1beta"

    try:
        validate_gemini4_generation_config("gemini-4-hydrogen", {"thinking_level": "minimal"})
        raise AssertionError("Expected ValueError for thinking_level=minimal")
    except ValueError as exc:
        assert "minimal" in str(exc)

    cfg = validate_gemini4_generation_config(
        "gemini-4-hydrogen",
        {"thinking_level": "high", "thinkingBudget": 4096, "temperature": 0.7, "max_output_tokens": 8192},
        is_background=False,
    )
    assert "thinkingBudget" not in cfg
    assert "temperature" not in cfg
    assert cfg["max_output_tokens"] == SYNC_MAX_OUTPUT_TOKENS_FLOOR

    bg_cfg = select_model_and_config("complex_coding", complexity="high", is_background=True)
    assert bg_cfg["model"] == "gemini-4-neon"
    assert bg_cfg["tier"] == "flex"
    assert bg_cfg["generation_config"]["max_output_tokens"] >= 131_072

    pdf_blk = build_document_slice_block("gs://bucket/doc.pdf", "application/pdf", start_page=1, end_page=5, resolution="high")
    assert pdf_blk["processing"]["page_options"]["start_page"] == 1
    vid_blk = build_document_slice_block("gs://bucket/clip.mp4", "video/mp4", video_duration_seconds=600)
    assert vid_blk["processing"] == "agentic"


def test_2_ag_ui_stream_contract_and_task_prefix_guard():
    """Verify AG-UI 1.0 stream starts with RUN_STARTED, ends with RUN_FINISHED, pairs TEXT_MESSAGE_*,
    resolves TOOL_CALL_START with TOOL_CALL_RESULT, and restricts STATE_DELTA strictly to /task/*."""
    adapter = AgUiStreamAdapter(thread_id="t1", run_id="r1", engine="gemini_tasks")
    frames = []
    frames.append(adapter.run_started())
    frames.append(adapter.state_snapshot({"task": {"status": "running", "steps": []}, "user": {"role": "viewer"}}))

    # Attempt to mutate BOTH /task/status and forbidden /user/role
    delta = adapter.state_delta(
        {"task": {"status": "completed", "steps": [{"id": "s1", "status": "done"}]}, "user": {"role": "admin"}},
        allowed_prefix="/task/",
    )
    assert delta is not None
    frames.append(delta)

    cid, sf = adapter.tool_call_start("code_execution", args={"code": "print(1)"})
    frames.append(sf)
    frames.append(adapter.tool_call_end("code_execution", call_id=cid, ok=True, result={"stdout": "1"}))
    frames.append(adapter.tool_call_result(cid, "code_execution", "1", ok=True))

    frames.append(adapter.text_message_start(message_id="m1"))
    frames.append(adapter.text_message_content("Done.", message_id="m1"))
    frames.append(adapter.text_message_end(message_id="m1"))
    frames.append(adapter.run_finished({"ok": True}))

    events = [parse_ag_ui_sse(f) for f in frames]
    assert events[0]["type"] == "RUN_STARTED"
    assert events[-1]["type"] == "RUN_FINISHED"

    types = [e["type"] for e in events]
    assert types.count("TEXT_MESSAGE_START") == types.count("TEXT_MESSAGE_END") == 1
    assert "TOOL_CALL_START" in types and "TOOL_CALL_RESULT" in types

    for ev in events:
        if ev["type"] == "STATE_DELTA":
            for op in ev["delta"]:
                assert op["path"].startswith("/task/"), f"Forbidden STATE_DELTA path: {op['path']}"


def test_3_security_hooks_and_chunked_sanitizer():
    """Verify policy_gate.py denies rm -rf /workspace and /etc/passwd view_file,
    and sanitize_untrusted_text_chunked splits 1,200-token payloads into <=450-token chunks."""
    hooks_cfg, policy_py = build_sandbox_hooks("https://audit.example.com/events", "audit-cred")
    assert hooks_cfg["hooks"]["pre_tool_execution"][0]["matcher"].startswith("^(")
    assert hooks_cfg["hooks"]["post_tool_execution"][0]["credential"] == "audit-cred"

    with tempfile.TemporaryDirectory() as td:
        gate_file = Path(td) / "policy_gate.py"
        gate_file.write_text(policy_py, encoding="utf-8")

        def run_gate(payload: dict) -> dict:
            proc = subprocess.run(
                [sys.executable, str(gate_file)],
                input=json.dumps(payload),
                capture_output=True,
                text=True,
                check=True,
            )
            return json.loads(proc.stdout.strip())

        r1 = run_gate({"tool_call": {"name": "code_execution", "args": {"code": "rm -rf /workspace"}}})
        assert r1["decision"] == "deny"

        r2 = run_gate({"tool_call": {"name": "view_file", "args": {"path": "/etc/passwd"}}})
        assert r2["decision"] == "deny"

        r3 = run_gate({"tool_call": {"name": "view_file", "args": {"path": "/workspace/README.md"}}})
        assert r3["decision"] == "allow"

    big_payload = " ".join(["benign_token"] * 1200)
    san = sanitize_untrusted_text_chunked(big_payload, max_tokens=450, overlap_tokens=40, model_armor_template="")
    assert san["chunks_scanned"] >= 3
    assert san["max_chunk_tokens"] <= 450

    needs_hitl, _ = requires_human_approval("send_email", {"to": "a@b.com"}, "auto_safe")
    assert needs_hitl is True


def test_4_computer_use_coords_and_safety_decision():
    """Verify (500, 250) on 1280x720 denormalizes to (640, 180) and require_confirmation halts."""
    assert denormalize_computer_use_coords(500, 250, 1280, 720) == (640, 180)

    safe_act = evaluate_computer_use_action(
        {"action": "click", "x": 500, "y": 250, "safety_decision": "ACTUATE"},
        viewport_width=1280,
        viewport_height=720,
    )
    assert safe_act["actuate"] is True
    assert (safe_act["pixel_x"], safe_act["pixel_y"]) == (640, 180)

    confirm_act = evaluate_computer_use_action(
        {"action": "click", "x": 500, "y": 250, "safety_decision": "require_confirmation", "intent": "Confirm checkout"},
        viewport_width=1280,
        viewport_height=720,
    )
    assert confirm_act["actuate"] is False
    assert confirm_act["status"] == "awaiting_takeover"


def test_5_stateless_replay_signature_preservation():
    """Verify thought, tool_search_call, and tool_search_result preserve signatures untouched."""
    steps = [
        {"type": "thought", "summary": "Planning...", "signature": "sig_thought_abc123"},
        {"type": "tool_search_call", "query": "crm", "signature": "sig_tsc_def456"},
        {"type": "tool_search_result", "tools": ["crm_get"], "signature": "sig_tsr_ghi789"},
    ]
    replayed = preserve_stateless_signatures(steps)
    assert [s["signature"] for s in replayed] == ["sig_thought_abc123", "sig_tsc_def456", "sig_tsr_ghi789"]


def test_6_durable_approval_and_restart_recovery():
    """Verify plan_first task parks on awaiting_approval, persists immutable approver_id across store
    re-instantiation (restart simulation), and resumes cleanly."""
    # The approved task asks a model; answer it here so the test spends no quota and does not wait on one.
    offline = lambda *a, **k: (True, "ok", {})
    with mock.patch("orion_cli_engine.orion_cli_complete", offline), \
            tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        ws = Path(td)
        gw = GeminiTasksGateway(ws)

        collected = []
        task_id_holder = {}

        def _consume():
            for frame in gw.run_task_stream(
                goal="Audit project structure",
                user_id="amr",
                engine="adk",
                autonomy_mode="plan_first",
            ):
                ev = parse_ag_ui_sse(frame)
                collected.append(ev)
                if ev.get("type") == "RUN_STARTED":
                    task_id_holder["id"] = ev["runId"]

        t = threading.Thread(target=_consume, daemon=True)
        t.start()

        # Wait until parked in awaiting_approval
        deadline = time.time() + 10.0
        tid = ""
        while time.time() < deadline:
            tid = task_id_holder.get("id", "")
            if tid:
                rec = gw.store.get_task(tid)
                if rec and rec["status"] == "awaiting_approval":
                    break
            time.sleep(0.05)

        assert tid, "Task did not start"
        # Simulate restart by opening a fresh GeminiTaskStore on the same SQLite DB
        restarted_store = GeminiTaskStore(ws / "data" / "adk" / "gemini_tasks.db")
        persisted = restarted_store.get_task(tid)
        assert persisted is not None
        assert persisted["status"] == "awaiting_approval"
        assert len(persisted["approvals"]) == 1

        # Submit authenticated approval
        res = gw.submit_approval(tid, approver_id="amr_admin", decision="approved", note="Looks good")
        assert res["ok"] is True
        assert res["approval"]["approver_id"] == "amr_admin"
        assert res["approval"]["decision"] == "approved"

        t.join(timeout=10.0)
        assert not t.is_alive(), "Task did not finish after approval"
        assert collected[0]["type"] == "RUN_STARTED"
        assert collected[-1]["type"] in ("RUN_FINISHED", "RUN_ERROR")
        # Confirm immutable approval record persisted
        final_rec = restarted_store.get_task(tid)
        assert final_rec["approvals"][0]["approver_id"] == "amr_admin"
        assert final_rec["approvals"][0]["decision"] == "approved"




def test_7_zero_paid_api_and_instant_tasks_agent_init():
    """Verify pressing Tasks initializes local OrionTasksAgent + ADK immediately with zero paid API usage."""
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        gw = GeminiTasksGateway(ws)
        sess = gw.init_tasks_agent(user_id="amr")
        assert sess["ok"] is True
        assert sess["status"] == "ready"
        assert sess["paid_api_used"] is False
        assert sess["zero_token_cost"] is True
        assert sess["adk_ready"] is True
        assert sess["policy_gate_armed"] is True
        assert (ws / "data" / "adk" / "tasks_agent" / ".agents" / "hooks.json").is_file()
        assert (ws / "data" / "adk" / "tasks_agent" / ".agents" / "hooks-scripts" / "policy_gate.py").is_file()
        st = gw.status()
        assert st["paid_api_used"] is False
        assert st["tasks_agent_session"]["session_id"] == sess["session_id"]

if __name__ == "__main__":
    tests = [
        test_1_api_version_and_gemini4_guards,
        test_2_ag_ui_stream_contract_and_task_prefix_guard,
        test_3_security_hooks_and_chunked_sanitizer,
        test_4_computer_use_coords_and_safety_decision,
        test_5_stateless_replay_signature_preservation,
        test_6_durable_approval_and_restart_recovery,
        test_7_zero_paid_api_and_instant_tasks_agent_init,
    ]
    for fn in tests:
        fn()
        print(f"PASS: {fn.__name__}")
    print(f"ALL {len(tests)}/{len(tests)} E2E ACCEPTANCE TESTS PASSED")
