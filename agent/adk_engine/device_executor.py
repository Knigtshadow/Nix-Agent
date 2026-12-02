"""Cross-Device Command Executor (Windows, Android Termux, macOS, Linux) hardened with ADK guardrails."""
from __future__ import annotations

from collections import deque
from functools import lru_cache
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import threading
from typing import Any, Dict, List, Optional

from .guardrails import assert_path_in_workspace, evaluate_action_risk


class _BoundedHeadTailBuffer:
    """Streaming accumulator keeping head + tail within *max_chars* without RAM blowup."""

    def __init__(self, max_chars: int) -> None:
        self.max_chars = max(64, int(max_chars))
        self.head_cap = self.max_chars // 2
        self.tail_cap = self.max_chars - self.head_cap
        self._head_parts: List[str] = []
        self._head_len = 0
        self._tail_chunks: deque[str] = deque()
        self._tail_len = 0
        self.total_chars = 0
        self.truncated = False

    def append(self, chunk: str) -> None:
        if not chunk:
            return
        self.total_chars += len(chunk)

        if self._head_len < self.head_cap:
            take = self.head_cap - self._head_len
            self._head_parts.append(chunk[:take])
            self._head_len += min(len(chunk), take)
            rest = chunk[take:]
        else:
            rest = chunk

        if not rest:
            return

        self._tail_chunks.append(rest)
        self._tail_len += len(rest)

        if self._tail_len > self.tail_cap:
            self.truncated = True
            excess = self._tail_len - self.tail_cap
            while excess > 0 and self._tail_chunks:
                left = self._tail_chunks[0]
                if len(left) <= excess:
                    self._tail_chunks.popleft()
                    self._tail_len -= len(left)
                    excess -= len(left)
                else:
                    self._tail_chunks[0] = left[excess:]
                    self._tail_len -= excess
                    excess = 0

    def render(self) -> str:
        head = "".join(self._head_parts)
        tail = "".join(self._tail_chunks)
        if not self.truncated:
            return head + tail
        omitted = max(0, self.total_chars - len(head) - len(tail))
        return f"{head}\n... [truncated {omitted} chars] ...\n{tail}"


def _drain_stream(stream: Any, buf: _BoundedHeadTailBuffer) -> None:
    try:
        while True:
            chunk = stream.read(8192)
            if not chunk:
                break
            buf.append(chunk)
    except Exception:
        pass
    finally:
        try:
            stream.close()
        except Exception:
            pass


def _kill_process_tree(proc: subprocess.Popen[Any]) -> None:
    """Terminate *proc* and all descendant processes on Windows or POSIX."""
    pid = proc.pid
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
        except Exception:
            pass
        try:
            proc.kill()
        except Exception:
            pass
    else:
        try:
            os.killpg(os.getpgid(pid), signal.SIGKILL)
        except ProcessLookupError:
            pass
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


@lru_cache(maxsize=1)
def _detect_static_device_info() -> Dict[str, Any]:
    """Detect static host OS, Termux/Windows/macOS/Linux profile, and preferred shell once."""
    sys_name = platform.system().lower()
    is_termux = bool(os.environ.get("TERMUX_VERSION") or Path("/data/data/com.termux/files/usr").exists())
    if is_termux:
        kind = "android_termux"
        termux_bash = "/data/data/com.termux/files/usr/bin/bash"
        shell_bin = termux_bash if Path(termux_bash).exists() else (shutil.which("sh") or "/system/bin/sh")
    elif sys_name == "windows" or os.name == "nt":
        kind = "windows"
        shell_bin = shutil.which("pwsh") or shutil.which("powershell") or shutil.which("cmd") or "cmd.exe"
    elif sys_name == "darwin":
        kind = "macos"
        shell_bin = shutil.which("zsh") or shutil.which("bash") or "/bin/sh"
    else:
        kind = "linux"
        shell_bin = shutil.which("bash") or "/bin/sh"
    return {
        "device_type": kind,
        "os": platform.system(),
        "release": platform.release(),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "shell": shell_bin,
    }


def detect_device_profile(workspace: Optional[str] = None) -> Dict[str, Any]:
    """Detect host OS, Termux/Windows/macOS/Linux environment, and preferred shell."""
    profile = dict(_detect_static_device_info())
    profile["workspace"] = str(Path(workspace).resolve()) if workspace else str(Path.cwd().resolve())
    return profile


def _build_child_env(device_type: str) -> Dict[str, str]:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if device_type == "android_termux":
        prefix = env.get("PREFIX") or "/data/data/com.termux/files/usr"
        env["PREFIX"] = prefix
        termux_bin = f"{prefix}/bin"
        cur_path = env.get("PATH", "")
        path_parts = cur_path.split(":") if cur_path else []
        if termux_bin not in path_parts:
            env["PATH"] = f"{termux_bin}:{cur_path}" if cur_path else termux_bin
        env["TMPDIR"] = env.get("TMPDIR") or f"{prefix}/tmp"
    return env


def execute_device_command(
    command: str,
    workspace: str,
    *,
    cwd: Optional[str] = None,
    permission_mode: str = "default",
    timeout: int = 60,
    max_output_chars: int = 8000,
) -> Dict[str, Any]:
    """Execute a shell command directly on the installed device with ADK sandboxing & risk gating."""
    cmd_str = (command or "").strip()
    if not cmd_str:
        return {"ok": False, "error": "empty command", "exit_code": -1}

    work_dir = assert_path_in_workspace(workspace, cwd or workspace)
    if not work_dir.is_dir():
        return {
            "ok": False,
            "exit_code": -1,
            "error": f"Invalid working directory (does not exist): {work_dir}",
            "cwd": str(work_dir),
        }

    risk = evaluate_action_risk("run_device_command", {"command": cmd_str})
    mode = (permission_mode or "default").lower().strip()
    if mode == "readonly" and risk != "safe":
        return {"ok": False, "blocked": True, "risk": risk, "error": f"Blocked in readonly mode (risk={risk})"}
    if risk == "high_risk" and mode != "turbo":
        return {
            "ok": False,
            "blocked": True,
            "requires_approval": True,
            "risk": risk,
            "error": f"High-risk command requires explicit approval (mode={mode}): {cmd_str[:120]}",
        }

    profile = detect_device_profile(workspace)
    device_type = profile["device_type"]
    shell_bin = profile["shell"]
    argv: List[str]
    if device_type == "windows":
        low_sh = shell_bin.lower()
        if "powershell" in low_sh or "pwsh" in low_sh:
            argv = [shell_bin, "-NoProfile", "-NonInteractive", "-Command", cmd_str]
        else:
            argv = [shell_bin, "/C", cmd_str]
    elif device_type == "android_termux":
        argv = [shell_bin, "-c", cmd_str]
    else:
        argv = [shell_bin, "-lc", cmd_str]

    popen_kwargs: Dict[str, Any] = {
        "cwd": str(work_dir),
        "env": _build_child_env(device_type),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        popen_kwargs["start_new_session"] = True

    clamped_timeout = max(1, min(int(timeout), 300))
    stdout_buf = _BoundedHeadTailBuffer(max_output_chars)
    stderr_buf = _BoundedHeadTailBuffer(max_output_chars)

    try:
        proc = subprocess.Popen(argv, **popen_kwargs)
        t_out = threading.Thread(target=_drain_stream, args=(proc.stdout, stdout_buf), daemon=True)
        t_err = threading.Thread(target=_drain_stream, args=(proc.stderr, stderr_buf), daemon=True)
        t_out.start()
        t_err.start()

        try:
            proc.wait(timeout=clamped_timeout)
        except subprocess.TimeoutExpired:
            _kill_process_tree(proc)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            t_out.join(timeout=3.0)
            t_err.join(timeout=3.0)
            return {
                "ok": False,
                "exit_code": -1,
                "error": f"Command timed out after {clamped_timeout}s",
                "stdout": stdout_buf.render(),
                "stderr": stderr_buf.render(),
                "truncated": bool(stdout_buf.truncated or stderr_buf.truncated),
                "device": device_type,
                "cwd": str(work_dir),
                "risk": risk,
            }

        t_out.join(timeout=5.0)
        t_err.join(timeout=5.0)
        return {
            "ok": proc.returncode == 0,
            "exit_code": proc.returncode,
            "stdout": stdout_buf.render(),
            "stderr": stderr_buf.render(),
            "truncated": bool(stdout_buf.truncated or stderr_buf.truncated),
            "device": device_type,
            "cwd": str(work_dir),
            "risk": risk,
        }
    except Exception as exc:
        return {"ok": False, "exit_code": -1, "error": str(exc), "device": device_type, "risk": risk}
