"""Orion CLI Backend Engine (stdlib only).

Integrates the local Antigravity CLI agent runtime directly as Orion's primary
autonomous backend alongside Gemini models:

  * Binary & auth discovery across Linux VM, Termux/Android, macOS, and Windows.
  * Live model discovery parsed cleanly from non-TTY stdout.
  * Streaming headless agent execution (`--output-format stream-json`).
  * Full NDJSON event translation into Orion's SSE event stream
    (engine, phase, delta, thinking, tool, tool_result, usage, metrics, artifact, done).
  * Persistent multi-turn CLI conversation resumption via SQLite `cli_conv_id`.
  * Instant process tree cancellation via `stop_orion_cli_proc(cid)` and `stop_all_procs()`.
"""
from __future__ import annotations

import json
import os
import queue
import re
import shutil
import signal
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from agy_input import STREAM_INPUT_FLAGS, stdin_message

# External OS CLI binary & auth folder names (required by the installed host binary).
_EXT_CLI_BIN = "agy"
_EXT_CLI_DATA_SUBDIR = "antigravity-cli"
_EXT_CLI_TOKEN_FILE = "antigravity-oauth-token"

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\r")
_MODEL_EFFORT_SUFFIX_RE = re.compile(r"-(low|medium|high|xhigh)$", re.I)

# Windows .cmd wrapper limit is 8KB (CreateProcess is 32KB); pipe prompts > 4KB via stdin.
_PROMPT_ARG_MAX_BYTES = 4096
_DEFAULT_AGENT_TIMEOUT_SEC = 600
_CONTEXT_FILE_MAX_BYTES = 12_000

EFFORT_TO_CLI = {
    "Low": "low",
    "Medium": "medium",
    "High": "high",
    "Extra High": "xhigh",
}

ORION_CLI_MODEL_PREFIXES = (
    "gemini-4-",
    "gemini-3.",
    "gemini-pro-orchestrator",
    "claude-opus-",
    "claude-sonnet-",
    "gpt-oss-",
)

ORION_CLI_PREFERRED_MODELS = (
    "gemini-4-carbon-high",
    "gemini-4-carbon-medium",
    "gemini-4-hydrogen-high",
    "gemini-4-neon-high",
    "gemini-4-argon-high",
    "claude-sonnet-5-5-high",
    "claude-opus-5-5-high",
    "gemini-3.8-flash-high",
    "gpt-oss-120b-medium",
)

ORION_CLI_MODEL_DISPLAY_NAMES: dict[str, str] = {
    "gemini-4-carbon-high": "Gemini 4 Carbon (High)",
    "gemini-4-carbon-medium": "Gemini 4 Carbon (Medium)",
    "gemini-4-hydrogen-high": "Gemini 4 Hydrogen (High)",
    "gemini-4-neon-high": "Gemini 4 Neon (High)",
    "gemini-4-argon-high": "Gemini 4 Argon (High)",
    "claude-sonnet-5-5-high": "Claude Sonnet 5.5 (High)",
    "claude-opus-5-5-high": "Claude Opus 5.5 (High)",
    "gemini-3.8-flash-high": "Gemini 3.8 Flash (High)",
    "gpt-oss-120b-medium": "GPT-OSS 120B (Medium)",
}

ORION_CLI_TOOL_PHASE = {
    "view_file": "researching",
    "read_file": "researching",
    "list_dir": "researching",
    "grep_search": "researching",
    "find_by_name": "researching",
    "search_web": "researching",
    "read_url_content": "researching",
    "read_browser_page": "researching",
    "read_resource": "researching",
    "list_resources": "researching",
    "search_marketplace": "researching",
    "list_plugin_accounts": "researching",
    "write_to_file": "building",
    "write_file": "building",
    "replace_file_content": "building",
    "multi_replace_file_content": "building",
    "edit_file": "building",
    "sed_file": "building",
    "notebook_edit": "building",
    "run_command": "running",
    "command_status": "running",
    "send_command_input": "running",
    "manage_task": "running",
    "notebook_execution": "running",
    "invoke_subagent": "forking",
    "define_subagent": "forking",
    "manage_subagents": "forking",
    "send_message": "forking",
    "run_workflow": "forking",
    "swarm": "forking",
    "post_message": "forking",
    "read_board": "forking",
    "swarm_wait": "pausing",
    "ask_question": "pausing",
    "ask_permission": "pausing",
    "ask_custom_permission": "pausing",
    "schedule": "planning",
    "update_focus": "planning",
    "update_steps": "planning",
    "exit_plan_mode": "planning",
    "generate_image": "designing",
    "browser_subagent": "researching",
    "open_browser_url": "researching",
    "capture_browser_screenshot": "researching",
}

ORION_CLI_WRITE_TOOLS = {
    "write_to_file",
    "write_file",
    "replace_file_content",
    "multi_replace_file_content",
    "edit_file",
    "sed_file",
}

_status_lock = threading.Lock()
_models_fetch_lock = threading.Lock()
_status_cache: dict[str, Any] = {"at": 0.0, "data": None}
_models_cache: dict[str, Any] = {"at": 0.0, "models": []}
_MODELS_DISK_CACHE = Path(__file__).resolve().parent.parent / "data" / "cli_models_cache.json"
_MODELS_CACHE_TTL = 86400.0  # 24h — prevents repeated CLI spawns from opening new ephemeral ports

_procs_lock = threading.Lock()
_active_procs: dict[str, subprocess.Popen[str]] = {}


def _strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text or "")


def _model_encodes_effort(model: str) -> bool:
    """True if the model ID already encodes an effort suffix (-low/-medium/-high/-xhigh)."""
    return bool(_MODEL_EFFORT_SUFFIX_RE.search((model or "").strip()))


def _read_utf8_prefix(path: Path, max_bytes: int = _CONTEXT_FILE_MAX_BYTES) -> str:
    """Read up to `max_bytes` from `path` without splitting a multi-byte UTF-8 codepoint."""
    with path.open("rb") as fh:
        raw = fh.read(max_bytes)
    if len(raw) == max_bytes and raw:
        cut = len(raw)
        # Walk back over up to 3 trailing UTF-8 continuation bytes (10xxxxxx).
        i = cut - 1
        while i >= max(0, cut - 4) and (raw[i] & 0xC0) == 0x80:
            i -= 1
        if i >= 0:
            lead = raw[i]
            if lead < 0x80:
                expected = 1
            elif (lead & 0xE0) == 0xC0:
                expected = 2
            elif (lead & 0xF0) == 0xE0:
                expected = 3
            elif (lead & 0xF8) == 0xF0:
                expected = 4
            else:
                expected = 1
            if cut - i < expected:
                raw = raw[:i]
    return raw.decode("utf-8", "replace")


def find_orion_cli_binary() -> str:
    """Locate the Orion CLI backend executable on this host."""
    env_bin = (os.environ.get("ORION_CLI_BIN") or "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin

    found = shutil.which(_EXT_CLI_BIN)
    if found:
        return found

    home = Path.home()
    candidates = [
        home / ".local" / "bin" / _EXT_CLI_BIN,
        home / ".gemini" / _EXT_CLI_DATA_SUBDIR / "bin" / _EXT_CLI_BIN,
        Path("/data/data/com.termux/files/usr/bin") / _EXT_CLI_BIN,
        Path("/data/data/com.termux/files/home/.local/bin") / _EXT_CLI_BIN,
        Path("/usr/local/bin") / _EXT_CLI_BIN,
        Path("/usr/bin") / _EXT_CLI_BIN,
    ]
    if os.name == "nt":
        candidates.append(home / ".local" / "bin" / f"{_EXT_CLI_BIN}.exe")
        # where the official Antigravity CLI installer puts it on Windows
        local_app = os.environ.get("LOCALAPPDATA") or str(home / "AppData" / "Local")
        candidates.append(Path(local_app) / _EXT_CLI_BIN / "bin" / f"{_EXT_CLI_BIN}.exe")
    for cand in candidates:
        try:
            if cand.is_file():
                return str(cand)
        except OSError:
            continue
    return ""


def _cli_data_dir() -> Path:
    custom = (os.environ.get("ORION_CLI_DATA_DIR") or "").strip()
    if custom:
        return Path(custom).expanduser()
    return Path.home() / ".gemini" / _EXT_CLI_DATA_SUBDIR


def has_cli_oauth_token() -> bool:
    """Fast local check for CLI OAuth token file or verified cached CLI models (Windows keyring-safe)."""
    tok = _cli_data_dir() / _EXT_CLI_TOKEN_FILE
    try:
        if tok.is_file() and tok.stat().st_size > 0:
            return True
    except OSError:
        pass
    # On Windows/macOS, `agy` stores credentials in the OS keyring/Credential Manager
    # rather than a flat OAuth file; a populated live models cache confirms auth.
    with _status_lock:
        if _models_cache["models"]:
            return True
    try:
        _at, disk_models = _load_models_disk_cache()
        if disk_models:
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


def reset_cli_caches(*, clear_oauth_token: bool = False) -> dict[str, Any]:
    """Flush cached CLI auth status, model lists, and optionally the CLI OAuth token."""
    with _status_lock:
        _status_cache["at"] = 0.0
        _status_cache["data"] = None
    with _models_fetch_lock:
        _models_cache["at"] = 0.0
        _models_cache["models"] = []
    removed: list[str] = []
    try:
        if _MODELS_DISK_CACHE.is_file():
            _MODELS_DISK_CACHE.unlink()
            removed.append(str(_MODELS_DISK_CACHE))
    except OSError:
        pass
    if clear_oauth_token:
        tok = _cli_data_dir() / _EXT_CLI_TOKEN_FILE
        try:
            if tok.is_file():
                tok.unlink()
                removed.append(str(tok))
        except OSError:
            pass
    return {"ok": True, "removed": removed}


def _read_cli_settings() -> dict[str, Any]:
    p = _cli_data_dir() / "settings.json"
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _cli_env() -> dict[str, str]:
    env = dict(os.environ)
    extra_dirs = [
        str(Path.home() / ".local" / "bin"),
        "/data/data/com.termux/files/usr/bin",
        "/usr/local/bin",
    ]
    cur_path = env.get("PATH", "")
    parts = cur_path.split(os.pathsep) if cur_path else []
    for d in extra_dirs:
        if d not in parts and Path(d).is_dir():
            parts.insert(0, d)
    env["PATH"] = os.pathsep.join(parts)
    env.setdefault("NO_COLOR", "1")
    env.setdefault("TERM", "dumb")
    return env


def parse_cli_models_output(raw_text: str) -> list[dict[str, Any]]:
    """Parse CLI `models` stdout lines (`<id>\\t<Display Name>` or `<id>  <Display Name>`)."""
    models: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw_line in (raw_text or "").splitlines():
        line = _strip_ansi(raw_line).strip()
        if not line:
            continue
        low = line.lower()
        if (
            low.startswith("fetching ")
            or low.startswith("error:")
            or low.startswith("warning:")
            or low.startswith("i11")
            or "initialized android local timezone" in low
            or "available models" in low
        ):
            continue
        if "\t" in line:
            mid, label = line.split("\t", 1)
        else:
            m = re.match(r"^([a-zA-Z0-9._-]+)\s{2,}(.+)$", line)
            if not m:
                continue
            mid, label = m.group(1), m.group(2)
        mid = mid.strip()
        label = label.strip()
        if not mid or mid in seen or " " in mid:
            continue
        if not re.match(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{2,}$", mid):
            continue
        seen.add(mid)
        display_label = ORION_CLI_MODEL_DISPLAY_NAMES.get(mid) if (not label or label == mid) else label
        models.append({
            "id": mid,
            "name": f"{display_label or mid} (Orion CLI)",
            "display_name": display_label or mid,
            "provider": "orion-cli",
            "engine": "orion_cli",
        })
    return models


def _fallback_preferred_models() -> list[dict[str, Any]]:
    return [
        {
            "id": mid,
            "name": f"{ORION_CLI_MODEL_DISPLAY_NAMES.get(mid, mid)} (Orion CLI)",
            "display_name": ORION_CLI_MODEL_DISPLAY_NAMES.get(mid, mid),
            "provider": "orion-cli",
            "engine": "orion_cli",
        }
        for mid in ORION_CLI_PREFERRED_MODELS
    ]


def _load_models_disk_cache() -> tuple[float, list[dict[str, Any]]]:
    try:
        if _MODELS_DISK_CACHE.is_file():
            raw = json.loads(_MODELS_DISK_CACHE.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("models"), list) and raw["models"]:
                return float(raw.get("at") or 0.0), [dict(m) for m in raw["models"] if isinstance(m, dict)]
    except Exception:  # noqa: BLE001
        pass
    return 0.0, []


def _save_models_disk_cache(models: list[dict[str, Any]], ts: float) -> None:
    try:
        _MODELS_DISK_CACHE.parent.mkdir(parents=True, exist_ok=True)
        _MODELS_DISK_CACHE.write_text(
            json.dumps({"at": ts, "models": models}, indent=2),
            encoding="utf-8",
        )
    except Exception:  # noqa: BLE001
        pass


def list_orion_cli_models(
    force_refresh: bool = False,
    timeout: float = 15.0,
    allow_spawn: bool = True,
) -> list[dict[str, Any]]:
    """Return Orion CLI models with persistent disk cache so background checks
    never spawn new CLI subprocesses (which open ephemeral local ports)."""
    now_ts = time.time()
    with _status_lock:
        if not force_refresh and _models_cache["models"] and (now_ts - _models_cache["at"]) < _MODELS_CACHE_TTL:
            return [dict(m) for m in _models_cache["models"]]

    if not force_refresh:
        disk_at, disk_models = _load_models_disk_cache()
        if disk_models and (now_ts - disk_at) < _MODELS_CACHE_TTL:
            with _status_lock:
                _models_cache["models"] = disk_models
                _models_cache["at"] = disk_at
            return [dict(m) for m in disk_models]

    if not allow_spawn and not force_refresh:
        with _status_lock:
            if _models_cache["models"]:
                return [dict(m) for m in _models_cache["models"]]
        return _fallback_preferred_models() if has_cli_oauth_token() else []

    cli_bin = find_orion_cli_binary()
    if not cli_bin:
        return []

    with _models_fetch_lock:
        # Re-check cache after acquiring lock so concurrent callers don't spawn duplicates
        now_ts = time.time()
        with _status_lock:
            if not force_refresh and _models_cache["models"] and (now_ts - _models_cache["at"]) < _MODELS_CACHE_TTL:
                return [dict(m) for m in _models_cache["models"]]
        try:
            proc = subprocess.run(
                [cli_bin, "models"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                env=_cli_env(),
            )
            parsed = parse_cli_models_output(proc.stdout or "")
            if not parsed and proc.stderr:
                parsed = parse_cli_models_output(proc.stderr)
            if parsed:
                ts = time.time()
                with _status_lock:
                    _models_cache["models"] = parsed
                    _models_cache["at"] = ts
                _save_models_disk_cache(parsed, ts)
                return [dict(m) for m in parsed]
        except Exception:  # noqa: BLE001
            pass

    with _status_lock:
        if _models_cache["models"]:
            return [dict(m) for m in _models_cache["models"]]
    return _fallback_preferred_models() if has_cli_oauth_token() else []


def orion_cli_status(live: bool = False) -> dict[str, Any]:
    """Return Orion CLI availability, auth state, binary path, and model count."""
    now_ts = time.time()
    with _status_lock:
        cached = _status_cache.get("data")
        if not live and cached is not None and (now_ts - _status_cache["at"]) < 600.0:
            return dict(cached)

    cli_bin = find_orion_cli_binary()
    if not cli_bin:
        info = {
            "status": "unavailable",
            "service": "orion-cli",
            "available": False,
            "authenticated": False,
            "mode": "orion_cli",
            "binary": "",
            "models_count": 0,
            "default_model": "",
            "detail": "Orion CLI backend binary not found in PATH or ~/.local/bin",
        }
        with _status_lock:
            _status_cache["data"] = info
            _status_cache["at"] = time.time()
        return dict(info)

    token_present = has_cli_oauth_token()
    # Check persistent disk cache even when live=False; on Windows/macOS where auth lives
    # in OS Credential Manager rather than a flat file, allow one initial probe if cache is empty.
    models = list_orion_cli_models(force_refresh=live, allow_spawn=live)
    if not models and not live and not token_present and os.name == "nt":
        models = list_orion_cli_models(force_refresh=False, allow_spawn=True)
    authenticated = bool(models) or token_present
    settings = _read_cli_settings()
    default_model = pick_default_orion_cli_model(models)

    info = {
        "status": "ok" if authenticated else "auth_required",
        "service": "orion-cli",
        "available": True,
        "authenticated": authenticated,
        "mode": "orion_cli",
        "binary": cli_bin,
        "credential_store": "orion-cli",
        "models_count": len(models),
        "default_model": default_model,
        "configured_model": str(settings.get("model") or ""),
        "detail": (
            f"Orion CLI Main Agent ready · {len(models)} models"
            if authenticated
            else f"Orion CLI binary found ({cli_bin}) — sign in required"
        ),
    }
    with _status_lock:
        _status_cache["data"] = info
        _status_cache["at"] = time.time()
    return dict(info)


def pick_default_orion_cli_model(models: list[dict[str, Any]] | None = None) -> str:
    """Choose the best default Orion CLI model ID."""
    avail = models if models is not None else list_orion_cli_models(force_refresh=False)
    ids = [m["id"] for m in avail if isinstance(m, dict) and m.get("id")]
    if not ids:
        return ORION_CLI_PREFERRED_MODELS[0]
    for pref in ORION_CLI_PREFERRED_MODELS:
        if pref in ids:
            return pref
    return ids[0]


def is_orion_cli_model(model: str) -> bool:
    """True if `model` belongs to the Orion CLI catalog."""
    m = (model or "").strip()
    if not m:
        return False
    if m.startswith("gemini-direct/") or m.endswith(":free") or "/" in m:
        return False
    with _status_lock:
        if any(x.get("id") == m for x in _models_cache["models"]):
            return True
    low = m.lower()
    return any(low.startswith(pref) for pref in ORION_CLI_MODEL_PREFIXES)


def _kill_proc(proc: subprocess.Popen[str]) -> None:
    """Terminate a CLI subprocess and its entire process tree cleanly."""
    try:
        if proc.poll() is not None:
            return
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
            except Exception:  # noqa: BLE001
                proc.terminate()
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                proc.kill()
        else:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except OSError:
                proc.terminate()
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except OSError:
                    proc.kill()
    except Exception:  # noqa: BLE001
        pass


def stop_orion_cli_proc(cid: str) -> bool:
    """Terminate an active Orion CLI process for conversation `cid`."""
    with _procs_lock:
        proc = _active_procs.get(cid)
    if not proc:
        return False
    _kill_proc(proc)
    return True


def stop_all_procs() -> int:
    """Terminate ALL active Orion CLI subprocesses immediately."""
    with _procs_lock:
        procs = list(_active_procs.values())
    for proc in procs:
        _kill_proc(proc)
    return len(procs)


def _extract_file_path(params: dict[str, Any]) -> str:
    if not isinstance(params, dict):
        return ""
    for key in ("TargetFile", "AbsolutePath", "Path", "path", "file_path", "filename"):
        val = params.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _build_prompt_with_context(
    message: str,
    workspace: Path,
    context_files: list[str] | None = None,
    profile_hint: str = "",
    has_existing_session: bool = False,
) -> str:
    """Attach optional @context files cleanly without breaking leading slash commands.

    Skips re-injecting @context files and profile hints on resumed sessions
    (`has_existing_session=True`) so 60KB of file contents are not duplicated
    on every follow-up turn.
    """
    msg = (message or "").strip()
    extra_blocks: list[str] = []

    if context_files and not has_existing_session:
        root = workspace.resolve()
        for rel in context_files[:5]:
            try:
                p = (root / str(rel).strip()).resolve()
                if p.is_relative_to(root) and p.is_file():
                    txt = _read_utf8_prefix(p, _CONTEXT_FILE_MAX_BYTES)
                    extra_blocks.append(f"### @{p.relative_to(root).as_posix()}\n```\n{txt}\n```")
            except Exception:  # noqa: BLE001
                continue

    effective_hint = profile_hint.strip() if (profile_hint and not has_existing_session) else ""
    if not extra_blocks and not effective_hint:
        return msg

    if msg.startswith("/"):
        suffix: list[str] = []
        if effective_hint:
            suffix.append(effective_hint)
        if extra_blocks:
            suffix.append("[Attached Workspace Files]\n\n" + "\n\n".join(extra_blocks))
        return msg + ("\n\n" + "\n\n".join(suffix) if suffix else "")

    parts: list[str] = []
    if effective_hint:
        parts.append(effective_hint)
    if extra_blocks:
        parts.append("[Attached Workspace Files]\n\n" + "\n\n".join(extra_blocks))
    parts.append(msg)
    return "\n\n".join(parts)


def run_orion_cli_agent(
    *,
    cid: str,
    message: str,
    model: str,
    workspace: Path,
    emit: Callable[[str, dict], None],
    preset: str = "review",
    effort: str = "High",
    profile: str = "pro",
    read_only: bool = False,
    context_files: list[str] | None = None,
    cli_conv_id: str | None = None,
    on_cli_conv_id: Callable[[str], None] | None = None,
    on_file_artifact: Callable[[str], None] | None = None,
    on_telemetry: Callable[[str, bool, float], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
    slash_command: str | None = None,
    timeout_sec: int = 0,
) -> dict[str, Any]:
    """Run the Orion CLI main agent for one turn and stream all events over SSE."""
    del preset  # Preserved in signature for caller compatibility; CLI permissions remain active.
    cli_bin = find_orion_cli_binary()
    if not cli_bin:
        return {
            "ok": False,
            "error": "Orion CLI backend binary is not installed or not in PATH.",
            "response": "",
            "reasoning": "",
            "cli_conv_id": cli_conv_id or "",
            "tools_run": 0,
            "tools_history": [],
            "turns": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "elapsed": 0.0,
            "stopped": False,
        }

    use_model = model if is_orion_cli_model(model) else pick_default_orion_cli_model()
    cli_effort = EFFORT_TO_CLI.get(effort, "high")
    effective_timeout = int(timeout_sec) if (timeout_sec and timeout_sec > 0) else _DEFAULT_AGENT_TIMEOUT_SEC

    profile_note = ""
    if profile == "research" or read_only:
        profile_note = "[Orion Profile: Research / Read-Only] Do not modify files or execute destructive commands."
    elif profile == "quick":
        profile_note = "[Orion Profile: Quick] Be concise and direct."

    full_prompt = _build_prompt_with_context(
        message,
        workspace,
        context_files=context_files,
        profile_hint=profile_note,
        has_existing_session=bool(cli_conv_id),
    )
    try:
        import studios   # in tools/, beside the server

        if direction := studios.first_direction(message, cid):   # a video or a design: Orion Alpha thinks before the agent's first step
            full_prompt += f"\n\n[Orion Alpha's direction]\n{direction}"
    except Exception:  # noqa: BLE001
        pass   # the agent still works without it

    cmd = [
        cli_bin,
        "--output-format", "stream-json",
        "--model", use_model,
    ]
    # Model IDs ending in -low/-medium/-high/-xhigh already encode effort;
    # passing --effort alongside them makes the CLI reject the invocation.
    if not _model_encodes_effort(use_model):
        cmd.extend(["--effort", cli_effort])
    cmd.extend(["--add-dir", str(workspace.resolve())])

    if cli_conv_id:
        cmd.extend(["--conversation", cli_conv_id])

    if read_only or profile == "research" or slash_command == "/plan":
        cmd.extend(["--mode", "plan"])
    # Rule #1: never pass --dangerously-skip-permissions. Turbo still asks the
    # user for confirmation; the CLI's normal permission prompt stays active.

    cmd.extend(["--print-timeout", f"{effective_timeout}s"])

    # Pipe large prompts (>4KB UTF-8) via stdin to prevent Windows ARG_MAX crashes.
    use_stdin_prompt = len(full_prompt.encode("utf-8")) > _PROMPT_ARG_MAX_BYTES
    if use_stdin_prompt:
        cmd.extend(STREAM_INPUT_FLAGS)
    else:
        cmd.append(f"--print={full_prompt}")

    started = time.time()
    started_mono = time.monotonic()
    emit("engine", {"engine": "orion_cli", "model": use_model, "resumed": bool(cli_conv_id)})
    emit("phase", {"phase": "thinking", "turn": 0})

    try:
        popen_kw: dict[str, Any] = {
            "cwd": str(workspace.resolve()),
            "stdin": subprocess.PIPE if use_stdin_prompt else subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
            "env": _cli_env(),
        }
        if os.name == "nt":
            popen_kw["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        else:
            popen_kw["start_new_session"] = True
        proc = subprocess.Popen(cmd, **popen_kw)
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "error": f"Failed to launch Orion CLI ({cli_bin}): {exc}",
            "response": "",
            "reasoning": "",
            "cli_conv_id": cli_conv_id or "",
            "tools_run": 0,
            "tools_history": [],
            "turns": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "elapsed": round(time.time() - started, 1),
            "stopped": False,
        }

    with _procs_lock:
        _active_procs[cid] = proc

    def _feed_stdin() -> None:
        if not proc.stdin:
            return
        try:
            proc.stdin.write(stdin_message(full_prompt))
            proc.stdin.flush()
        except Exception:  # noqa: BLE001
            pass
        finally:
            try:
                proc.stdin.close()
            except Exception:  # noqa: BLE001
                pass

    stdin_t: threading.Thread | None = None
    if use_stdin_prompt:
        stdin_t = threading.Thread(target=_feed_stdin, daemon=True)
        stdin_t.start()

    stderr_lines: list[str] = []

    def _drain_stderr() -> None:
        try:
            if proc.stderr:
                for ln in proc.stderr:
                    clean = _strip_ansi(ln).strip()
                    if clean and "Initialized Android local timezone" not in clean:
                        stderr_lines.append(clean)
                        if len(stderr_lines) > 40:
                            del stderr_lines[:10]
        except Exception:  # noqa: BLE001
            pass

    stderr_t = threading.Thread(target=_drain_stderr, daemon=True)
    stderr_t.start()

    # Non-blocking cross-platform stdout queue so cancellation and wall-clock timeout
    # are checked every 0.25s even during completely silent CLI waits (Windows & POSIX).
    line_q: queue.Queue[str | None] = queue.Queue()

    def _read_stdout() -> None:
        try:
            if proc.stdout:
                for raw_ln in proc.stdout:
                    line_q.put(raw_ln)
        except Exception:  # noqa: BLE001
            pass
        finally:
            line_q.put(None)

    stdout_t = threading.Thread(target=_read_stdout, daemon=True)
    stdout_t.start()

    resolved_cli_cid = cli_conv_id or ""
    accumulated_text: list[str] = []
    accumulated_reasoning: list[str] = []
    tools_history: list[str] = []
    tool_start_ts: dict[str, float] = {}
    tool_id_by_step: dict[int, str] = {}
    tool_name_by_id: dict[str, str] = {}
    unindexed_active_steps: list[int] = []
    tool_seq = 0
    last_event_mono = started_mono
    tools_run = 0
    num_turns = 1
    total_prompt = 0
    total_completion = 0
    phase_responding = False
    result_response = ""
    result_status = ""
    result_error = ""
    stopped = False
    timed_out = False
    deadline_mono = started_mono + effective_timeout

    try:
        while True:
            if is_cancelled and is_cancelled():
                stopped = True
                stop_orion_cli_proc(cid)
                break

            if time.monotonic() > deadline_mono:
                timed_out = True
                stop_orion_cli_proc(cid)
                result_error = f"Orion CLI timed out after {effective_timeout}s"
                break

            try:
                raw_line = line_q.get(timeout=0.25)
            except queue.Empty:
                if proc.poll() is not None and not stdout_t.is_alive() and line_q.empty():
                    break
                continue

            if raw_line is None:
                break

            now_mono = time.monotonic()
            line = raw_line.strip()
            if not line or not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue

            ev_type = str(ev.get("event") or "")

            if ev_type == "init":
                new_cid = str(ev.get("conversation_id") or "")
                if new_cid:
                    resolved_cli_cid = new_cid
                    if on_cli_conv_id:
                        try:
                            on_cli_conv_id(new_cid)
                        except Exception:  # noqa: BLE001
                            pass
                init_obj = ev.get("init") or {}
                emit("engine", {
                    "engine": "orion_cli",
                    "cli_conversation_id": resolved_cli_cid,
                    "model": init_obj.get("model") or use_model,
                    "permission_mode": init_obj.get("permission_mode") or "",
                })
                last_event_mono = now_mono
                continue

            if ev_type == "step_update":
                su = ev.get("step_update") or {}
                if not isinstance(su, dict):
                    continue
                if su.get("conversation_id") and not resolved_cli_cid:
                    resolved_cli_cid = str(su["conversation_id"])
                    if on_cli_conv_id:
                        try:
                            on_cli_conv_id(resolved_cli_cid)
                        except Exception:  # noqa: BLE001
                            pass

                raw_step_idx = su.get("step_index")
                has_step_idx = raw_step_idx is not None
                state = str(su.get("state") or "").upper()
                step_type = str(su.get("step_type") or "").lower()

                if step_type in ("agent_response", "assistant_response", "response"):
                    thought_delta = su.get("thinking_delta") or su.get("thought_delta") or su.get("reasoning_delta") or ""
                    if thought_delta:
                        accumulated_reasoning.append(str(thought_delta))
                        emit("thinking", {"text": str(thought_delta)})
                    text_delta = su.get("text_delta") or ""
                    if text_delta:
                        if not phase_responding:
                            phase_responding = True
                            emit("phase", {"phase": "responding"})
                        accumulated_text.append(str(text_delta))
                        emit("delta", {"text": str(text_delta)})
                    usage = su.get("usage")
                    if isinstance(usage, dict) and state == "DONE":
                        pt = int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
                        ct = int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
                        if pt or ct:
                            total_prompt += pt
                            total_completion += ct
                            emit("usage", {
                                "prompt_tokens": pt,
                                "completion_tokens": ct,
                                "thinking_tokens": int(usage.get("thinking_tokens") or 0),
                                "cache_read_tokens": int(usage.get("cache_read_tokens") or 0),
                                "total_prompt": total_prompt,
                                "total_completion": total_completion,
                            })
                        emit("metrics", {
                            "turns": num_turns,
                            "tools": tools_run,
                            "subagents": 0,
                            "elapsed": round(time.time() - started, 1),
                        })

                elif step_type in ("thinking", "thought"):
                    td = su.get("text_delta") or su.get("thinking_delta") or su.get("thought_delta") or ""
                    if td:
                        accumulated_reasoning.append(str(td))
                        emit("thinking", {"text": str(td)})

                elif step_type == "tool":
                    tinfo = su.get("tool_info") or {}
                    tname = str(su.get("tool_name") or tinfo.get("name") or "tool")
                    tparams = tinfo.get("parameters") if isinstance(tinfo.get("parameters"), dict) else {}

                    if state == "ACTIVE":
                        if has_step_idx:
                            step_key = int(raw_step_idx)
                            existing_cid = tool_id_by_step.get(step_key)
                            # Duplicate step_index for a different tool -> allocate unique monotonic key.
                            if existing_cid and tool_name_by_id.get(existing_cid) != tname:
                                tool_seq += 1
                                step_key = -tool_seq
                                existing_cid = None
                        else:
                            tool_seq += 1
                            step_key = -tool_seq
                            existing_cid = None
                            unindexed_active_steps.append(step_key)

                        if not existing_cid:
                            tool_seq += 1
                            call_id = f"orion_tool_{step_key}_{tool_seq}_{uuid.uuid4().hex[:6]}"
                            tool_id_by_step[step_key] = call_id
                            tool_name_by_id[call_id] = tname
                            tool_start_ts[call_id] = now_mono
                            phase_responding = False
                            emit("phase", {"phase": ORION_CLI_TOOL_PHASE.get(tname, "running"), "tool": tname})
                            emit("tool", {"id": call_id, "name": tname, "args": tparams, "status": "running"})
                            if tname == "update_focus":
                                emit("focus", {"focus": str(tparams.get("focus") or "")})
                            elif tname == "update_steps":
                                emit("steps", {"steps": tparams.get("steps") or []})
                            elif tname in ("invoke_subagent", "swarm"):
                                emit("subagent", {
                                    "id": call_id,
                                    "role": str(tparams.get("Role") or tparams.get("name") or tname),
                                    "type": str(tparams.get("TypeName") or tparams.get("action") or "subagent"),
                                    "status": "running",
                                })

                    elif state in ("DONE", "ERROR", "FAILED", "CANCELLED"):
                        step_key_resolved: int | None = None
                        call_id: str | None = None
                        if has_step_idx:
                            cand_key = int(raw_step_idx)
                            if cand_key in tool_id_by_step:
                                step_key_resolved = cand_key
                                call_id = tool_id_by_step.pop(cand_key)
                        elif unindexed_active_steps:
                            step_key_resolved = unindexed_active_steps.pop(0)
                            call_id = tool_id_by_step.pop(step_key_resolved, None)

                        if not call_id:
                            tool_seq += 1
                            step_key_resolved = int(raw_step_idx) if has_step_idx else -tool_seq
                            call_id = f"orion_tool_{step_key_resolved}_{tool_seq}_{uuid.uuid4().hex[:6]}"
                            tool_name_by_id[call_id] = tname
                            tool_start_ts[call_id] = last_event_mono
                            emit("tool", {"id": call_id, "name": tname, "args": tparams, "status": "running"})

                        raw_out = str(tinfo.get("output") or tinfo.get("error") or su.get("error") or "")
                        ok = state == "DONE" and not tinfo.get("error") and not su.get("error")
                        emit("tool_result", {"id": call_id, "ok": ok, "output": raw_out[:1200]})
                        if tname == "update_focus":
                            emit("focus", {"focus": str(tparams.get("focus") or "")})
                        elif tname == "update_steps":
                            emit("steps", {"steps": tparams.get("steps") or []})
                        elif tname in ("invoke_subagent", "swarm"):
                            emit("subagent", {
                                "id": call_id,
                                "role": str(tparams.get("Role") or tparams.get("name") or tname),
                                "type": str(tparams.get("TypeName") or tparams.get("action") or "subagent"),
                                "status": "done" if ok else "failed",
                            })
                        elif ok and tname in ("write_file", "write_to_file"):
                            art_path = str(tparams.get("Path") or tparams.get("TargetFile") or tparams.get("path") or "")
                            art_meta = tparams.get("ArtifactMetadata")
                            art_low = art_path.replace("\\", "/").lower()
                            is_artifact_file = bool(art_meta) or (
                                art_low.endswith((".html", ".md"))
                                and any(tok in art_low for tok in ("/artifacts/", "/.orion_adk_outputs/", "/brain/", "/output/", "/outputs/"))
                            )
                            if is_artifact_file:
                                emit("artifact", {
                                    "path": art_path,
                                    "metadata": art_meta if isinstance(art_meta, dict) else {},
                                })
                        tools_run += 1
                        tools_history.append(tname)

                        explicit_dur = tinfo.get("duration_ms") or su.get("duration_ms")
                        start_mono = tool_start_ts.pop(call_id, last_event_mono)
                        tool_name_by_id.pop(call_id, None)
                        if isinstance(explicit_dur, (int, float)) and explicit_dur > 0:
                            dur_ms = float(explicit_dur)
                        else:
                            dur_ms = max(0.0, (now_mono - start_mono) * 1000.0)

                        if on_telemetry:
                            try:
                                on_telemetry(tname, ok, dur_ms)
                            except Exception:  # noqa: BLE001
                                pass
                        if ok and tname in ORION_CLI_WRITE_TOOLS and on_file_artifact:
                            fpath = _extract_file_path(tparams)
                            if fpath:
                                try:
                                    on_file_artifact(fpath)
                                except Exception:  # noqa: BLE001
                                    pass
                        emit("metrics", {
                            "turns": num_turns,
                            "tools": tools_run,
                            "subagents": 0,
                            "elapsed": round(time.time() - started, 1),
                        })
                        emit("phase", {"phase": "thinking"})

                elif step_type == "error":
                    result_error = str(su.get("error") or su.get("message") or "Orion CLI step error")

                last_event_mono = now_mono

            elif ev_type == "result":
                res = ev.get("result") or {}
                if isinstance(res, dict):
                    if res.get("conversation_id"):
                        resolved_cli_cid = str(res["conversation_id"])
                        if on_cli_conv_id:
                            try:
                                on_cli_conv_id(resolved_cli_cid)
                            except Exception:  # noqa: BLE001
                                pass
                    result_status = str(res.get("status") or "").upper()
                    result_response = str(res.get("response") or "")
                    if res.get("error"):
                        result_error = str(res["error"])
                    if res.get("num_turns"):
                        num_turns = int(res["num_turns"])
                    usage = res.get("usage")
                    if isinstance(usage, dict):
                        res_pt = int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
                        res_ct = int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
                        res_think = int(usage.get("thinking_tokens") or 0)
                        res_cache = int(usage.get("cache_read_tokens") or 0)
                        reconciled_pt = max(total_prompt, res_pt)
                        reconciled_ct = max(total_completion, res_ct)
                        if reconciled_pt != total_prompt or reconciled_ct != total_completion:
                            delta_pt = max(0, reconciled_pt - total_prompt)
                            delta_ct = max(0, reconciled_ct - total_completion)
                            total_prompt = reconciled_pt
                            total_completion = reconciled_ct
                            emit("usage", {
                                "prompt_tokens": delta_pt,
                                "completion_tokens": delta_ct,
                                "thinking_tokens": res_think,
                                "cache_read_tokens": res_cache,
                                "total_prompt": total_prompt,
                                "total_completion": total_completion,
                            })
                last_event_mono = now_mono

            elif ev_type == "error":
                result_error = str(ev.get("error") or ev.get("message") or "Orion CLI error")
                last_event_mono = now_mono

        try:
            rc = proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            _kill_proc(proc)
            rc = proc.poll() if proc.poll() is not None else -1
    except Exception as exc:  # noqa: BLE001
        stop_orion_cli_proc(cid)
        result_error = f"Orion CLI stream error: {exc}"
        rc = -1
    finally:
        with _procs_lock:
            if _active_procs.get(cid) is proc:
                _active_procs.pop(cid, None)
        if stdin_t is not None:
            stdin_t.join(timeout=1.0)
        stdout_t.join(timeout=1.0)
        stderr_t.join(timeout=1.0)

    elapsed = round(time.time() - started, 1)
    if stopped or (is_cancelled and is_cancelled()):
        return {
            "ok": False,
            "stopped": True,
            "error": "",
            "response": "".join(accumulated_text).strip(),
            "reasoning": "".join(accumulated_reasoning).strip(),
            "cli_conv_id": resolved_cli_cid,
            "tools_run": tools_run,
            "tools_history": tools_history,
            "turns": num_turns,
            "prompt_tokens": total_prompt,
            "completion_tokens": total_completion,
            "elapsed": elapsed,
        }

    final_text = "".join(accumulated_text).strip()
    if not final_text and result_response.strip():
        final_text = result_response.strip()
        emit("phase", {"phase": "responding"})
        emit("delta", {"text": final_text})

    if timed_out:
        return {
            "ok": False,
            "stopped": False,
            "error": result_error or f"Orion CLI timed out after {effective_timeout}s",
            "response": final_text,
            "reasoning": "".join(accumulated_reasoning).strip(),
            "cli_conv_id": resolved_cli_cid,
            "tools_run": tools_run,
            "tools_history": tools_history,
            "turns": num_turns,
            "prompt_tokens": total_prompt,
            "completion_tokens": total_completion,
            "elapsed": elapsed,
        }

    if result_status and result_status != "SUCCESS":
        err = result_error or f"Orion CLI returned status={result_status}"
        if stderr_lines and err not in stderr_lines[-1]:
            err = f"{err} ({stderr_lines[-1][:200]})"
        return {
            "ok": False,
            "stopped": False,
            "error": err,
            "response": final_text,
            "reasoning": "".join(accumulated_reasoning).strip(),
            "cli_conv_id": resolved_cli_cid,
            "tools_run": tools_run,
            "tools_history": tools_history,
            "turns": num_turns,
            "prompt_tokens": total_prompt,
            "completion_tokens": total_completion,
            "elapsed": elapsed,
        }

    if rc != 0 and not final_text:
        err = result_error or ("; ".join(stderr_lines[-3:]) if stderr_lines else f"CLI exited with code {rc}")
        return {
            "ok": False,
            "stopped": False,
            "error": err,
            "response": "",
            "reasoning": "".join(accumulated_reasoning).strip(),
            "cli_conv_id": resolved_cli_cid,
            "tools_run": tools_run,
            "tools_history": tools_history,
            "turns": num_turns,
            "prompt_tokens": total_prompt,
            "completion_tokens": total_completion,
            "elapsed": elapsed,
        }

    return {
        "ok": True,
        "stopped": False,
        "error": "",
        "response": final_text or "(completed with no text output)",
        "reasoning": "".join(accumulated_reasoning).strip(),
        "cli_conv_id": resolved_cli_cid,
        "tools_run": tools_run,
        "tools_history": tools_history,
        "turns": num_turns,
        "prompt_tokens": total_prompt,
        "completion_tokens": total_completion,
        "elapsed": elapsed,
    }


def orion_cli_complete(
    prompt: str,
    model: str | None = None,
    *,
    effort: str = "Low",
    workspace: Path | None = None,
    timeout: float = 90.0,
) -> tuple[bool, str, dict[str, int]]:
    """Run a quick non-interactive completion via Orion CLI `--output-format stream-json`."""
    cli_bin = find_orion_cli_binary()
    if not cli_bin:
        return False, "Orion CLI binary not found", {}

    avail_ids = [str(m.get("id") or "") for m in list_orion_cli_models(force_refresh=False, allow_spawn=False) if m.get("id")]
    eff_slug = EFFORT_TO_CLI.get(effort, "medium")
    use_model = ""
    if model:
        if model in avail_ids:
            use_model = model
        elif f"{model}-{eff_slug}" in avail_ids:
            use_model = f"{model}-{eff_slug}"
        else:
            for cand_id in avail_ids:
                if cand_id.startswith(f"{model}-"):
                    use_model = cand_id
                    break
        if not use_model and is_orion_cli_model(model):
            use_model = model
    if not use_model:
        use_model = pick_default_orion_cli_model()
    cmd = [
        cli_bin,
        "--output-format", "stream-json",
        "--model", use_model,
    ]
    if not _model_encodes_effort(use_model):
        cmd.extend(["--effort", EFFORT_TO_CLI.get(effort, "low")])
    cmd.extend([
        "--mode", "plan",
        "--disable-slash-commands",
    ])

    use_stdin_prompt = len((prompt or "").encode("utf-8")) > _PROMPT_ARG_MAX_BYTES
    run_kwargs: dict[str, Any] = {
        "cwd": str((workspace or Path.cwd()).resolve()),
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
        "env": _cli_env(),
    }
    if use_stdin_prompt:
        cmd.extend(STREAM_INPUT_FLAGS)
        run_kwargs["input"] = stdin_message(prompt)
    else:
        cmd.append(f"--print={prompt}")
        run_kwargs["stdin"] = subprocess.DEVNULL

    try:
        proc = subprocess.run(cmd, **run_kwargs)
    except subprocess.TimeoutExpired:   # its own text repeats the whole prompt
        return False, f"The Orion CLI did not answer within {timeout:g} seconds", {}
    except Exception as exc:  # noqa: BLE001
        return False, f"CLI execution failed: {exc}", {}

    text_parts: list[str] = []
    final_res = ""
    err_msg = ""
    usage_out: dict[str, int] = {}

    for raw_line in (proc.stdout or "").splitlines():
        line = raw_line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        et = ev.get("event")
        if et == "step_update":
            su = ev.get("step_update") or {}
            if su.get("text_delta"):
                text_parts.append(str(su["text_delta"]))
        elif et == "result":
            res = ev.get("result") or {}
            final_res = str(res.get("response") or "")
            if str(res.get("status") or "").upper() not in ("", "SUCCESS"):
                err_msg = str(res.get("error") or f"status={res.get('status')}")
            u = res.get("usage") or {}
            if isinstance(u, dict):
                usage_out = {
                    "prompt_tokens": int(u.get("input_tokens") or u.get("prompt_tokens") or 0),
                    "completion_tokens": int(u.get("output_tokens") or u.get("completion_tokens") or 0),
                }
        elif et == "error":
            err_msg = str(ev.get("error") or ev.get("message") or "CLI error")

    body = (final_res or "".join(text_parts)).strip()
    if err_msg or (proc.returncode != 0 and not body):
        stderr_clean = _strip_ansi(proc.stderr or "").strip()
        return False, err_msg or stderr_clean[:300] or f"CLI exited {proc.returncode}", usage_out
    return True, body, usage_out
