"""Isolated Git Worktree manager and process-tree-safe command runner (stdlib only).

Provides:
  - ``IsolatedWorktree``: creates a locked ``git worktree`` with
    ``GIT_NO_REPLACE_OBJECTS=1`` and guarantees unlock + remove cleanup on exit.
  - ``run_tree_safe()``: executes commands in an isolated process group with full
    tree termination on timeout (Windows ``CREATE_NEW_PROCESS_GROUP`` +
    ``taskkill /F /T``, POSIX ``start_new_session=True`` + ``os.killpg``),
    UTF-8 pipes, and a 30k-character inline cap that spills oversized output to
    disk while returning a 2k head/tail preview.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time
from typing import Any, Mapping, Sequence

DEFAULT_INLINE_LIMIT = 30_000
DEFAULT_PREVIEW_CHARS = 2_000


def _kill_process_tree(proc: subprocess.Popen[Any]) -> None:
    """Terminate *proc* and its entire descendant process tree cross-platform."""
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
            pgid = os.getpgid(pid)
            os.killpg(pgid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


def _spill_if_needed(
    text: str,
    *,
    stream_name: str,
    inline_limit: int,
    preview_chars: int,
    spill_dir: Path,
) -> tuple[str, bool, str | None]:
    """If *text* exceeds *inline_limit*, write it to disk and return a head/tail preview."""
    if len(text) <= inline_limit:
        return text, False, None

    spill_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f"orion_{stream_name}_",
        suffix=".log",
        dir=str(spill_dir),
    )
    spill_path = Path(tmp_name)
    with os.fdopen(fd, "w", encoding="utf-8", errors="replace", newline="\n") as fh:
        fh.write(text)

    head_n = max(1, int(preview_chars))
    tail_n = max(1, int(preview_chars))
    omitted = max(0, len(text) - head_n - tail_n)
    preview = (
        f"{text[:head_n]}"
        f"\n... [truncated {omitted} chars of {len(text)} total; full {stream_name} saved to {spill_path}] ...\n"
        f"{text[-tail_n:]}"
    )
    return preview, True, str(spill_path)


def run_tree_safe(
    cmd: Sequence[str] | str,
    *,
    cwd: str | Path | None = None,
    env: Mapping[str, str] | None = None,
    timeout: float = 60.0,
    shell: bool = False,
    inline_limit: int = DEFAULT_INLINE_LIMIT,
    preview_chars: int = DEFAULT_PREVIEW_CHARS,
    spill_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Run *cmd* with process-group isolation, full tree-kill on timeout, and spill-to-disk."""
    work_dir = str(Path(cwd).resolve()) if cwd is not None else str(Path.cwd().resolve())
    child_env = dict(os.environ)
    if env:
        child_env.update({str(k): str(v) for k, v in env.items()})
    child_env.setdefault("PYTHONUTF8", "1")
    child_env.setdefault("PYTHONIOENCODING", "utf-8")

    popen_kwargs: dict[str, Any] = {
        "cwd": work_dir,
        "env": child_env,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "shell": shell,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        popen_kwargs["start_new_session"] = True

    started = time.monotonic()
    timed_out = False
    error_msg = ""
    raw_out = ""
    raw_err = ""
    exit_code = -1

    try:
        proc = subprocess.Popen(cmd, **popen_kwargs)
        try:
            raw_out, raw_err = proc.communicate(timeout=max(0.1, float(timeout)))
            exit_code = proc.returncode if proc.returncode is not None else -1
        except subprocess.TimeoutExpired:
            timed_out = True
            error_msg = f"Command timed out after {timeout}s"
            _kill_process_tree(proc)
            try:
                raw_out, raw_err = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                for pipe in (proc.stdout, proc.stderr):
                    try:
                        if pipe is not None:
                            pipe.close()
                    except Exception:
                        pass
                try:
                    proc.wait(timeout=2)
                except Exception:
                    pass
            exit_code = -1
    except Exception as exc:
        return {
            "ok": False,
            "exit_code": -1,
            "timed_out": False,
            "stdout": "",
            "stderr": "",
            "truncated": False,
            "stdout_truncated": False,
            "stderr_truncated": False,
            "stdout_spill_path": None,
            "stderr_spill_path": None,
            "cwd": work_dir,
            "duration_sec": round(time.monotonic() - started, 3),
            "error": str(exc),
        }

    spill_root = Path(spill_dir) if spill_dir is not None else (Path(tempfile.gettempdir()) / "orion_worktree_spill")
    out_text, out_trunc, out_spill = _spill_if_needed(
        raw_out or "",
        stream_name="stdout",
        inline_limit=inline_limit,
        preview_chars=preview_chars,
        spill_dir=spill_root,
    )
    err_text, err_trunc, err_spill = _spill_if_needed(
        raw_err or "",
        stream_name="stderr",
        inline_limit=inline_limit,
        preview_chars=preview_chars,
        spill_dir=spill_root,
    )

    return {
        "ok": (not timed_out) and exit_code == 0,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "stdout": out_text,
        "stderr": err_text,
        "truncated": bool(out_trunc or err_trunc),
        "stdout_truncated": out_trunc,
        "stderr_truncated": err_trunc,
        "stdout_spill_path": out_spill,
        "stderr_spill_path": err_spill,
        "cwd": work_dir,
        "duration_sec": round(time.monotonic() - started, 3),
        "error": error_msg,
    }


class IsolatedWorktree:
    """Context manager for a locked, isolated ``git worktree`` with guaranteed cleanup."""

    def __init__(
        self,
        repo_path: str | Path,
        *,
        ref: str = "HEAD",
        branch: str | None = None,
        base_dir: str | Path | None = None,
        prefix: str = "orion_wt_",
        lock_reason: str = "orion-isolated-worktree",
    ) -> None:
        self.repo_path = Path(repo_path).resolve()
        self.ref = ref
        self.branch = branch
        self.base_dir = Path(base_dir).resolve() if base_dir is not None else None
        self.prefix = prefix
        self.lock_reason = lock_reason
        self.path: Path | None = None
        self._parent_temp: Path | None = None
        self._created = False

    def _git_env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["GIT_NO_REPLACE_OBJECTS"] = "1"
        env.setdefault("PYTHONUTF8", "1")
        env.setdefault("PYTHONIOENCODING", "utf-8")
        return env

    def _git(self, *args: str, cwd: Path | None = None, timeout: float = 30.0) -> subprocess.CompletedProcess[str]:
        git_bin = shutil.which("git") or "git"
        return subprocess.run(
            [git_bin, *args],
            cwd=str(cwd or self.repo_path),
            env=self._git_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )

    def create(self) -> Path:
        if self._created and self.path is not None:
            return self.path

        if self.base_dir is not None:
            self.base_dir.mkdir(parents=True, exist_ok=True)
            parent = Path(tempfile.mkdtemp(prefix=self.prefix, dir=str(self.base_dir)))
        else:
            parent = Path(tempfile.mkdtemp(prefix=self.prefix))
        self._parent_temp = parent
        wt_path = parent / "wt"

        cmd = ["worktree", "add", "--lock", "--reason", self.lock_reason]
        if self.branch:
            cmd.extend(["-b", self.branch, str(wt_path), self.ref])
        else:
            cmd.extend(["--detach", str(wt_path), self.ref])

        proc = self._git(*cmd)
        if proc.returncode != 0:
            # Older git versions may not support --reason with worktree add --lock
            if "--reason" in proc.stderr or "unknown option" in proc.stderr.lower():
                fallback_cmd = ["worktree", "add", "--lock"]
                if self.branch:
                    fallback_cmd.extend(["-b", self.branch, str(wt_path), self.ref])
                else:
                    fallback_cmd.extend(["--detach", str(wt_path), self.ref])
                proc = self._git(*fallback_cmd)
        if proc.returncode != 0:
            shutil.rmtree(parent, ignore_errors=True)
            self._parent_temp = None
            raise RuntimeError(f"git worktree add failed (exit {proc.returncode}): {proc.stderr.strip()}")

        self.path = wt_path
        self._created = True
        return wt_path

    def run(
        self,
        cmd: Sequence[str] | str,
        *,
        env: Mapping[str, str] | None = None,
        timeout: float = 60.0,
        shell: bool = False,
        inline_limit: int = DEFAULT_INLINE_LIMIT,
        preview_chars: int = DEFAULT_PREVIEW_CHARS,
        spill_dir: str | Path | None = None,
    ) -> dict[str, Any]:
        """Run *cmd* inside this isolated worktree using ``run_tree_safe``."""
        if not self._created or self.path is None:
            raise RuntimeError("IsolatedWorktree has not been created yet")
        merged_env = {"GIT_NO_REPLACE_OBJECTS": "1"}
        if env:
            merged_env.update({str(k): str(v) for k, v in env.items()})
        return run_tree_safe(
            cmd,
            cwd=self.path,
            env=merged_env,
            timeout=timeout,
            shell=shell,
            inline_limit=inline_limit,
            preview_chars=preview_chars,
            spill_dir=spill_dir,
        )

    def cleanup(self) -> None:
        wt_path = self.path
        parent = self._parent_temp
        self._created = False
        self.path = None
        self._parent_temp = None

        if wt_path is not None:
            try:
                self._git("worktree", "unlock", str(wt_path))
            except Exception:
                pass
            try:
                self._git("worktree", "remove", "--force", str(wt_path))
            except Exception:
                pass
            if wt_path.exists():
                shutil.rmtree(wt_path, ignore_errors=True)
            try:
                self._git("worktree", "prune")
            except Exception:
                pass

        if parent is not None and parent.exists():
            shutil.rmtree(parent, ignore_errors=True)

    def __enter__(self) -> Path:
        return self.create()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.cleanup()
