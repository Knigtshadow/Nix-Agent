"""Offline Local PC & Workspace Tool Runtime for Task Agent pro (stdlib only).

Executes real actions locally with zero cloud dependency and zero CMD popups:
- Filesystem: fs_read, fs_write, fs_edit (with rollback snapshots), fs_list, fs_search
- Shell: shell_exec (PowerShell / CMD / bash with CREATE_NO_WINDOW & policy checks)
- Verification: python_verify (py_compile + JSON + unittest), media_probe (ffprobe)
- Hardware: system_diagnostics (CPU cores, RAM, disk, NVIDIA GPU / NVENC)
- Blueprint: blueprint_apply (<orion_file>, <orion_edit>, <orion_cmd> offline executor)
- Memory: memory_save, memory_search (SQLite FTS5)
- Workspace Audit: workspace_audit (full repo map & language summary)
"""

from __future__ import annotations

import json
import os
import platform
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from policy import PolicyEngine
from store import TaskAgentStore

_WIN_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_MAX_GIT_DIFF_BYTES = 8192
_MAX_FS_TREE_BYTES = 65536
_SKIP_DIRS = frozenset({
    ".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".mypy_cache", ".pytest_cache"
})

_FILE_TAG_RE = re.compile(r"""<orion_file\s+[^>]*path\s*=\s*["']([^"']+)["'][^>]*>\s*\n?(.*?)\n?</orion_file>""", re.S | re.I)
_EDIT_TAG_RE = re.compile(
    r"""<orion_edit\s+[^>]*path\s*=\s*["']([^"']+)["'][^>]*>\s*<old>\n?(.*?)\n?</old>\s*<new>\n?(.*?)\n?</new>\s*</orion_edit>""",
    re.S | re.I,
)
_CMD_TAG_RE = re.compile(r"""<orion_cmd(?:\s+[^>]*cwd\s*=\s*["']([^"']*)["'][^>]*)?>\s*(.*?)\s*</orion_cmd>""", re.S | re.I)


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write bytes atomically using a same-directory temp file + fsync + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = tmp.name
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_path, str(path))
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _atomic_write_text(path: Path, content: str, encoding: str = "utf-8") -> None:
    _atomic_write_bytes(path, content.encode(encoding))


def _run_silent(cmd: List[str], *, cwd: Optional[Path] = None, timeout: int = 60) -> subprocess.CompletedProcess:
    kw: Dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "timeout": timeout,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if cwd:
        kw["cwd"] = str(cwd)
    if os.name == "nt":
        kw["creationflags"] = _WIN_NO_WINDOW
    return subprocess.run(cmd, **kw)


class ToolRuntime:
    """Policy-guarded offline tool registry & executor with rollback tracking."""

    def __init__(self, workspace: str | Path, policy: PolicyEngine, store: TaskAgentStore, timeout_sec: int = 90) -> None:
        self.workspace = Path(workspace).resolve()
        self.policy = policy
        self.store = store
        self.timeout_sec = max(5, int(timeout_sec))
        self._snap_lock = threading.RLock()
        self._rollback_snapshots: Dict[str, Dict[str, Optional[bytes]]] = {}
        self._handlers: Dict[str, Callable[[str, Dict[str, Any]], Dict[str, Any]]] = {
            "noop": self._tool_noop,
            "fs_list": self._tool_fs_list,
            "fs_read": self._tool_fs_read,
            "fs_write": self._tool_fs_write,
            "fs_edit": self._tool_fs_edit,
            "fs_patch": self._tool_fs_patch,
            "fs_search": self._tool_fs_search,
            "fs_tree": self._tool_fs_tree,
            "git_status_diff": self._tool_git_status_diff,
            "run_tests": self._tool_run_tests,
            "shell_exec": self._tool_shell_exec,
            "python_verify": self._tool_python_verify,
            "system_diagnostics": self._tool_system_diagnostics,
            "media_probe": self._tool_media_probe,
            "workspace_audit": self._tool_workspace_audit,
            "memory_save": self._tool_memory_save,
            "memory_search": self._tool_memory_search,
            "blueprint_apply": self._tool_blueprint_apply,
        }

    def list_tools(self) -> List[str]:
        return sorted(self._handlers.keys())

    def execute(self, task_id: str, tool: str, args: Dict[str, Any]) -> Dict[str, Any]:
        handler = self._handlers.get(tool)
        if not handler:
            return {"ok": False, "error": f"Unknown offline tool: {tool}"}
        t0 = time.time()
        try:
            res = handler(task_id, args or {})
            res["elapsed_ms"] = round((time.time() - t0) * 1000, 2)
            return res
        except Exception as exc:
            return {"ok": False, "error": str(exc), "elapsed_ms": round((time.time() - t0) * 1000, 2)}

    def _snapshot_file(self, task_id: str, path: Path) -> None:
        with self._snap_lock:
            snaps = self._rollback_snapshots.setdefault(task_id, {})
            key = str(path)
            if key in snaps:
                return
            if path.is_file():
                try:
                    snaps[key] = path.read_bytes()
                except OSError:
                    return
            else:
                snaps[key] = None

    def rollback_task(self, task_id: str) -> Dict[str, Any]:
        with self._snap_lock:
            snaps = self._rollback_snapshots.pop(task_id, {})
        restored: List[str] = []
        removed: List[str] = []
        for path_str, old_content in snaps.items():
            p = Path(path_str)
            try:
                if old_content is None:
                    if p.is_file():
                        p.unlink()
                        removed.append(path_str)
                else:
                    _atomic_write_bytes(p, old_content)
                    restored.append(path_str)
            except OSError:
                continue
        return {"ok": True, "restored": restored, "removed": removed}

    # -- Individual Tools --
    def _tool_noop(self, _task_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
        return {"ok": True, "note": str(args.get("note") or "noop completed")}

    def _tool_fs_list(self, _task_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
        ok, target, msg = self.policy.check_path(args.get("path") or ".")
        if not ok:
            return {"ok": False, "error": msg}
        if not target.is_dir():
            return {"ok": False, "error": f"Not a directory: {target}"}
        limit = max(1, int(args.get("limit") or 200))
        items = []
        for entry in sorted(target.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:limit]:
            try:
                st = entry.stat()
                items.append({
                    "name": entry.name,
                    "type": "dir" if entry.is_dir() else "file",
                    "size": 0 if entry.is_dir() else st.st_size,
                })
            except OSError:
                continue
        return {"ok": True, "path": str(target), "count": len(items), "items": items}

    def _tool_fs_read(self, _task_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
        raw_path = str(args.get("path") or "").strip()
        if not raw_path:
            return {"ok": False, "error": "path is required"}
        ok, target, msg = self.policy.check_path(raw_path)
        if not ok:
            return {"ok": False, "error": msg}
        if not target.is_file():
            return {"ok": False, "error": f"File not found: {target}"}
        max_chars = max(1, int(args.get("max_chars") or 20000))
        with target.open("rb") as fh:
            chunk = fh.read(max_chars * 4)
        if b"\x00" in chunk[:8192]:
            return {"ok": False, "error": f"Binary file cannot be read as text: {target.name}", "is_binary": True}
        raw = chunk.decode("utf-8", errors="replace")[:max_chars]
        sanitized, flags = self.policy.sanitize_untrusted_text(raw)
        return {"ok": True, "path": str(target), "bytes": target.stat().st_size, "content": sanitized, "ipi_flags": flags}

    def _tool_fs_write(self, task_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
        raw_path = str(args.get("path") or "").strip()
        if not raw_path:
            return {"ok": False, "error": "path is required"}
        ok, target, msg = self.policy.check_path(raw_path)
        if not ok:
            return {"ok": False, "error": msg}
        self._snapshot_file(task_id, target)
        content = str(args.get("content") or "")
        _atomic_write_text(target, content, encoding="utf-8")
        self.store.add_artifact(task_id, "file", target.name, str(target))
        return {"ok": True, "path": str(target), "bytes_written": len(content.encode("utf-8")), "written_files": [str(target)]}

    def _tool_fs_edit(self, task_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
        raw_path = str(args.get("path") or "").strip()
        if not raw_path:
            return {"ok": False, "error": "path is required"}
        ok, target, msg = self.policy.check_path(raw_path)
        if not ok:
            return {"ok": False, "error": msg}
        if not target.is_file():
            return {"ok": False, "error": f"File not found: {target}"}
        old_text = str(args.get("old_text") or "")
        new_text = str(args.get("new_text") or "")
        if not old_text:
            return {"ok": False, "error": "old_text is required"}
        raw_bytes = target.read_bytes()
        if b"\x00" in raw_bytes[:8192]:
            return {"ok": False, "error": f"Binary file cannot be edited as text: {target.name}", "is_binary": True}
        raw = raw_bytes.decode("utf-8", errors="replace")
        if old_text not in raw:
            return {"ok": False, "error": f"old_text not found in {target.name}"}
        self._snapshot_file(task_id, target)
        updated = raw.replace(old_text, new_text, 1)
        _atomic_write_text(target, updated, encoding="utf-8")
        self.store.add_artifact(task_id, "file_edit", target.name, str(target))
        return {"ok": True, "path": str(target), "written_files": [str(target)]}

    def _tool_fs_patch(self, task_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
        """Atomically apply an ordered list of {old_text, new_text} hunks to a single file."""
        raw_path = str(args.get("path") or "").strip()
        if not raw_path:
            return {"ok": False, "error": "path is required"}
        ok, target, msg = self.policy.check_path(raw_path)
        if not ok:
            return {"ok": False, "error": msg}
        if not target.is_file():
            return {"ok": False, "error": f"File not found: {target}"}
        hunks = args.get("hunks")
        if not isinstance(hunks, list) or not hunks:
            return {"ok": False, "error": "hunks must be a non-empty list of {old_text, new_text} objects"}
        raw_bytes = target.read_bytes()
        if b"\x00" in raw_bytes[:8192]:
            return {"ok": False, "error": f"Binary file cannot be patched as text: {target.name}", "is_binary": True}
        staged = raw_bytes.decode("utf-8", errors="replace")
        for idx, hunk in enumerate(hunks, start=1):
            if not isinstance(hunk, dict):
                return {"ok": False, "error": f"Hunk #{idx} must be an object (no changes written)", "failed_hunk": idx}
            old_text = hunk.get("old_text")
            if not isinstance(old_text, str) or not old_text:
                return {"ok": False, "error": f"Hunk #{idx} requires non-empty string old_text (no changes written)", "failed_hunk": idx}
            new_text = "" if hunk.get("new_text") is None else str(hunk.get("new_text"))
            if old_text not in staged:
                return {"ok": False, "error": f"Hunk #{idx} old_text not found in {target.name} (no changes written)", "failed_hunk": idx}
            staged = staged.replace(old_text, new_text) if hunk.get("replace_all") else staged.replace(old_text, new_text, 1)
        self._snapshot_file(task_id, target)
        _atomic_write_text(target, staged, encoding="utf-8")
        self.store.add_artifact(task_id, "file_patch", target.name, str(target), {"hunks_applied": len(hunks)})
        return {
            "ok": True,
            "path": str(target),
            "hunks_applied": len(hunks),
            "bytes_written": len(staged.encode("utf-8")),
            "written_files": [str(target)],
        }

    def _tool_fs_search(self, _task_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
        query = str(args.get("query") or "").strip()
        if not query:
            return {"ok": False, "error": "query is required"}
        ok, root, msg = self.policy.check_path(args.get("path") or ".")
        if not ok:
            return {"ok": False, "error": msg}
        max_hits = int(args.get("max_hits") or 40)
        q_low = query.lower()
        hits: List[Dict[str, Any]] = []
        scanned = 0
        for p in root.rglob("*"):
            if any(part in _SKIP_DIRS for part in p.parts):
                continue
            ok_p, resolved_p, _ = self.policy.check_path(p)
            if not ok_p:
                continue
            try:
                if not resolved_p.is_file() or resolved_p.stat().st_size > 1_048_576:
                    continue
                raw_bytes = resolved_p.read_bytes()
            except OSError:
                continue
            if b"\x00" in raw_bytes[:8192]:
                continue
            scanned += 1
            if scanned > 1500:
                break
            text = raw_bytes.decode("utf-8", errors="ignore")
            if q_low in text.lower():
                for lineno, line in enumerate(text.splitlines(), start=1):
                    if q_low in line.lower():
                        hits.append({"path": str(p), "line": lineno, "preview": line.strip()[:160]})
                        if len(hits) >= max_hits:
                            return {"ok": True, "query": query, "scanned": scanned, "hits": hits}
        return {"ok": True, "query": query, "scanned": scanned, "hits": hits}

    def _tool_fs_tree(self, _task_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
        """Generate a bounded, symlink-safe directory tree enforcing policy.check_path on every entry."""
        ok, root, msg = self.policy.check_path(args.get("path") or ".")
        if not ok:
            return {"ok": False, "error": msg}
        if not root.is_dir():
            return {"ok": False, "error": f"Not a directory: {root}"}

        raw_depth = args.get("max_depth")
        max_depth = max(0, min(20, int(3 if raw_depth is None else raw_depth)))
        raw_max = args.get("max_entries")
        max_entries = max(1, min(5000, int(200 if raw_max is None else raw_max)))

        lines: List[str] = [f"{root.name or str(root)}/"]
        entries = 0
        truncated = False
        trunc_reason = ""
        total_bytes = len(lines[0].encode("utf-8"))
        visited_dirs = {root}

        def _walk(current: Path, prefix: str, depth: int) -> None:
            nonlocal entries, truncated, trunc_reason, total_bytes
            if depth > max_depth or truncated:
                return
            try:
                raw_children = list(current.iterdir())
            except OSError:
                return
            safe_children: List[Tuple[Path, Path, bool]] = []
            for child in raw_children:
                if child.name in _SKIP_DIRS:
                    continue
                ok_c, resolved_c, _ = self.policy.check_path(child)
                if not ok_c:
                    continue
                try:
                    is_dir = resolved_c.is_dir()
                except OSError:
                    continue
                safe_children.append((child, resolved_c, is_dir))
            safe_children.sort(key=lambda item: (not item[2], item[0].name.lower()))
            for idx, (child, resolved_c, is_dir) in enumerate(safe_children):
                if entries >= max_entries:
                    truncated = True
                    trunc_reason = f"truncated at {max_entries} entries"
                    return
                is_last = idx == len(safe_children) - 1
                connector = "└── " if is_last else "├── "
                label = f"{child.name}/" if is_dir else child.name
                line = f"{prefix}{connector}{label}"
                line_bytes = len(line.encode("utf-8")) + 1
                if total_bytes + line_bytes > _MAX_FS_TREE_BYTES - 64:
                    truncated = True
                    trunc_reason = f"truncated at {_MAX_FS_TREE_BYTES} bytes"
                    return
                lines.append(line)
                total_bytes += line_bytes
                entries += 1
                if is_dir and depth < max_depth and resolved_c not in visited_dirs:
                    visited_dirs.add(resolved_c)
                    extension = "    " if is_last else "│   "
                    _walk(resolved_c, prefix + extension, depth + 1)
                    if truncated:
                        return

        _walk(root, "", 1)
        if truncated:
            lines.append(f"... ({trunc_reason or f'truncated at {max_entries} entries'})")
        return {
            "ok": True, "path": str(root), "max_depth": max_depth,
            "max_entries": max_entries, "entries": entries, "truncated": truncated,
            "tree": "\n".join(lines),
        }

    def _tool_git_status_diff(self, _task_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
        """Safe read-only Git repository inspector (status, diff --stat, optional bounded diff)."""
        ok, target, msg = self.policy.check_path(args.get("path") or ".")
        if not ok:
            return {"ok": False, "error": msg}
        if not target.is_dir():
            return {"ok": False, "error": f"Not a directory: {target}"}

        raw_file = args.get("file")
        rel_file: Optional[str] = None
        if raw_file is not None and str(raw_file).strip() != "":
            file_str = str(raw_file).strip()
            if "\x00" in file_str:
                return {"ok": False, "error": "Path contains null byte"}
            fp = Path(file_str)
            check_target: str | Path = fp if fp.is_absolute() else (target / fp)
            ok_f, resolved_f, msg_f = self.policy.check_path(check_target)
            if not ok_f:
                return {"ok": False, "error": msg_f}
            try:
                rel_file = str(resolved_f.relative_to(target))
            except ValueError:
                rel_file = str(resolved_f)
            if rel_file.startswith("-"):
                return {"ok": False, "error": "Invalid file path: leading '-' is not allowed"}

        if not shutil.which("git"):
            return {"ok": False, "error": "git not found on PATH"}

        include_diff = bool(args.get("include_diff", False))
        git_timeout = max(5, min(self.timeout_sec, 30))
        try:
            pr_check = _run_silent(["git", "rev-parse", "--is-inside-work-tree"], cwd=target, timeout=git_timeout)
            if pr_check.returncode != 0 or pr_check.stdout.strip().lower() != "true":
                return {"ok": False, "error": f"Not a git repository: {target}"}
            pr_status = _run_silent(["git", "status", "--short", "--branch"], cwd=target, timeout=git_timeout)
            if pr_status.returncode != 0:
                return {"ok": False, "error": self.policy.scrub_secrets((pr_status.stderr or "git status failed").strip()[:500])}
            pr_stat = _run_silent(["git", "diff", "--stat"], cwd=target, timeout=git_timeout)
            if pr_stat.returncode != 0:
                return {"ok": False, "error": self.policy.scrub_secrets((pr_stat.stderr or "git diff --stat failed").strip()[:500])}
            diff_text = ""
            diff_truncated = False
            if include_diff:
                diff_cmd = ["git", "diff", "--", rel_file] if rel_file is not None else ["git", "diff"]
                pr_diff = _run_silent(diff_cmd, cwd=target, timeout=git_timeout)
                if pr_diff.returncode != 0:
                    return {"ok": False, "error": self.policy.scrub_secrets((pr_diff.stderr or "git diff failed").strip()[:500])}
                scrubbed_diff = self.policy.scrub_secrets(pr_diff.stdout or "")
                diff_bytes = scrubbed_diff.encode("utf-8")
                if len(diff_bytes) > _MAX_GIT_DIFF_BYTES:
                    diff_text = diff_bytes[:_MAX_GIT_DIFF_BYTES].decode("utf-8", errors="ignore")
                    diff_truncated = True
                else:
                    diff_text = scrubbed_diff
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": f"git command timed out after {git_timeout}s"}
        except OSError as exc:
            return {"ok": False, "error": f"git execution failed: {exc}"}

        return {
            "ok": True, "path": str(target), "file": rel_file,
            "status": self.policy.scrub_secrets((pr_status.stdout or "").rstrip()),
            "diff_stat": self.policy.scrub_secrets((pr_stat.stdout or "").rstrip()),
            "diff": diff_text, "diff_truncated": diff_truncated,
        }

    def _tool_run_tests(self, _task_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
        """Run local Python unittest discovery with policy checks, timeout handling, and secret scrubbing."""
        ok, target, msg = self.policy.check_path(args.get("path") or ".")
        if not ok:
            return {"ok": False, "passed": False, "error": msg}
        if not target.is_dir():
            return {"ok": False, "passed": False, "error": f"Not a directory: {target}"}

        pattern = str(args.get("pattern") or "test_*.py").strip() or "test_*.py"
        if "\x00" in pattern or pattern.startswith("-") or "/" in pattern or "\\" in pattern:
            return {"ok": False, "passed": False, "error": "Invalid test pattern"}

        raw_timeout = args.get("timeout")
        timeout = max(1, min(self.timeout_sec, int(60 if raw_timeout is None else raw_timeout)))
        cmd = [sys.executable, "-m", "unittest", "discover", "-s", str(target), "-p", pattern, "-v"]
        try:
            pr = _run_silent(cmd, cwd=target, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raw_out = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            raw_err = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            return {
                "ok": False, "passed": False, "returncode": -1, "timed_out": True,
                "summary_line": f"Timed out after {timeout}s", "error": f"Tests timed out after {timeout}s",
                "path": str(target), "pattern": pattern,
                "stdout": self.policy.scrub_secrets(raw_out[-8000:]),
                "stderr": self.policy.scrub_secrets(raw_err[-8000:]),
            }

        scrubbed_out = self.policy.scrub_secrets(pr.stdout[-8000:])
        scrubbed_err = self.policy.scrub_secrets(pr.stderr[-8000:])
        err_lines = [ln.strip() for ln in scrubbed_err.splitlines() if ln.strip()]
        ran_line = next((ln for ln in reversed(err_lines) if ln.startswith("Ran ") and " test" in ln), "")
        status_line = err_lines[-1] if err_lines else ""
        if ran_line and status_line and ran_line != status_line:
            summary_line = f"{ran_line} — {status_line}"
        elif status_line:
            summary_line = status_line
        else:
            out_lines = [ln.strip() for ln in scrubbed_out.splitlines() if ln.strip()]
            summary_line = out_lines[-1] if out_lines else f"exit code {pr.returncode}"

        passed = pr.returncode == 0
        return {
            "ok": passed, "passed": passed, "returncode": pr.returncode, "timed_out": False,
            "summary_line": summary_line, "path": str(target), "pattern": pattern,
            "stdout": scrubbed_out, "stderr": scrubbed_err,
        }

    def _tool_shell_exec(self, _task_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
        command = str(args.get("command") or "").strip()
        ok_cmd, msg_cmd = self.policy.check_command(command)
        if not ok_cmd:
            return {"ok": False, "error": msg_cmd}
        ok_cwd, cwd, msg_cwd = self.policy.check_path(args.get("cwd") or ".")
        if not ok_cwd:
            return {"ok": False, "error": msg_cwd}
        shell = str(args.get("shell") or ("powershell" if os.name == "nt" else "bash")).lower()
        timeout = max(1, min(self.timeout_sec, int(args.get("timeout") or self.timeout_sec)))
        if os.name == "nt":
            if shell == "cmd":
                argv = ["cmd.exe", "/c", command]
            else:
                argv = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command]
        else:
            argv = ["bash", "-lc", command]
        try:
            pr = _run_silent(argv, cwd=cwd, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raw_out = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            raw_err = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            return {
                "ok": False,
                "timed_out": True,
                "returncode": -1,
                "shell": shell,
                "cwd": str(cwd),
                "error": f"Command timed out after {timeout}s",
                "stdout": self.policy.scrub_secrets(raw_out[-8000:]),
                "stderr": self.policy.scrub_secrets(raw_err[-4000:]),
            }
        return {
            "ok": pr.returncode == 0,
            "returncode": pr.returncode,
            "shell": shell,
            "cwd": str(cwd),
            "stdout": self.policy.scrub_secrets(pr.stdout[-8000:]),
            "stderr": self.policy.scrub_secrets(pr.stderr[-4000:]),
        }

    def _tool_python_verify(self, _task_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
        raw_files = args.get("files")
        if isinstance(raw_files, str):
            files = [raw_files] if raw_files.strip() else []
        else:
            files = list(raw_files or [])
        if not files and args.get("path"):
            files = [args["path"]]
        if not files:
            return {"ok": False, "passed": False, "checked": [], "issues": ["No files specified for verification"]}
        checked: List[str] = []
        issues: List[str] = []
        for raw in files:
            ok, p, msg = self.policy.check_path(raw)
            if not ok:
                issues.append(msg)
                continue
            if not p.is_file():
                issues.append(f"Missing file: {p}")
                continue
            if p.stat().st_size == 0:
                issues.append(f"Empty file: {p}")
                continue
            if p.suffix.lower() == ".py":
                try:
                    py_compile.compile(str(p), doraise=True)
                except py_compile.PyCompileError as exc:
                    issues.append(f"Python syntax error in {p.name}: {exc.msg}")
                    continue
            elif p.suffix.lower() == ".json":
                try:
                    json.loads(p.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
                    issues.append(f"Invalid JSON in {p.name}: {exc}")
                    continue
            checked.append(str(p))
        return {"ok": not issues, "passed": not issues, "checked": checked, "issues": issues}

    def _tool_system_diagnostics(self, _task_id: str, _args: Dict[str, Any]) -> Dict[str, Any]:
        info: Dict[str, Any] = {
            "ok": True,
            "hostname": platform.node(),
            "os": f"{platform.system()} {platform.release()}",
            "python": platform.python_version(),
            "cpu_cores": os.cpu_count() or 4,
            "workspace": str(self.workspace),
            "ffmpeg": bool(shutil.which("ffmpeg")),
            "ffprobe": bool(shutil.which("ffprobe")),
            "gpu": "none",
            "has_nvenc": False,
        }
        try:
            du = shutil.disk_usage(str(self.workspace))
            info["disk_free_gb"] = round(du.free / (1024 ** 3), 2)
            info["disk_total_gb"] = round(du.total / (1024 ** 3), 2)
        except OSError:
            pass
        if shutil.which("nvidia-smi"):
            try:
                pr = _run_silent(
                    ["nvidia-smi", "--query-gpu=name,memory.total,memory.free,driver_version", "--format=csv,noheader"],
                    timeout=8,
                )
                if pr.returncode == 0 and pr.stdout.strip():
                    info["gpu"] = pr.stdout.strip().splitlines()[0]
                    info["has_nvenc"] = True
            except Exception:
                pass
        return info

    def _tool_media_probe(self, _task_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
        ok, target, msg = self.policy.check_path(args.get("path") or "")
        if not ok:
            return {"ok": False, "error": msg}
        if not target.is_file():
            return {"ok": False, "error": f"Media file not found: {target}"}
        if not shutil.which("ffprobe"):
            return {"ok": False, "error": "ffprobe not found on PATH"}
        pr = _run_silent(
            ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(target)],
            timeout=20,
        )
        if pr.returncode != 0:
            return {"ok": False, "error": pr.stderr.strip()[:300]}
        meta = json.loads(pr.stdout or "{}")
        streams = meta.get("streams") or []
        v = next((s for s in streams if s.get("codec_type") == "video"), None)
        a = next((s for s in streams if s.get("codec_type") == "audio"), None)
        return {
            "ok": True,
            "path": str(target),
            "duration_sec": round(float(meta.get("format", {}).get("duration") or 0.0), 2),
            "video": {"codec": v.get("codec_name"), "width": v.get("width"), "height": v.get("height"), "sar": v.get("sample_aspect_ratio")} if v else None,
            "audio": {"codec": a.get("codec_name"), "sample_rate": a.get("sample_rate"), "channels": a.get("channels")} if a else None,
        }

    def _tool_workspace_audit(self, task_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
        ok, root, msg = self.policy.check_path(args.get("path") or ".")
        if not ok:
            return {"ok": False, "error": msg}
        ext_counts: Dict[str, int] = {}
        top_dirs: List[str] = []
        total_files = 0
        for item in sorted(root.iterdir()):
            if item.name in _SKIP_DIRS or item.name.startswith("."):
                continue
            ok_item, resolved_item, _ = self.policy.check_path(item)
            if not ok_item:
                continue
            if resolved_item.is_dir():
                top_dirs.append(item.name)
            else:
                total_files += 1
                ext = item.suffix.lower() or "(no ext)"
                ext_counts[ext] = ext_counts.get(ext, 0) + 1
        for d in top_dirs[:20]:
            if total_files >= 2500:
                break
            for sub in (root / d).rglob("*"):
                if any(part in _SKIP_DIRS for part in sub.parts):
                    continue
                ok_sub, resolved_sub, _ = self.policy.check_path(sub)
                if not ok_sub:
                    continue
                if resolved_sub.is_file():
                    total_files += 1
                    ext = sub.suffix.lower() or "(no ext)"
                    ext_counts[ext] = ext_counts.get(ext, 0) + 1
                    if total_files >= 2500:
                        break
        top_exts = dict(sorted(ext_counts.items(), key=lambda kv: kv[1], reverse=True)[:12])
        report = {
            "workspace": str(root),
            "total_files": total_files,
            "top_dirs": top_dirs[:20],
            "extensions": top_exts,
        }
        if args.get("save_report"):
            ok_rep, out_path, msg_rep = self.policy.check_path(args["save_report"])
            if not ok_rep:
                return {"ok": False, "error": msg_rep}
            self._snapshot_file(task_id, out_path)
            _atomic_write_text(out_path, json.dumps(report, indent=2), encoding="utf-8")
            self.store.add_artifact(task_id, "audit_report", out_path.name, str(out_path))
            report["report_path"] = str(out_path)
        return {"ok": True, **report}

    def _tool_memory_save(self, _task_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
        key = str(args.get("key") or "").strip()
        content = str(args.get("content") or "").strip()
        if not key or not content:
            return {"ok": False, "error": "key and content are required"}
        mid = self.store.save_memory(key, content, namespace=str(args.get("namespace") or "general"), tags=args.get("tags") or [])
        return {"ok": True, "memory_id": mid, "key": key}

    def _tool_memory_search(self, _task_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
        raw_lim = args.get("limit")
        lim = 10 if raw_lim is None else int(raw_lim)
        raw_tags = args.get("tags")
        tags = list(raw_tags) if isinstance(raw_tags, (list, tuple)) else None
        hits = self.store.search_memory(
            str(args.get("query") or ""),
            namespace=args.get("namespace"),
            limit=lim,
            tags=tags,
        )
        return {"ok": True, "count": len(hits), "matches": hits}

    def _tool_blueprint_apply(self, task_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
        """Parse and apply <orion_file>, <orion_edit>, and <orion_cmd> blocks offline."""
        raw = str(args.get("blueprint") or "")
        written: List[str] = []
        cmds: List[Dict[str, Any]] = []
        errors: List[str] = []

        file_matches = list(_FILE_TAG_RE.finditer(raw))
        edit_matches = list(_EDIT_TAG_RE.finditer(raw))
        cmd_matches = list(_CMD_TAG_RE.finditer(raw))

        for tag, matches in (("orion_file", file_matches), ("orion_edit", edit_matches), ("orion_cmd", cmd_matches)):
            opens = len(re.findall(rf"<{tag}\b", raw, re.I))
            closes = len(re.findall(rf"</{tag}\s*>", raw, re.I))
            if opens != closes or opens != len(matches):
                errors.append(f"Malformed or unclosed <{tag}> tag(s): {opens} open, {closes} close, {len(matches)} valid")
            for m in matches:
                if re.search(rf"<{tag}\b", m.group(0)[1:], re.I):
                    errors.append(f"Nested or unclosed <{tag}> tag detected")

        if errors:
            return {"ok": False, "written_files": written, "commands": cmds, "errors": errors}
        if not (file_matches or edit_matches or cmd_matches):
            return {"ok": False, "written_files": written, "commands": cmds, "errors": ["No valid blueprint tags found"]}

        for m in file_matches:
            res = self._tool_fs_write(task_id, {"path": m.group(1).strip(), "content": m.group(2)})
            if res.get("ok"):
                written.append(res["path"])
            else:
                errors.append(res.get("error", "write failed"))

        for m in edit_matches:
            res = self._tool_fs_edit(task_id, {"path": m.group(1).strip(), "old_text": m.group(2), "new_text": m.group(3)})
            if res.get("ok"):
                written.append(res["path"])
            else:
                errors.append(res.get("error", "edit failed"))

        for m in cmd_matches:
            res = self._tool_shell_exec(task_id, {"cwd": m.group(1) or ".", "command": m.group(2).strip()})
            cmds.append(res)
            if not res.get("ok"):
                errors.append(res.get("error") or res.get("stderr") or "command failed")

        return {"ok": not errors, "written_files": written, "commands": cmds, "errors": errors}
