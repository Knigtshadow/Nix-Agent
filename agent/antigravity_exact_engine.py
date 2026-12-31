"""Exact Antigravity Desktop Agent Engine (stdlib only).

Directly invokes the installed Antigravity CLI (`agy` / `agy.EXE`) using native
streaming NDJSON (`--output-format stream-json --print`), persistent per-chat
session resumption (`--conversation <id>`), zero per-turn pre-flight subprocess
overhead, and exact mapping of Orion's `sandbox_enabled` and
`permission_mode` controls to Antigravity CLI execution flags.

Normalized SSE events yielded by `stream_turn(...)`:
  - {"type": "init", "engine": "antigravity_exact", "chat_id": ..., "conversation_id": ..., ...}
  - {"type": "thinking", "text": ..., "step_index": ...}
  - {"type": "tool", "id": ..., "name": ..., "args": ..., "status": "running"|"done"|"error", ...}
  - {"type": "token", "text": ..., "step_index": ...}
  - {"type": "error", "error": ...}
  - {"type": "done", "ok": ..., "chat_id": ..., "conversation_id": ..., "response": ..., "usage": {...}, "latency_ms": ..., ...}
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
from typing import Any, Callable, Iterator

from agy_input import STREAM_INPUT_FLAGS, stdin_message

ROOT = Path(__file__).resolve().parent.parent
_DATA_DIR = ROOT / "data"
_SESSIONS_FILE = _DATA_DIR / "exact_sessions.json"
_MODELS_DISK_CACHE = _DATA_DIR / "cli_models_cache.json"

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\r")
_MODEL_EFFORT_SUFFIX_RE = re.compile(r"-(none|low|medium|high|xhigh|max)$", re.I)

# Windows command-line wrappers fail near 8KB; pipe prompts >4KB via stdin.
_PROMPT_ARG_MAX_BYTES = 4096
# A render or research turn runs far past ten minutes, and the CLI cuts it off silently at this limit.
# Stop still ends a turn early.
_DEFAULT_TIMEOUT_SEC = int(os.environ.get("ORION_AGY_TIMEOUT") or 3600)

_PREFERRED_MODELS: tuple[str, ...] = (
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

_WRITE_TOOLS = frozenset({
    "write_to_file",
    "write_file",
    "replace_file_content",
    "multi_replace_file_content",
    "edit_file",
    "sed_file",
    "notebook_edit",
})

_EFFORT_MAP = {
    "none": "none",
    "low": "low",
    "medium": "medium",
    "high": "high",
    "extra high": "xhigh",
    "xhigh": "xhigh",
    "max": "max",
}

_PERMISSION_MODE_ALIASES = {
    "plan": "plan",
    "read_only": "plan",
    "readonly": "plan",
    "request_review": "request_review",
    "request-review": "request_review",
    "review": "request_review",
    "default": "default",
    "accept_edits": "default",
    "accept-edits": "default",
    "auto": "auto",
    "turbo": "turbo",
}


def _strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text or "")


def _model_encodes_effort(model: str) -> bool:
    return bool(_MODEL_EFFORT_SUFFIX_RE.search((model or "").strip()))


def _extract_file_path(params: dict[str, Any]) -> str:
    if not isinstance(params, dict):
        return ""
    for key in ("TargetFile", "AbsolutePath", "Path", "path", "file_path", "filename"):
        val = params.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _kill_proc_tree(proc: subprocess.Popen[str]) -> None:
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


def resolve_execution_flags(
    sandbox_enabled: bool = True,
    permission_mode: str = "default",
) -> list[str]:
    """Map Orion's sandbox & permission controls to exact `agy` CLI flags.

    Mapping:
      - sandbox_enabled=True  -> `--sandbox`
      - permission_mode:
          * `plan`            -> `--mode plan`
          * `request_review`  -> native `agy` default (`request-review`)
          * `default`         -> `--mode accept-edits`
          * `auto`            -> `--mode auto`
          * `turbo`           -> `--mode auto --dangerously-skip-permissions`
    """
    flags: list[str] = []
    if sandbox_enabled:
        flags.append("--sandbox")

    norm = _PERMISSION_MODE_ALIASES.get(
        (permission_mode or "default").strip().lower(),
        "default",
    )
    if norm == "plan":
        flags.extend(["--mode", "plan"])
    elif norm == "request_review":
        # `agy` defaults to permission_mode="request-review" when --mode is omitted.
        pass
    elif norm == "default":
        flags.extend(["--mode", "accept-edits"])
    elif norm == "auto":
        flags.extend(["--mode", "auto"])
    elif norm == "turbo":
        flags.extend(["--mode", "auto", "--dangerously-skip-permissions"])
    return flags


BRAIN_DIR = Path.home() / ".gemini" / "antigravity-cli" / "brain"


def asked_questions(transcript: Path) -> list[dict[str, Any]]:
    """The questions this turn put with ask_question. A headless run answers them itself with
    nothing and leaves them out of its output stream, so they are read back from its log."""
    try:
        lines = transcript.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    found: list[dict[str, Any]] = []
    for line in lines:
        try:
            row = json.loads(line)
            if row.get("type") == "USER_INPUT":
                found = []
            for call in row.get("tool_calls") or []:
                if call.get("name") != "ask_question":
                    continue
                asked = call["args"]["questions"]
                asked = json.loads(asked) if isinstance(asked, str) else asked
                found += [q for q in asked if isinstance(q, dict) and q.get("question")]
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return found


class AntigravityExactEngine:
    """Native, zero-overhead Antigravity CLI streaming engine for Orion."""

    def __init__(self, sessions_file: Path | None = None) -> None:
        self._lock = threading.RLock()
        self._sessions_file = sessions_file or _SESSIONS_FILE

        # In-memory caches — zero pre-flight subprocesses per turn.
        self._binary_path: str | None = None
        self._auth_cached: bool | None = None
        self._models_cache: list[dict[str, Any]] = []
        self._configured_model: str = ""
        self._cache_loaded_at: float = 0.0

        # Persistent chat_id -> agy conversation_id map.
        self._sessions: dict[str, str] = {}
        # Active subprocesses keyed by chat_id for instant cancellation.
        self._active_procs: dict[str, subprocess.Popen[str]] = {}

        self._load_sessions()
        self._warm_local_cache()

    # ── Discovery & in-memory caching (zero subprocesses) ─────────────────────

    @staticmethod
    def _cli_data_dir() -> Path:
        custom = (os.environ.get("ORION_CLI_DATA_DIR") or "").strip()
        if custom:
            return Path(custom).expanduser()
        return Path.home() / ".gemini" / "antigravity-cli"

    @staticmethod
    def discover_binary() -> str:
        """Locate the installed Antigravity CLI executable (`agy.EXE` / `agy`)."""
        for env_key in ("AGY_BIN", "ORION_CLI_BIN"):
            val = (os.environ.get(env_key) or "").strip()
            if val and Path(val).is_file():
                return val

        found = shutil.which("agy")
        if found:
            return found

        home = Path.home()
        candidates: list[Path] = []
        if os.name == "nt":
            local_app = os.environ.get("LOCALAPPDATA") or str(home / "AppData" / "Local")
            candidates.extend([
                Path(local_app) / "agy" / "bin" / "agy.EXE",
                Path(local_app) / "agy" / "bin" / "agy.exe",
                Path(local_app) / "Programs" / "antigravity" / "bin" / "agy.exe",
                home / ".local" / "bin" / "agy.exe",
                home / ".gemini" / "antigravity-cli" / "bin" / "agy.exe",
            ])
        candidates.extend([
            home / ".local" / "bin" / "agy",
            home / ".gemini" / "antigravity-cli" / "bin" / "agy",
            Path("/usr/local/bin/agy"),
            Path("/usr/bin/agy"),
        ])
        for cand in candidates:
            try:
                if cand.is_file():
                    return str(cand)
            except OSError:
                continue
        return ""

    def _read_cli_settings(self) -> dict[str, Any]:
        settings_path = self._cli_data_dir() / "settings.json"
        try:
            if settings_path.is_file():
                data = json.loads(settings_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
        except Exception:  # noqa: BLE001
            pass
        return {}

    def _load_disk_models(self) -> list[dict[str, Any]]:
        try:
            if _MODELS_DISK_CACHE.is_file():
                raw = json.loads(_MODELS_DISK_CACHE.read_text(encoding="utf-8"))
                models = raw.get("models") if isinstance(raw, dict) else None
                if isinstance(models, list) and models:
                    return [m for m in models if isinstance(m, dict) and m.get("id")]
        except Exception:  # noqa: BLE001
            pass
        return []

    def _warm_local_cache(self) -> None:
        """Populate binary, auth, and model caches purely from local files/env."""
        with self._lock:
            self._binary_path = self.discover_binary()
            settings = self._read_cli_settings()
            self._configured_model = str(settings.get("model") or "").strip()

            disk_models = self._load_disk_models()
            if disk_models:
                self._models_cache = disk_models
            elif not self._models_cache:
                self._models_cache = [
                    {"id": mid, "name": mid} for mid in _PREFERRED_MODELS
                ]

            tok = self._cli_data_dir() / "antigravity-oauth-token"
            has_token = False
            try:
                has_token = tok.is_file() and tok.stat().st_size > 0
            except OSError:
                has_token = False

            # On Windows/macOS, `agy` uses the OS Credential Manager / Keychain,
            # so either a token file, a populated models cache, or a configured
            # settings.json alongside the installed binary confirms readiness.
            self._auth_cached = bool(
                has_token
                or disk_models
                or (self._binary_path and (settings or os.name == "nt"))
            )
            self._cache_loaded_at = time.time()

    def refresh_cache(self) -> dict[str, Any]:
        """Force re-scan of local binary, settings, and model caches."""
        self._warm_local_cache()
        return self.quick_status()

    def _get_binary(self) -> str:
        with self._lock:
            if self._binary_path and Path(self._binary_path).is_file():
                return self._binary_path
            self._binary_path = self.discover_binary()
            return self._binary_path

    def _resolve_model_id(self, candidate: str) -> str:
        """Resolve a model ID or display name (e.g. from settings.json) to a CLI model ID."""
        cand = (candidate or "").strip()
        if not cand or cand.startswith("gemini-direct/") or "/" in cand or cand.endswith(":free"):
            return ""
        cand_low = cand.lower()
        with self._lock:
            models = list(self._models_cache)
        for m in models:
            mid = str(m.get("id") or "").strip()
            if not mid:
                continue
            if mid.lower() == cand_low:
                return mid
            disp = str(m.get("display_name") or "").strip().lower()
            name = str(m.get("name") or "").strip().lower()
            if cand_low in (disp, name):
                return mid
        # Only accept raw slug-like IDs (no spaces) if not in cache.
        if " " not in cand:
            return cand
        return ""

    def _pick_model(self, requested: str | None) -> str:
        resolved_req = self._resolve_model_id(requested or "")
        if resolved_req:
            return resolved_req
        with self._lock:
            configured = self._configured_model
            ids = [str(m.get("id") or "") for m in self._models_cache if m.get("id")]
        resolved_cfg = self._resolve_model_id(configured)
        if resolved_cfg:
            return resolved_cfg
        for pref in _PREFERRED_MODELS:
            if pref in ids:
                return pref
        return ids[0] if ids else _PREFERRED_MODELS[0]

    # ── Session persistence (chat_id -> agy conversation_id) ──────────────────

    def _load_sessions(self) -> None:
        try:
            if self._sessions_file.is_file():
                raw = json.loads(self._sessions_file.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._sessions = {
                        str(k): str(v)
                        for k, v in raw.items()
                        if str(k).strip() and str(v).strip()
                    }
        except Exception:  # noqa: BLE001
            self._sessions = {}

    def _save_sessions(self) -> None:
        try:
            self._sessions_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._sessions_file.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(self._sessions, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            tmp.replace(self._sessions_file)
        except Exception:  # noqa: BLE001
            pass

    def get_session_id(self, chat_id: str) -> str:
        with self._lock:
            return self._sessions.get(str(chat_id or "").strip(), "")

    def set_session_id(self, chat_id: str, conversation_id: str) -> None:
        cid = str(chat_id or "").strip()
        conv = str(conversation_id or "").strip()
        if not cid or not conv:
            return
        with self._lock:
            if self._sessions.get(cid) != conv:
                self._sessions[cid] = conv
                self._save_sessions()

    def clear_session(self, chat_id: str) -> bool:
        cid = str(chat_id or "").strip()
        with self._lock:
            existed = cid in self._sessions
            if existed:
                self._sessions.pop(cid, None)
                self._save_sessions()
            return existed

    # ── Process control ───────────────────────────────────────────────────────

    def stop_chat(self, chat_id: str) -> bool:
        """Immediately terminate an active `agy` subprocess for `chat_id`."""
        with self._lock:
            proc = self._active_procs.get(str(chat_id or ""))
        if not proc:
            return False
        _kill_proc_tree(proc)
        return True

    def stop_all(self) -> int:
        """Immediately terminate all active `agy` subprocesses."""
        with self._lock:
            procs = list(self._active_procs.values())
        for proc in procs:
            _kill_proc_tree(proc)
        return len(procs)

    # ── Status (instant, zero subprocesses) ───────────────────────────────────

    def quick_status(self) -> dict[str, Any]:
        """Instant cached engine status (<5ms, zero subprocess spawns)."""
        with self._lock:
            binary = self._binary_path or ""
            available = bool(binary and Path(binary).is_file())
            if not available:
                binary = self.discover_binary()
                self._binary_path = binary
                available = bool(binary)
            authenticated = bool(available and self._auth_cached)
            default_model = self._pick_model(None)
            models_count = len(self._models_cache)
            active_sessions = len(self._sessions)
            active_procs = len(self._active_procs)
            cache_age = round(max(0.0, time.time() - self._cache_loaded_at), 2)

        return {
            "ok": available,
            "engine": "antigravity_exact",
            "available": available,
            "authenticated": authenticated,
            "binary": binary,
            "default_model": default_model,
            "configured_model": self._configured_model,
            "models_count": models_count,
            "active_sessions": active_sessions,
            "active_procs": active_procs,
            "cached": True,
            "cache_age_sec": cache_age,
            "detail": (
                f"Antigravity Exact Engine ready ({Path(binary).name}) · {models_count} models"
                if available
                else "Antigravity CLI (agy) binary not found"
            ),
        }

    # ── Command construction & prompt formatting ──────────────────────────────

    @staticmethod
    def _cli_env() -> dict[str, str]:
        env = os.environ.copy()
        env["NO_COLOR"] = "1"
        env["FORCE_COLOR"] = "0"
        env["TERM"] = "dumb"
        env["PYTHONUTF8"] = "1"
        return env

    @staticmethod
    def _format_prompt_with_images(
        prompt: str,
        images: list[Any] | None,
    ) -> tuple[str, list[str]]:
        """Attach optional image paths without bloating multi-turn prompts."""
        text = (prompt or "").strip()
        extra_dirs: list[str] = []
        if not images:
            return text, extra_dirs

        img_paths: list[str] = []
        for item in images:
            p_str = ""
            if isinstance(item, (str, Path)):
                p_str = str(item).strip()
            elif isinstance(item, dict):
                p_str = str(item.get("path") or item.get("file_path") or "").strip()
            if not p_str:
                continue
            p = Path(p_str)
            if p.is_file():
                resolved = str(p.resolve())
                img_paths.append(resolved)
                parent = str(p.resolve().parent)
                if parent not in extra_dirs:
                    extra_dirs.append(parent)

        if not img_paths:
            return text, extra_dirs

        attachments = "\n".join(f"- {p}" for p in img_paths)
        combined = f"[Attached Images]\n{attachments}\n\n{text}" if text else f"[Attached Images]\n{attachments}"
        return combined, extra_dirs

    def build_command(
        self,
        *,
        binary: str,
        prompt: str,
        model: str,
        cwd: Path,
        conversation_id: str = "",
        sandbox_enabled: bool = True,
        permission_mode: str = "default",
        effort: str | None = None,
        extra_dirs: list[str] | None = None,
        timeout_sec: int = _DEFAULT_TIMEOUT_SEC,
    ) -> tuple[list[str], bool]:
        """Build the exact `agy` CLI argv and whether stdin piping is needed."""
        cmd = [
            binary,
            "--output-format", "stream-json",
            "--model", model,
        ]

        if effort:
            norm_effort = _EFFORT_MAP.get(effort.strip().lower(), "")
            if norm_effort and not _model_encodes_effort(model):
                cmd.extend(["--effort", norm_effort])

        cmd.extend(resolve_execution_flags(sandbox_enabled=sandbox_enabled, permission_mode=permission_mode))

        resolved_cwd = str(cwd.resolve())
        cmd.extend(["--add-dir", resolved_cwd])
        for d in (extra_dirs or []):
            if d and d != resolved_cwd:
                cmd.extend(["--add-dir", d])

        if conversation_id:
            cmd.extend(["--conversation", conversation_id])

        if timeout_sec and timeout_sec > 0:
            cmd.extend(["--print-timeout", f"{int(timeout_sec)}s"])

        use_stdin = len(prompt.encode("utf-8")) > _PROMPT_ARG_MAX_BYTES
        if use_stdin:
            cmd.extend(STREAM_INPUT_FLAGS)
        else:
            cmd.append(f"--print={prompt}")

        return cmd, use_stdin

    # ── Core streaming turn ───────────────────────────────────────────────────

    def stream_turn(
        self,
        chat_id: str,
        prompt: str,
        model: str | None = None,
        cwd: str | Path | None = None,
        sandbox_enabled: bool = True,
        permission_mode: str = "default",
        images: list[Any] | None = None,
        *,
        effort: str | None = None,
        timeout_sec: int = _DEFAULT_TIMEOUT_SEC,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Stream a single turn directly from `agy.EXE` as normalized SSE events.

        Automatically resumes the native Antigravity session for `chat_id` via
        `--conversation <id>` so follow-up turns never re-stuff prompt history.
        """
        cid = str(chat_id or "").strip() or f"chat_{uuid.uuid4().hex[:8]}"
        binary = self._get_binary()
        if not binary:
            yield {"type": "error", "error": "Antigravity CLI (agy) is not installed or not found."}
            yield {
                "type": "done",
                "ok": False,
                "chat_id": cid,
                "conversation_id": "",
                "model": model or "",
                "response": "",
                "reasoning": "",
                "usage": {},
                "latency_ms": 0.0,
                "duration_seconds": 0.0,
                "turns": 0,
                "tools_run": 0,
                "error": "Antigravity CLI (agy) is not installed or not found.",
            }
            return

        work_dir = Path(cwd).expanduser() if cwd else ROOT
        if not work_dir.is_dir():
            work_dir = ROOT

        use_model = self._pick_model(model)
        full_prompt, extra_dirs = self._format_prompt_with_images(prompt, images)
        existing_conv_id = self.get_session_id(cid)

        # Allow one automatic retry without --conversation if a persisted session expired.
        for attempt in range(2):
            conv_for_run = existing_conv_id if attempt == 0 else ""
            emitted_any_content = False
            retry_fresh = False

            for ev in self._run_once(
                chat_id=cid,
                binary=binary,
                prompt=full_prompt,
                model=use_model,
                cwd=work_dir,
                conversation_id=conv_for_run,
                sandbox_enabled=sandbox_enabled,
                permission_mode=permission_mode,
                effort=effort,
                extra_dirs=extra_dirs,
                timeout_sec=timeout_sec,
                is_cancelled=is_cancelled,
            ):
                if ev.get("type") in ("token", "thinking", "tool"):
                    emitted_any_content = True

                if (
                    ev.get("type") == "done"
                    and not ev.get("ok")
                    and conv_for_run
                    and attempt == 0
                    and not emitted_any_content
                ):
                    err_low = str(ev.get("error") or "").lower()
                    if any(tok in err_low for tok in ("conversation", "not found", "expired", "invalid")):
                        self.clear_session(cid)
                        retry_fresh = True
                        break

                yield ev

            if not retry_fresh:
                return

    def _run_once(
        self,
        *,
        chat_id: str,
        binary: str,
        prompt: str,
        model: str,
        cwd: Path,
        conversation_id: str,
        sandbox_enabled: bool,
        permission_mode: str,
        effort: str | None,
        extra_dirs: list[str],
        timeout_sec: int,
        is_cancelled: Callable[[], bool] | None,
    ) -> Iterator[dict[str, Any]]:
        effective_timeout = int(timeout_sec) if (timeout_sec and timeout_sec > 0) else _DEFAULT_TIMEOUT_SEC
        cmd, use_stdin = self.build_command(
            binary=binary,
            prompt=prompt,
            model=model,
            cwd=cwd,
            conversation_id=conversation_id,
            sandbox_enabled=sandbox_enabled,
            permission_mode=permission_mode,
            effort=effort,
            extra_dirs=extra_dirs,
            timeout_sec=effective_timeout,
        )

        started_mono = time.monotonic()
        try:
            popen_kw: dict[str, Any] = {
                "cwd": str(cwd.resolve()),
                "stdin": subprocess.PIPE if use_stdin else subprocess.DEVNULL,
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
                "bufsize": 1,
                "env": self._cli_env(),
            }
            if os.name == "nt":
                popen_kw["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            else:
                popen_kw["start_new_session"] = True
            proc = subprocess.Popen(cmd, **popen_kw)
        except Exception as exc:  # noqa: BLE001
            err_msg = f"Failed to launch Antigravity CLI ({binary}): {exc}"
            yield {"type": "error", "error": err_msg}
            yield {
                "type": "done",
                "ok": False,
                "chat_id": chat_id,
                "conversation_id": conversation_id,
                "model": model,
                "response": "",
                "reasoning": "",
                "usage": {},
                "latency_ms": round((time.monotonic() - started_mono) * 1000.0, 1),
                "duration_seconds": round(time.monotonic() - started_mono, 3),
                "turns": 0,
                "tools_run": 0,
                "error": err_msg,
            }
            return

        with self._lock:
            self._active_procs[chat_id] = proc

        if use_stdin and proc.stdin is not None:
            def _feed_stdin() -> None:
                try:
                    proc.stdin.write(stdin_message(prompt))
                    proc.stdin.flush()
                except Exception:  # noqa: BLE001
                    pass
                finally:
                    try:
                        proc.stdin.close()
                    except Exception:  # noqa: BLE001
                        pass

            threading.Thread(target=_feed_stdin, daemon=True).start()

        stderr_lines: list[str] = []

        def _drain_stderr() -> None:
            try:
                if proc.stderr:
                    for ln in proc.stderr:
                        clean = _strip_ansi(ln).strip()
                        if clean:
                            stderr_lines.append(clean)
                            if len(stderr_lines) > 40:
                                del stderr_lines[:10]
            except Exception:  # noqa: BLE001
                pass

        stderr_t = threading.Thread(target=_drain_stderr, daemon=True)
        stderr_t.start()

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

        resolved_conv_id = conversation_id
        accumulated_tokens: list[str] = []
        accumulated_thinking: list[str] = []
        tool_id_by_step: dict[int, str] = {}
        tool_start_mono: dict[str, float] = {}
        tool_seq = 0
        tools_run = 0
        num_turns = 1
        usage_summary: dict[str, int] = {
            "input_tokens": 0,
            "output_tokens": 0,
            "thinking_tokens": 0,
            "cache_read_tokens": 0,
            "total_tokens": 0,
        }
        result_response = ""
        result_status = ""
        result_error = ""
        stopped = False
        deadline_mono = started_mono + effective_timeout
        last_event_mono = started_mono

        try:
            while True:
                if is_cancelled and is_cancelled():
                    stopped = True
                    _kill_proc_tree(proc)
                    break

                if time.monotonic() > deadline_mono:
                    _kill_proc_tree(proc)
                    result_error = f"Antigravity CLI timed out after {effective_timeout}s"
                    break

                try:
                    raw_line = line_q.get(timeout=0.2)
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

                ev_type = str(ev.get("event") or "").lower()

                if ev_type == "init":
                    new_conv = str(ev.get("conversation_id") or "").strip()
                    if new_conv:
                        resolved_conv_id = new_conv
                        self.set_session_id(chat_id, new_conv)
                    init_obj = ev.get("init") if isinstance(ev.get("init"), dict) else {}
                    yield {
                        "type": "init",
                        "engine": "antigravity_exact",
                        "chat_id": chat_id,
                        "conversation_id": resolved_conv_id,
                        "model": str(init_obj.get("model") or model),
                        "permission_mode": str(init_obj.get("permission_mode") or permission_mode),
                        "sandbox_enabled": bool(sandbox_enabled),
                        "resumed": bool(conversation_id),
                    }
                    last_event_mono = now_mono
                    continue

                if ev_type == "step_update":
                    su = ev.get("step_update")
                    if not isinstance(su, dict):
                        continue
                    if su.get("conversation_id") and not resolved_conv_id:
                        resolved_conv_id = str(su["conversation_id"]).strip()
                        if resolved_conv_id:
                            self.set_session_id(chat_id, resolved_conv_id)

                    step_idx = su.get("step_index")
                    state = str(su.get("state") or "").upper()
                    step_type = str(su.get("step_type") or "").lower()

                    if step_type in ("agent_response", "assistant_response", "response"):
                        think_delta = (
                            su.get("thinking_delta")
                            or su.get("thought_delta")
                            or su.get("reasoning_delta")
                            or ""
                        )
                        if think_delta:
                            td_str = str(think_delta)
                            accumulated_thinking.append(td_str)
                            yield {"type": "thinking", "text": td_str, "step_index": step_idx}

                        text_delta = su.get("text_delta") or ""
                        if text_delta:
                            tx_str = str(text_delta)
                            accumulated_tokens.append(tx_str)
                            yield {"type": "token", "text": tx_str, "step_index": step_idx}

                        usage = su.get("usage")
                        if isinstance(usage, dict) and state == "DONE":
                            self._merge_usage(usage_summary, usage)

                    elif step_type in ("thinking", "thought"):
                        td = (
                            su.get("text_delta")
                            or su.get("thinking_delta")
                            or su.get("thought_delta")
                            or ""
                        )
                        if td:
                            td_str = str(td)
                            accumulated_thinking.append(td_str)
                            yield {"type": "thinking", "text": td_str, "step_index": step_idx}

                    elif step_type == "tool":
                        tinfo = su.get("tool_info") if isinstance(su.get("tool_info"), dict) else {}
                        tname = str(su.get("tool_name") or tinfo.get("name") or "tool")
                        tparams = tinfo.get("parameters") if isinstance(tinfo.get("parameters"), dict) else {}
                        fpath = _extract_file_path(tparams)
                        is_edit = tname in _WRITE_TOOLS

                        if state == "ACTIVE":
                            step_key = int(step_idx) if step_idx is not None else -(tool_seq + 1)
                            if step_key not in tool_id_by_step:
                                tool_seq += 1
                                call_id = f"agy_tool_{tool_seq}_{uuid.uuid4().hex[:6]}"
                                tool_id_by_step[step_key] = call_id
                                tool_start_mono[call_id] = now_mono
                                yield {
                                    "type": "tool",
                                    "id": call_id,
                                    "name": tname,
                                    "args": tparams,
                                    "status": "running",
                                    "file_path": fpath,
                                    "file_edit": is_edit,
                                    "step_index": step_idx,
                                }
                        elif state in ("DONE", "ERROR", "FAILED", "CANCELLED"):
                            step_key = int(step_idx) if step_idx is not None else -1
                            call_id = tool_id_by_step.pop(step_key, None)
                            if not call_id:
                                tool_seq += 1
                                call_id = f"agy_tool_{tool_seq}_{uuid.uuid4().hex[:6]}"
                            start_ts = tool_start_mono.pop(call_id, last_event_mono)
                            dur_ms = tinfo.get("duration_ms") or su.get("duration_ms")
                            if not isinstance(dur_ms, (int, float)) or dur_ms <= 0:
                                dur_ms = max(0.0, (now_mono - start_ts) * 1000.0)
                            raw_out = str(tinfo.get("output") or tinfo.get("error") or su.get("error") or "")
                            ok = state == "DONE" and not tinfo.get("error") and not su.get("error")
                            tools_run += 1
                            yield {
                                "type": "tool",
                                "id": call_id,
                                "name": tname,
                                "args": tparams,
                                "status": "done" if ok else "error",
                                "ok": ok,
                                "output": raw_out[:1200],
                                "duration_ms": round(float(dur_ms), 1),
                                "file_path": fpath,
                                "file_edit": is_edit,
                                "step_index": step_idx,
                            }

                    elif step_type == "error":
                        result_error = str(su.get("error") or su.get("message") or "Antigravity step error")
                        yield {"type": "error", "error": result_error}

                    last_event_mono = now_mono
                    continue

                if ev_type == "result":
                    res = ev.get("result") if isinstance(ev.get("result"), dict) else {}
                    if res.get("conversation_id"):
                        resolved_conv_id = str(res["conversation_id"]).strip()
                        if resolved_conv_id:
                            self.set_session_id(chat_id, resolved_conv_id)
                    result_status = str(res.get("status") or "").upper()
                    result_response = str(res.get("response") or "")
                    if res.get("error"):
                        result_error = str(res["error"])
                    if res.get("num_turns"):
                        num_turns = int(res["num_turns"])
                    if isinstance(res.get("usage"), dict):
                        self._merge_usage(usage_summary, res["usage"])
                    last_event_mono = now_mono
                    continue

                if ev_type == "error":
                    result_error = str(ev.get("error") or ev.get("message") or "Antigravity CLI error")
                    yield {"type": "error", "error": result_error}
                    last_event_mono = now_mono

            try:
                rc = proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                _kill_proc_tree(proc)
                rc = -1
        finally:
            with self._lock:
                if self._active_procs.get(chat_id) is proc:
                    self._active_procs.pop(chat_id, None)
            stderr_t.join(timeout=0.5)

        elapsed_sec = round(time.monotonic() - started_mono, 3)
        final_text = "".join(accumulated_tokens) or result_response
        if not accumulated_tokens and result_response:
            yield {"type": "token", "text": result_response, "step_index": None}

        final_reasoning = "".join(accumulated_thinking)
        ok = (
            not stopped
            and not result_error
            and (result_status in ("", "SUCCESS", "OK") and rc == 0)
        )
        if not ok and not result_error and not stopped:
            tail = " | ".join(stderr_lines[-3:]) if stderr_lines else f"exit code {rc}"
            result_error = f"Antigravity CLI failed: {tail}"
            yield {"type": "error", "error": result_error}

        if resolved_conv_id and not stopped:
            log = BRAIN_DIR / str(resolved_conv_id) / ".system_generated" / "logs" / "transcript.jsonl"
            for asked in asked_questions(log):
                yield {"type": "question", "id": f"agy_q_{uuid.uuid4().hex[:8]}", "questions": [asked]}

        yield {
            "type": "done",
            "ok": ok,
            "stopped": stopped,
            "chat_id": chat_id,
            "conversation_id": resolved_conv_id,
            "model": model,
            "response": final_text,
            "reasoning": final_reasoning,
            "usage": dict(usage_summary),
            "latency_ms": round(elapsed_sec * 1000.0, 1),
            "duration_seconds": elapsed_sec,
            "turns": num_turns,
            "tools_run": tools_run,
            "error": result_error,
        }

    @staticmethod
    def _merge_usage(target: dict[str, int], incoming: dict[str, Any]) -> None:
        in_tok = int(incoming.get("input_tokens") or incoming.get("prompt_tokens") or 0)
        out_tok = int(incoming.get("output_tokens") or incoming.get("completion_tokens") or 0)
        think_tok = int(incoming.get("thinking_tokens") or 0)
        cache_tok = int(incoming.get("cache_read_tokens") or 0)
        total_tok = int(incoming.get("total_tokens") or (in_tok + out_tok))
        target["input_tokens"] = max(target["input_tokens"], in_tok)
        target["output_tokens"] = max(target["output_tokens"], out_tok)
        target["thinking_tokens"] = max(target["thinking_tokens"], think_tok)
        target["cache_read_tokens"] = max(target["cache_read_tokens"], cache_tok)
        target["total_tokens"] = max(target["total_tokens"], total_tok)


_engine_singleton_lock = threading.Lock()
_engine_singleton: AntigravityExactEngine | None = None


def get_exact_engine() -> AntigravityExactEngine:
    """Return the process-wide AntigravityExactEngine singleton."""
    global _engine_singleton
    with _engine_singleton_lock:
        if _engine_singleton is None:
            _engine_singleton = AntigravityExactEngine()
        return _engine_singleton
