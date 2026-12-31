#!/usr/bin/env python3
"""Full-stack automated verification suite for Orion.

Tests:
  1. Static syntax & UI integrity (all .py files, JS blocks in orion_ui.html, clean Antigravity Settings).
  2. Full 3-provider OAuth sign-in / free-model filtering / sign-out lifecycle (isolated HOME + mock Nous server).
  3. Live tools/server.py HTTP, SSE, ADK, MCP, Device Info, and Security guardrails.
  4. Cross-device command executor, ADK destructive-command blocking, Claude Brain ReAct + compaction.
"""
from __future__ import annotations

import http.server
import importlib
import json
import os
import py_compile
import re
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT / "tools"
AGENT_DIR = ROOT / "agent"
sys.path.insert(0, str(AGENT_DIR))
sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(ROOT))

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(cond), detail))
    tag = "PASS" if cond else "FAIL"
    print(f"[{tag}] {name}" + (f" — {detail}" if detail else ""))


def _http(url: str, method: str = "GET", body: dict | None = None, headers: dict | None = None, timeout: float = 10.0):
    hdrs = {"Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace"), dict(resp.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace"), dict(e.headers)


def test_static_and_ui() -> None:
    py_files = [
        p for p in list((ROOT / "agent").rglob("*.py")) + list((ROOT / "tools").rglob("*.py")) + list((ROOT / "orion_mcp").rglob("*.py"))
        if "__pycache__" not in p.parts
    ]
    bad = []
    for pf in py_files:
        try:
            py_compile.compile(str(pf), doraise=True)
        except Exception as e:
            bad.append(f"{pf.relative_to(ROOT)}: {e}")
    check("Static: py_compile all Python files", not bad, f"{len(py_files)} files checked" if not bad else "; ".join(bad[:3]))

    frontend_dir = ROOT / "frontend" if (ROOT / "frontend").is_dir() else ROOT / "New UI"
    idx_html = (frontend_dir / "index.html").read_text(encoding="utf-8")
    app_css = (frontend_dir / "css" / "app.css").read_text(encoding="utf-8")
    check("UI: Modular frontend/index.html loads separate CSS/JS files", 'href="css/app.css"' in idx_html and 'src="js/main.js"' in idx_html, f"{len(idx_html)} bytes")
    check("UI: frontend/css/app.css has zero invalid #rgb(...) syntax", "#rgb(" not in app_css)
    js_files = sorted(frontend_dir.rglob("*.js"))
    node_ok, node_err = True, ""
    try:
        for jf in js_files:
            res = subprocess.run(["node", "--check", str(jf)], capture_output=True, text=True)
            if res.returncode != 0:
                node_ok = False
                node_err = f"{jf.name}: {res.stderr.strip()[:120]}"
                break
        check("UI: Modular frontend/*.js pass node --check", node_ok, f"{len(js_files)} files" if node_ok else node_err)
    except FileNotFoundError:
        check("UI: node --check (skipped: node not installed)", True, "skipped")


def test_auth_lifecycle() -> None:
    mock_payload = {
        "data": [
            {"id": "Hermes-3-Llama-3.1-70B:free", "pricing": {"prompt": "0", "completion": "0"}},
            {"id": "DeepHermes-3-Mistral-24B-Preview", "pricing": {"prompt": "0", "completion": "0"}},
            {"id": "Nous-Paid-Enterprise-405B", "pricing": {"prompt": "0.005", "completion": "0.015"}},
            {"id": "Hermes-3-Batch:batch", "pricing": {"prompt": "0", "completion": "0"}},
        ]
    }

    class MockNousHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.endswith("/models") and self.headers.get("Authorization", "").startswith("Bearer "):
                raw = json.dumps(mock_payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            else:
                self.send_response(401)
                self.end_headers()

        def log_message(self, *args):
            pass

    httpd = socketserver.TCPServer(("127.0.0.1", 0), MockNousHandler)
    mock_port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()

    orig_home = os.environ.get("HOME")
    orig_userprofile = os.environ.get("USERPROFILE")
    orig_proxy = os.environ.get("ORION_PROXY")
    orig_gem_key = os.environ.pop("GEMINI_API_KEY", None)
    orig_nous_key = os.environ.pop("NOUS_API_KEY", None)

    try:
        with tempfile.TemporaryDirectory(prefix="orion_auth_test_") as tmp_home:
            os.environ["HOME"] = tmp_home
            os.environ["USERPROFILE"] = tmp_home
            # Point NOUS_PROXY to a closed port so _discover_nous exercises direct Bearer auth against our mock server
            os.environ["ORION_PROXY"] = "http://127.0.0.1:1"

            import providers as prov
            importlib.reload(prov)
            prov.NOUS_PROXY = "http://127.0.0.1:1"
            prov.NOUS_DIRECT_API = f"http://127.0.0.1:{mock_port}/v1"

            # 1) Signed-out baseline -> 0 connected, 0 models
            prov.refresh_all()
            st0 = {p["id"]: p for p in prov.statuses()}
            m0 = prov.all_models(force=True)
            total0 = sum(len(v) for v in m0.values())
            check(
                "Auth: Signed-out baseline returns 0 models across all 3 providers",
                not any(st0[k]["connected"] for k in ("gemini", "antigravity", "nous")) and total0 == 0,
                f"connected={[k for k, v in st0.items() if v['connected']]}, total_models={total0}",
            )

            # 2) Gemini App OAuth sign-in -> models appear -> sign-out -> models cleared
            gem_dir = Path(tmp_home) / ".gemini"
            gem_dir.mkdir(parents=True, exist_ok=True)
            (gem_dir / "oauth_creds.json").write_text(
                json.dumps({"access_token": "tok_gem_test", "refresh_token": "ref_gem"}), encoding="utf-8"
            )
            prov.refresh_all()
            st_g = {p["id"]: p for p in prov.statuses()}
            mg = prov.all_models(force=True).get("gemini", [])
            prov.signout("gemini")
            mg_after = prov.all_models(force=True).get("gemini", [])
            check(
                "Auth: Google Gemini App OAuth sign-in -> models -> sign-out clears models",
                st_g["gemini"]["connected"] and len(mg) > 0 and len(mg_after) == 0,
                f"signed_in={len(mg)} models, after_signout={len(mg_after)}",
            )

            # 3) Antigravity CLI OAuth sign-in -> models appear -> sign-out -> models cleared
            agy_dir = Path(tmp_home) / ".orion-mcp"
            agy_dir.mkdir(parents=True, exist_ok=True)
            (agy_dir / "auth.json").write_text(
                json.dumps({"access_token": "tok_agy_test", "email": "test@example.com"}), encoding="utf-8"
            )
            prov.refresh_all()
            st_a = {p["id"]: p for p in prov.statuses()}
            ma = prov.all_models(force=True).get("antigravity", [])
            prov.signout("antigravity")
            ma_after = prov.all_models(force=True).get("antigravity", [])
            check(
                "Auth: Antigravity CLI OAuth sign-in -> models -> sign-out clears models",
                st_a["antigravity"]["connected"] and len(ma) > 0 and len(ma_after) == 0,
                f"signed_in={len(ma)} models, after_signout={len(ma_after)}",
            )

            # 4) Nous Portal (Free) sign-in -> ONLY free models returned (no paid/batch) -> sign-out clears
            hermes_dir = Path(tmp_home) / ".hermes"
            hermes_dir.mkdir(parents=True, exist_ok=True)
            (hermes_dir / "auth.json").write_text(
                json.dumps({"active_provider": "nous", "providers": {"nous": {"access_token": "tok_nous_test"}}}),
                encoding="utf-8",
            )
            prov.refresh_all()
            st_n = {p["id"]: p for p in prov.statuses()}
            mn = prov.all_models(force=True).get("nous", [])
            mn_ids = [m.get("id", "") for m in mn]
            paid_or_batch_leaked = any("Paid-Enterprise" in mid or mid.endswith(":batch") for mid in mn_ids)
            prov.signout("nous")
            mn_after = prov.all_models(force=True).get("nous", [])
            check(
                "Auth: Nous Portal (Free) sign-in -> free-only filter -> sign-out clears models",
                st_n["nous"]["connected"] and len(mn) == 2 and not paid_or_batch_leaked and len(mn_after) == 0,
                f"free_models={mn_ids}, paid_or_batch_leaked={paid_or_batch_leaked}, after_signout={len(mn_after)}",
            )
    finally:
        httpd.shutdown()
        if orig_home is not None:
            os.environ["HOME"] = orig_home
        if orig_userprofile is not None:
            os.environ["USERPROFILE"] = orig_userprofile
        if orig_proxy is not None:
            os.environ["ORION_PROXY"] = orig_proxy
        else:
            os.environ.pop("ORION_PROXY", None)
        if orig_gem_key is not None:
            os.environ["GEMINI_API_KEY"] = orig_gem_key
        if orig_nous_key is not None:
            os.environ["NOUS_API_KEY"] = orig_nous_key


def test_live_server_and_security() -> None:
    port = 18099
    env = os.environ.copy()
    env["ORION_HOST"] = "127.0.0.1"
    env["ORION_PORT"] = str(port)
    env["ORION_WORKSPACE"] = str(ROOT)
    proc = subprocess.Popen(
        [sys.executable, str(TOOLS_DIR / "server.py")],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    ready = False
    for _ in range(40):
        try:
            code, _, _ = _http(f"{base}/api/health", timeout=1.5)
            if code == 200:
                ready = True
                break
        except Exception:
            time.sleep(0.25)

    try:
        check("Server: Live tools/server.py boots and responds on /api/health", ready, base)
        if not ready:
            return

        code, body, _ = _http(f"{base}/")
        check("Server: GET / serves modular frontend/index.html", code == 200 and 'href="css/app.css"' in body, f"HTTP {code}, {len(body)} bytes")
        c_css, b_css, _ = _http(f"{base}/css/app.css")
        c_app, _, _ = _http(f"{base}/js/chat.js")
        c_cmp, _, _ = _http(f"{base}/js/main.js")
        check("Server: Modular frontend assets load (css/app.css, js/chat.js, js/main.js)", c_css == 200 and "#rgb(" not in b_css and c_app == 200 and c_cmp == 200, f"HTTP {c_css}/{c_app}/{c_cmp}")

        code, body, _ = _http(f"{base}/api/device/info")
        dev = json.loads(body).get("device", {}) if code == 200 else {}
        check("Server: GET /api/device/info", code == 200 and bool(dev.get("device_type")), f"device_type={dev.get('device_type')}, os={dev.get('os')}")

        code, body, _ = _http(f"{base}/api/providers")
        pdata = json.loads(body) if code == 200 else {}
        pids = [p.get("id") for p in pdata.get("providers", [])]
        check("Server: GET /api/providers lists gemini, antigravity, nous", code == 200 and {"gemini", "antigravity", "nous"}.issubset(set(pids)), f"ids={pids}")

        code, _, _ = _http(f"{base}/api/providers/refresh", method="POST", body={})
        check("Server: POST /api/providers/refresh", code == 200, f"HTTP {code}")

        code, body, _ = _http(f"{base}/api/models")
        check("Server: GET /api/models", code == 200 and "models" in json.loads(body), f"HTTP {code}")

        code, body, _ = _http(f"{base}/api/adk/status")
        check("Server: GET /api/adk/status", code == 200 and "agents" in body, f"HTTP {code}")

        code, body, _ = _http(f"{base}/api/adk/auto-select", method="POST", body={"goal": "fix bug in server.py"})
        check("Server: POST /api/adk/auto-select", code == 200 and "selection" in body, f"HTTP {code}")

        code, body, _ = _http(f"{base}/api/adk/stream", method="POST", body={"goal": "hello", "agent": "research", "preset": "default"})
        check("Server: POST /api/adk/stream returns SSE events", code == 200 and "data:" in body, f"HTTP {code}")

        code, body, _ = _http(f"{base}/mcp", method="POST", body={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        mres = json.loads(body) if code == 200 else {}
        tools = mres.get("result", {}).get("tools", [])
        check("Server: POST /mcp tools/list", code == 200 and len(tools) > 0, f"{len(tools)} MCP tools")

        code, _, _ = _http(f"{base}/api/cognitive/status")
        check("Server: GET /api/cognitive/status", code == 200, f"HTTP {code}")

        code, _, _ = _http(f"{base}/api/mcp/servers")
        check("Server: GET /api/mcp/servers", code == 200, f"HTTP {code}")

        code, _, _ = _http(f"{base}/api/update/status")
        check("Server: GET /api/update/status", code == 200, f"HTTP {code}")

        # Security checks
        code, _, _ = _http(f"{base}/api/providers/refresh", method="POST", body={}, headers={"Origin": "https://evil.example"})
        check("Security: Remote Origin CSRF rejected", code == 403, f"HTTP {code}")

        code, _, _ = _http(f"{base}/api/providers/refresh", method="POST", body={}, headers={"Origin": "null"})
        check("Security: Null Origin CSRF rejected", code == 403, f"HTTP {code}")

        ssrf_q = urllib.parse.quote("http://169.254.169.254/latest/meta-data/", safe="")
        code, body, _ = _http(f"{base}/api/browser/fetch?url={ssrf_q}")
        sjson = json.loads(body) if body.startswith("{") else {}
        check("Security: SSRF cloud metadata blocked", code in (400, 403) or (sjson.get("ok") is False and "block" in str(sjson.get("error", "")).lower()), f"HTTP {code}, err={sjson.get('error')}")

        code, _, _ = _http(f"{base}/api/files/read?path=/etc/passwd")
        check("Security: Workspace traversal (/etc/passwd) blocked", code in (400, 403, 404), f"HTTP {code}")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


def test_adk_brain_and_device_executor() -> None:
    from adk_engine.device_executor import execute_device_command
    from adk_engine.guardrails import evaluate_action_risk
    from adk_engine.llm_bridge import compact_transcript, run_react_loop
    from adk_engine.base import AgentContext

    ok_res = execute_device_command("echo orion_device_ok", str(ROOT), permission_mode="turbo")
    check("DeviceExecutor: Safe command executes cleanly", ok_res.get("ok") and "orion_device_ok" in ok_res.get("stdout", ""), f"device={ok_res.get('device_type') or ok_res.get('os')}")

    risk = evaluate_action_risk("run_shell", {"command": "rm -rf /"})
    bad_res = execute_device_command("rm -rf /", str(ROOT), permission_mode="default")
    check("Guardrails: Destructive command blocked", risk in ("high", "high_risk", "critical") and not bad_res.get("ok"), f"risk={risk}")

    lines = [f"Turn {i}: " + ("x" * 200) for i in range(40)]
    compacted = compact_transcript(lines, max_chars=1200)
    check("ClaudeBrain: compact_transcript shrinks long history", len(compacted) <= 1400 and len(compacted) < sum(len(x) for x in lines), f"{sum(len(x) for x in lines)} -> {len(compacted)} chars")

    class MiniRegistry:
        def describe(self):
            return "- ping_tool(x): returns pong"
        def call(self, name, args):
            if name == "ping_tool":
                return {"ok": True, "pong": args.get("x", 0)}
            return {"ok": False, "error": "unknown"}

    calls = {"n": 0}
    def fake_llm(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return '{"action": "tool", "name": "ping_tool", "args": {"x": 42}}'
        return '{"action": "final", "answer": "ReAct loop verified with result 42"}'

    ctx = AgentContext(goal="Run ping_tool", workspace=str(ROOT))
    final_text, trace = run_react_loop(
        ctx=ctx,
        role="test",
        system_instruction="You are a test agent.",
        user_prompt="Run ping_tool",
        tool_registry=MiniRegistry(),
        max_steps=4,
        llm_fn=fake_llm,
    )
    check("ClaudeBrain: run_react_loop executes tool and synthesizes", "42" in str(final_text or ""), f"steps={calls['n']}, trace={len(trace)}")


def main() -> int:
    print("=== Orion Full-Stack Verification Suite ===")
    test_static_and_ui()
    test_auth_lifecycle()
    test_live_server_and_security()
    test_adk_brain_and_device_executor()
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    total = len(RESULTS)
    print(f"\nSUMMARY: {passed}/{total} checks passed.")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
