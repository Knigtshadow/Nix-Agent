"""Headless Official Google Gemini CLI Brain for Nix-Agent-2 (stdlib only).

Executes planning and reasoning headlessly via the official open-source
`@google/gemini-cli` using the user's existing Google OAuth login
(`~/.gemini/oauth_creds.json`) — NO paid API keys, NO open browser window,
and NO Antigravity (`agy`) dependency.

Combines with Nix Agent 2's local workers (`local_workers.py`),
`gemini_task_bridge.py`, `loop_agent.py`, and `memory_bank.py` to deliver
a full local "Tasks" experience directly on the user's PC.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from gemini_task_bridge import BLUEPRINT_SYSTEM_PROMPT, parse_gemini_blueprint
from local_workers import index_project_assets
from loop_agent import LoopAgent, verify_outputs
from memory_bank import MemoryBank, get_memory_bank

OAUTH_CREDS_PATH = Path.home() / ".gemini" / "oauth_creds.json"
GOOGLE_ACCOUNTS_PATH = Path.home() / ".gemini" / "google_accounts.json"
GEMINI_SETTINGS_PATH = Path.home() / ".gemini" / "settings.json"

# Windows .cmd wrapper limit is 8KB (CreateProcess is 32KB); pipe prompts > 4KB via stdin.
_PROMPT_ARG_MAX_BYTES = 4096


def _read_google_account_email() -> str:
    """Return the active Google account email from ~/.gemini/google_accounts.json if present."""
    try:
        if GOOGLE_ACCOUNTS_PATH.is_file():
            data = json.loads(GOOGLE_ACCOUNTS_PATH.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                active = data.get("active")
                if isinstance(active, str) and "@" in active:
                    return active.strip()
                if isinstance(active, dict) and active.get("email"):
                    return str(active["email"]).strip()
    except Exception:
        pass
    return ""


def _oauth_creds_valid() -> bool:
    """Check whether ~/.gemini/oauth_creds.json exists and contains OAuth tokens."""
    try:
        if not OAUTH_CREDS_PATH.is_file():
            return False
        data = json.loads(OAUTH_CREDS_PATH.read_text(encoding="utf-8-sig"))
        return isinstance(data, dict) and bool(data.get("access_token") or data.get("refresh_token"))
    except Exception:
        return False


def _atomic_write_text(path: Path, content: str) -> None:
    """Atomically write UTF-8 text via a same-directory temp file + os.replace()."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tf:
            tmp_path = tf.name
            tf.write(content)
            tf.flush()
            try:
                os.fsync(tf.fileno())
            except OSError:
                pass
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _ensure_oauth_settings() -> None:
    """Ensure ~/.gemini/settings.json is valid UTF-8 (no BOM) configured for Google OAuth.

    Backs up corrupt JSON before resetting and writes atomically via temp file + os.replace().
    """
    GEMINI_SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    current: dict[str, Any] = {}
    if GEMINI_SETTINGS_PATH.is_file():
        corrupt = False
        try:
            parsed = json.loads(GEMINI_SETTINGS_PATH.read_text(encoding="utf-8-sig"))
            if isinstance(parsed, dict):
                current = parsed
            else:
                corrupt = True
        except Exception:
            corrupt = True
        if corrupt:
            backup = GEMINI_SETTINGS_PATH.with_name(
                f"{GEMINI_SETTINGS_PATH.name}.corrupt.{int(time.time())}.bak"
            )
            try:
                shutil.copy2(GEMINI_SETTINGS_PATH, backup)
            except OSError:
                pass
            current = {}

    sec = current.setdefault("security", {})
    if not isinstance(sec, dict):
        sec = {}
        current["security"] = sec
    auth = sec.setdefault("auth", {})
    if not isinstance(auth, dict):
        auth = {}
        sec["auth"] = auth
    auth["selectedType"] = "oauth-personal"
    _atomic_write_text(GEMINI_SETTINGS_PATH, json.dumps(current, indent=2) + "\n")


def _safe_blueprint_target(root: Path, rel_path: str) -> Path:
    """Resolve a blueprint write target and ensure it strictly stays within `root`."""
    raw = (rel_path or "").strip()
    if not raw or "\x00" in raw:
        raise ValueError(f"Invalid empty or NUL blueprint path: {rel_path!r}")
    candidate = Path(raw)
    if candidate.is_absolute():
        raise ValueError(f"Absolute blueprint path is not allowed: {rel_path!r}")
    root_resolved = root.resolve()
    dst = (root_resolved / candidate).resolve()
    if dst == root_resolved or not dst.is_relative_to(root_resolved):
        raise ValueError(f"Path traversal blocked outside project root: {rel_path!r}")
    return dst


def find_gemini_cli() -> list[str] | None:
    """Locate the official Google `gemini` CLI binary (or npx fallback)."""
    for candidate in ("gemini", "gemini.cmd"):
        found = shutil.which(candidate)
        if found:
            return [found]
    appdata = os.environ.get("APPDATA")
    if appdata:
        npm_bin = Path(appdata) / "npm" / "gemini.cmd"
        if npm_bin.is_file():
            return [str(npm_bin)]
    npx = shutil.which("npx.cmd") or shutil.which("npx")
    if npx:
        return [npx, "-y", "@google/gemini-cli"]
    return None


def gemini_cli_status() -> dict[str, Any]:
    """Return installation and Google OAuth sign-in status for official Gemini CLI."""
    cmd = find_gemini_cli()
    oauth_valid = _oauth_creds_valid()
    email = _read_google_account_email()
    installed_directly = bool(cmd and len(cmd) == 1)
    verified = bool(cmd and oauth_valid)
    return {
        "ok": True,
        "installed": installed_directly,
        "command": cmd or [],
        "oauth_authenticated": oauth_valid,
        "verified": verified,
        "account_email": email,
        "oauth_path": str(OAUTH_CREDS_PATH),
        "uses_antigravity": False,
        "uses_api_key": False,
        "ready": verified,
        "next_hint": (
            f"Google OAuth verified{f' ({email})' if email else ''}."
            if verified
            else "Click Sign in with Google to authenticate Gemini CLI via OAuth."
        ),
    }


def signout_gemini_cli() -> dict[str, Any]:
    """Clear cached Google OAuth credentials & active account state for Gemini CLI."""
    removed: list[str] = []
    for p in (OAUTH_CREDS_PATH, GOOGLE_ACCOUNTS_PATH):
        try:
            if p.is_file():
                p.unlink()
                removed.append(str(p))
        except OSError:
            pass
    _ensure_oauth_settings()
    return {
        "ok": True,
        "removed": removed,
        "status": gemini_cli_status(),
        "message": "Signed out and cleared local Google OAuth session cache.",
    }


def launch_gemini_cli_signin(fresh_account: bool = False) -> dict[str, Any]:
    """Ensure OAuth settings and launch interactive Gemini CLI sign-in flow (no API keys)."""
    if fresh_account:
        signout_gemini_cli()
    cmd = find_gemini_cli()
    if not cmd:
        return {
            "ok": False,
            "error": "Official Google Gemini CLI is not installed. Run: npm install -g @google/gemini-cli",
        }
    _ensure_oauth_settings()
    env = dict(os.environ)
    env.pop("GEMINI_API_KEY", None)
    env.pop("GOOGLE_API_KEY", None)
    env["GEMINI_CLI_TRUST_WORKSPACE"] = "true"
    try:
        kwargs: dict[str, Any] = {"env": env}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010)
        subprocess.Popen(cmd, **kwargs)
        return {
            "ok": True,
            "launched": True,
            "status": gemini_cli_status(),
            "message": "Launched Google OAuth sign-in for Gemini CLI. Complete sign-in in your browser, then click Verify.",
        }
    except Exception as exc:
        return {"ok": False, "error": f"Failed to launch Gemini CLI sign-in: {exc}"}


_BENIGN_STDERR_PREFIXES = (
    "Warning: 256-color",
    "Ripgrep is not available",
)


def _clean_cli_stderr(raw: str) -> str:
    """Strip benign CLI startup warning lines so real errors surface cleanly."""
    lines = [
        line for line in (raw or "").splitlines()
        if not line.strip().startswith(_BENIGN_STDERR_PREFIXES)
    ]
    return "\n".join(lines).strip()


def complete_with_gemini_cli(
    prompt: str,
    *,
    model: str = "",
    workspace: str | Path | None = None,
    timeout: float = 180.0,
) -> tuple[bool, str, str]:
    """Run a single headless prompt through the official Google Gemini CLI."""
    cmd = find_gemini_cli()
    if not cmd:
        return False, "", "Official Google Gemini CLI (`gemini`) is not installed. Run: npm install -g @google/gemini-cli"

    full_cmd = list(cmd)
    if model and not model.startswith(("antigravity/", "nous/", "custom-openai/")):
        clean_model = model.split("/", 1)[-1]
        full_cmd.extend(["-m", clean_model])

    # Pipe large prompts (>4KB UTF-8) via stdin instead of -p <huge_prompt> to avoid
    # Windows .cmd 8KB / CreateProcess 32KB ARG_MAX overflow.
    use_stdin = len((prompt or "").encode("utf-8")) > _PROMPT_ARG_MAX_BYTES
    if use_stdin:
        full_cmd.extend(["--skip-trust", "--output-format", "json"])
    else:
        full_cmd.extend(["--skip-trust", "-p", prompt, "--output-format", "json"])

    env = dict(os.environ)
    # Explicitly strip API keys so Gemini CLI uses the signed-in Google OAuth subscription
    env.pop("GEMINI_API_KEY", None)
    env.pop("GOOGLE_API_KEY", None)
    env["GEMINI_CLI_TRUST_WORKSPACE"] = "true"

    run_kwargs: dict[str, Any] = {
        "cwd": str(workspace) if workspace else None,
        "env": env,
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
        "check": False,
    }
    if use_stdin:
        run_kwargs["input"] = prompt
    else:
        run_kwargs["stdin"] = subprocess.DEVNULL

    try:
        proc = subprocess.run(full_cmd, **run_kwargs)
    except subprocess.TimeoutExpired:
        return False, "", f"Gemini CLI timed out after {int(timeout)}s"
    except Exception as exc:
        return False, "", f"Gemini CLI invocation failed: {exc}"

    raw_out = (proc.stdout or "").strip()
    raw_err = _clean_cli_stderr(proc.stderr or "")
    if proc.returncode != 0 and not raw_out:
        return False, "", raw_err or f"Gemini CLI exited with code {proc.returncode}"

    # Parse JSON output if returned by --output-format json
    if raw_out.startswith("{"):
        try:
            payload = json.loads(raw_out)
            text = (
                payload.get("response")
                or payload.get("text")
                or payload.get("content")
                or ""
            )
            if isinstance(text, str) and text.strip():
                return True, text.strip(), ""
        except json.JSONDecodeError:
            pass

    if raw_out:
        return True, raw_out, ""
    return False, "", raw_err or "Gemini CLI returned empty output"


def run_local_gemini_task(
    *,
    session_id: str,
    goal: str,
    project_path: str | Path,
    model: str = "",
    max_iterations: int = 2,
    dry_run: bool = False,
    generate_fn: Callable[[str, str, Path], tuple[bool, str, str]] | None = None,
    memory_bank: MemoryBank | None = None,
) -> dict[str, Any]:
    """Full local Tasks pipeline: Index Assets -> Gemini CLI Plan -> Local Execute -> LoopAgent Verify."""
    root = Path(project_path)
    root.mkdir(parents=True, exist_ok=True)
    bank = memory_bank or get_memory_bank()

    manifest = index_project_assets(root, probe=False)
    mem_ctx = bank.compile_context_block(session_id=session_id, namespace=root.name or "global", query=goal)

    gen = generate_fn or (lambda p, m, w: complete_with_gemini_cli(p, model=m, workspace=w))
    loop = LoopAgent(memory_bank=bank, max_iterations=max_iterations)

    last_written: list[str] = []

    def _step_generator(step_goal: str, iteration: int, feedback: list[str]) -> dict[str, Any]:
        nonlocal last_written
        sections = [
            BLUEPRINT_SYSTEM_PROMPT,
            f"## Local Project Directory\n{root}",
            f"## Task Goal\n{step_goal}",
        ]
        if mem_ctx:
            sections.append(f"## Memory Context\n{mem_ctx}")
        if manifest.get("status") == "success":
            sections.append(
                "## Indexed Local Assets\n```json\n"
                + json.dumps(manifest["data"].get("counts", {}), indent=2)
                + "\n```"
            )
        if feedback:
            sections.append(
                f"## Verification Feedback from Iteration {iteration - 1}\n"
                + "\n".join(f"- {item}" for item in feedback)
            )
        prompt = "\n\n".join(sections)
        ok, text, err = gen(prompt, model, root)
        if not ok:
            return {"ok": False, "error": err, "written_files": []}

        bp = parse_gemini_blueprint(text)
        written: list[str] = []
        if not dry_run:
            # Validate all targets strictly inside root before writing any file.
            validated: list[tuple[str, Path, str]] = []
            rejected: list[str] = []
            for f in bp["files"]:
                rel = str(f.get("path") or "")
                try:
                    dst = _safe_blueprint_target(root, rel)
                    validated.append((rel, dst, str(f.get("content") or "")))
                except ValueError as exc:
                    rejected.append(str(exc))
            if rejected:
                last_written = []
                return {
                    "ok": False,
                    "error": "; ".join(rejected),
                    "written_files": [],
                    "rejected_paths": rejected,
                }
            for rel, dst, content in validated:
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(content, encoding="utf-8")
                written.append(rel)
        last_written = written
        return {
            "ok": True,
            "raw_response": text[:4000],
            "parsed_counts": {k: len(v) for k, v in bp.items()},
            "written_files": written,
            "dry_run": dry_run,
        }

    def _step_verifier(gen_res: dict[str, Any]) -> dict[str, Any]:
        if not gen_res.get("ok"):
            return {"status": "error", "passed": False, "issues": [str(gen_res.get("error") or "Generation failed")]}
        if dry_run:
            return {"status": "success", "passed": True, "issues": [], "checked": []}
        return verify_outputs(root, expected_files=last_written)

    return loop.run(
        session_id=session_id,
        goal=goal,
        target_dir=root,
        generator_fn=_step_generator,
        verifier_fn=_step_verifier,
    )


def _extract_stats_from_payload(payload: dict) -> dict[str, Any]:
    stats = payload.get("stats") if isinstance(payload, dict) else None
    if not isinstance(stats, dict):
        return {"input_tokens": 0, "output_tokens": 0, "cached_tokens": 0, "total_tokens": 0, "latency_ms": 0, "models": {}}
    in_tok = int(stats.get("input_tokens") or stats.get("prompt_tokens") or 0)
    out_tok = int(stats.get("output_tokens") or stats.get("candidates_tokens") or stats.get("completion_tokens") or 0)
    cached_tok = int(stats.get("cached_tokens") or stats.get("cached") or 0)
    total_tok = int(stats.get("total_tokens") or (in_tok + out_tok))
    lat_ms = int(stats.get("duration_ms") or stats.get("latency_ms") or 0)
    models = stats.get("models") if isinstance(stats.get("models"), dict) else {}
    if models and not total_tok:
        for mv in models.values():
            if isinstance(mv, dict):
                toks = mv.get("tokens") if isinstance(mv.get("tokens"), dict) else mv
                in_tok += int(toks.get("prompt") or toks.get("input") or toks.get("input_tokens") or 0)
                out_tok += int(toks.get("candidates") or toks.get("output") or toks.get("output_tokens") or 0)
                cached_tok += int(toks.get("cached") or toks.get("cached_tokens") or 0)
        total_tok = in_tok + out_tok
    return {"input_tokens": in_tok, "output_tokens": out_tok, "cached_tokens": cached_tok, "total_tokens": total_tok, "latency_ms": lat_ms, "models": models}


def complete_with_gemini_cli_detailed(prompt: str, *, model: str = "", workspace: str | Path | None = None, resume_session_id: str = "", timeout: float = 180.0) -> tuple[bool, str, str, dict[str, Any]]:
    cmd = find_gemini_cli()
    if not cmd:
        return False, "", "Official Google Gemini CLI (`gemini`) is not installed.", {}
    full_cmd = list(cmd)
    clean_model = ""
    if model and not model.startswith(("antigravity/", "nous/", "custom-openai/", "gemini-desktop/")):
        clean_model = model.split("/", 1)[1] if model.startswith("gemini-cli/") else model
        if clean_model:
            full_cmd.extend(["-m", clean_model])
    if resume_session_id:
        full_cmd.extend(["--resume", str(resume_session_id)])
    use_stdin = len(prompt.encode("utf-8", errors="replace")) > _PROMPT_ARG_MAX_BYTES
    if use_stdin:
        full_cmd.extend(["--yolo", "-p", "Follow the prompt provided on standard input.", "--output-format", "json"])
    else:
        full_cmd.extend(["--yolo", "-p", prompt, "--output-format", "json"])
    env = dict(os.environ)
    env.pop("GEMINI_API_KEY", None)
    env.pop("GOOGLE_API_KEY", None)
    env["GEMINI_CLI_TRUST_WORKSPACE"] = "true"
    kw: dict[str, Any] = {"cwd": str(workspace) if workspace else None, "env": env, "capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace", "timeout": timeout, "check": False}
    if os.name == "nt":
        kw["creationflags"] = 0x08000000
    if use_stdin:
        kw["input"] = prompt
    else:
        kw["stdin"] = subprocess.DEVNULL
    try:
        proc = subprocess.run(full_cmd, **kw)
    except subprocess.TimeoutExpired:
        return False, "", f"Gemini CLI timed out after {int(timeout)}s", {}
    except Exception as exc:
        return False, "", f"Gemini CLI invocation failed: {exc}", {}
    raw_out = (proc.stdout or "").strip()
    raw_err = _clean_cli_stderr(proc.stderr or "")
    if proc.returncode != 0 and not raw_out:
        return False, "", raw_err or f"Gemini CLI exited with code {proc.returncode}", {}
    if raw_out.startswith("{"):
        try:
            payload = json.loads(raw_out)
            text = payload.get("response") or payload.get("text") or payload.get("content") or ""
            st = _extract_stats_from_payload(payload)
            st["model"] = clean_model or "gemini-2.5-pro"
            if isinstance(text, str) and text.strip():
                return True, text.strip(), "", st
        except json.JSONDecodeError:
            pass
    if raw_out:
        return True, raw_out, "", {"input_tokens": max(1, len(prompt)//4), "output_tokens": max(1, len(raw_out)//4), "cached_tokens": 0, "total_tokens": max(1, (len(prompt)+len(raw_out))//4), "model": clean_model or "gemini-2.5-pro"}
    return False, "", raw_err or "Gemini CLI returned empty output", {}


def _kill_tree(proc: subprocess.Popen) -> None:
    """Stop a CLI run and its children (npx starts several on Windows)."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                       creationflags=0x08000000, check=False)
    else:
        proc.kill()


def stream_with_gemini_cli(prompt: str, *, model: str = "", workspace: str | Path | None = None, resume_session_id: str = "", timeout: float = 180.0, on_event: Callable[[dict[str, Any]], None] | None = None, approve_all: bool = True) -> tuple[bool, str, str, dict[str, Any]]:
    """Stream headless Gemini CLI via --output-format stream-json (JSONL events per geminicli.com)."""
    cmd = find_gemini_cli()
    if not cmd:
        return False, "", "Official Google Gemini CLI (`gemini`) is not installed.", {}
    full_cmd = list(cmd)
    clean_model = ""
    if model and not model.startswith(("antigravity/", "nous/", "custom-openai/", "gemini-desktop/")):
        clean_model = model.split("/", 1)[1] if model.startswith("gemini-cli/") else model
        if clean_model:
            full_cmd.extend(["-m", clean_model])
    if resume_session_id:
        full_cmd.extend(["--resume", str(resume_session_id)])
    use_stdin = len(prompt.encode("utf-8", errors="replace")) > _PROMPT_ARG_MAX_BYTES
    if approve_all:
        full_cmd.append("--yolo")  # otherwise headless runs refuse tools that need approval
    prompt_arg = "Follow the prompt provided on standard input." if use_stdin else prompt
    full_cmd.extend(["-p", prompt_arg, "--output-format", "stream-json"])
    env = dict(os.environ)
    env.pop("GEMINI_API_KEY", None)
    env.pop("GOOGLE_API_KEY", None)
    env["GEMINI_CLI_TRUST_WORKSPACE"] = "true"
    kw: dict[str, Any] = {"cwd": str(workspace) if workspace else None, "env": env, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "text": True, "encoding": "utf-8", "errors": "replace", "bufsize": 1}
    if os.name == "nt":
        kw["creationflags"] = 0x08000000
    if use_stdin:
        kw["stdin"] = subprocess.PIPE
    else:
        kw["stdin"] = subprocess.DEVNULL
    chunks: list[str] = []
    stats: dict[str, Any] = {"input_tokens": 0, "output_tokens": 0, "cached_tokens": 0, "total_tokens": 0, "model": clean_model or "gemini-2.5-pro", "session_id": ""}
    try:
        proc = subprocess.Popen(full_cmd, **kw)
        watchdog = threading.Timer(timeout, _kill_tree, args=(proc,))
        watchdog.daemon = True
        watchdog.start()
        if use_stdin and proc.stdin:
            proc.stdin.write(prompt)
            proc.stdin.close()
        assert proc.stdout is not None
        for line in proc.stdout:
            s = line.strip()
            if not s:
                continue
            if s.startswith("{"):
                try:
                    ev = json.loads(s)
                except json.JSONDecodeError:
                    continue
                etype = str(ev.get("type") or ev.get("event") or "").lower()
                if etype == "init":
                    stats["session_id"] = str(ev.get("session_id") or ev.get("sessionId") or "")
                    if ev.get("model"):
                        stats["model"] = str(ev["model"])
                elif etype == "message":
                    role = str(ev.get("role") or "").lower()
                    txt = str(ev.get("content") or ev.get("delta") or ev.get("text") or "")
                    if txt and role in ("", "assistant", "model"):
                        chunks.append(txt)
                        if on_event:
                            on_event({"type": "delta", "text": txt})
                elif etype in ("tool_use", "tool_result") and on_event:
                    on_event({"type": etype, "data": ev})
                elif etype == "result":
                    st = _extract_stats_from_payload(ev)
                    for k, v in st.items():
                        if v:
                            stats[k] = v
                    if isinstance(ev.get("response"), str) and ev["response"].strip() and not chunks:
                        chunks.append(ev["response"].strip())
                elif etype == "error" and on_event:
                    on_event({"type": "error", "error": str(ev.get("message") or ev.get("error") or ev)})
            else:
                chunks.append(s)
                if on_event:
                    on_event({"type": "delta", "text": s})
        proc.wait(timeout=timeout)
        full_text = "".join(chunks).strip()
        if not stats.get("total_tokens") and full_text:
            stats["input_tokens"] = max(1, len(prompt) // 4)
            stats["output_tokens"] = max(1, len(full_text) // 4)
            stats["total_tokens"] = stats["input_tokens"] + stats["output_tokens"]
        if full_text:
            return True, full_text, "", stats
        err = _clean_cli_stderr((proc.stderr.read() if proc.stderr else "") or "")
        return False, "", err or f"Gemini CLI exited with code {proc.returncode}", stats
    except Exception as exc:
        return False, "", f"Gemini CLI stream error: {exc}", stats


def read_gemini_cli_local_usage(since_ts: float = 0.0) -> dict[str, Any]:
    """Scan ~/.gemini/tmp/*/chats/*.json and logs.json for standalone Gemini CLI usage."""
    tmp_root = Path.home() / ".gemini" / "tmp"
    turns = 0
    in_tok = 0
    out_tok = 0
    per_model: dict[str, dict[str, int]] = {}
    if not tmp_root.is_dir():
        return {"turns": 0, "input_tokens": 0, "output_tokens": 0, "per_model": per_model}
    for chat_file in tmp_root.rglob("*.json"):
        try:
            st = chat_file.stat()
            if since_ts and st.st_mtime < since_ts:
                continue
            if chat_file.name == "logs.json":
                items = json.loads(chat_file.read_text(encoding="utf-8", errors="replace"))
                if isinstance(items, list):
                    for it in items:
                        if isinstance(it, dict) and str(it.get("type") or "").lower() in ("user", "prompt"):
                            turns += 1
                continue
            if "chats" in chat_file.parts:
                data = json.loads(chat_file.read_text(encoding="utf-8", errors="replace"))
                msgs = data.get("messages") if isinstance(data, dict) else (data if isinstance(data, list) else [])
                if isinstance(msgs, list):
                    for m in msgs:
                        if not isinstance(m, dict):
                            continue
                        if str(m.get("type") or m.get("role") or "").lower() in ("gemini", "assistant", "model"):
                            turns += 1
                            toks = m.get("tokens") if isinstance(m.get("tokens"), dict) else {}
                            pt = int(toks.get("input") or toks.get("prompt") or 0)
                            ct = int(toks.get("output") or toks.get("candidates") or len(str(m.get("content") or "")) // 4)
                            in_tok += pt
                            out_tok += ct
                            mdl = "gemini-cli/" + str(m.get("model") or "gemini-2.5-pro")
                            pm = per_model.setdefault(mdl, {"turns": 0, "tokens": 0})
                            pm["turns"] += 1
                            pm["tokens"] += pt + ct
        except Exception:
            continue
    return {"turns": turns, "input_tokens": in_tok, "output_tokens": out_tok, "per_model": per_model}
