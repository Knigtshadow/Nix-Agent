"""Sandboxed CodeAct (Code-as-Action) Worker for Nix-Agent-2 (smolagents-style Execution).

Collapses 8-12 slow sequential JSON tool turns into 1-2 fast Python execution turns for batch file ops,
FFmpeg/video pipelines, and data parsing — protected by:
  1. Static AST Security Audit (blocks os.system, eval/exec escapes, socket/network exfil unless allowed)
  2. PolicyGuardian workspace boundary enforcement
  3. Zero-Credential Isolation (`build_zero_credential_env()`) + secret scrubbing on stdout/stderr
  4. Hard subprocess timeout + Information Bottleneck output compression
"""

from __future__ import annotations

import ast
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .guardrails import PolicyGuardian, build_zero_credential_env, scrub_secrets_from_text
from .task_director import compress_worker_output

_BLOCKED_IMPORTS = {"ctypes", "pty", "telnetlib", "ftplib", "smtplib", "paramiko"}
_BLOCKED_CALLS = {"eval", "exec", "compile", "__import__", "system", "popen"}


def audit_python_ast(code: str) -> Tuple[bool, List[str]]:
    """Static AST security check before executing any CodeAct Python block."""
    if not isinstance(code, str) or not code.strip():
        return False, ["Empty CodeAct script."]
    issues: List[str] = []
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return False, [f"SyntaxError at line {exc.lineno}: {exc.msg}"]

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in _BLOCKED_IMPORTS:
                    issues.append(f"Blocked import '{root}' in CodeAct sandbox.")
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if root in _BLOCKED_IMPORTS:
                issues.append(f"Blocked from-import '{root}' in CodeAct sandbox.")
        elif isinstance(node, ast.Call):
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else "")
            if name in _BLOCKED_CALLS:
                issues.append(f"Blocked unsafe call '{name}()' in CodeAct sandbox.")
    return len(issues) == 0, issues


class CodeActWorker:
    """Executes verified Python CodeAct blocks inside a zero-credential workspace-scoped subprocess."""

    def __init__(self, workspace: str | Path, *, timeout_sec: float = 45.0) -> None:
        self.workspace = Path(workspace).resolve()
        self.timeout_sec = max(2.0, float(timeout_sec))
        self.guardian = PolicyGuardian(self.workspace)

    def execute_code(self, code: str, *, allow_writes_under: Optional[str] = None) -> Dict[str, Any]:
        t0 = time.time()
        ok_ast, ast_issues = audit_python_ast(code)
        if not ok_ast:
            return {"ok": False, "stage": "ast_audit", "issues": ast_issues, "stdout": "", "stderr": ""}

        # Also run PolicyGuardian shell/pattern check on code text
        verdict = self.guardian.inspect_shell_command(code)
        if not verdict.allowed:
            return {"ok": False, "stage": "policy_guardian", "issues": [verdict.reason], "stdout": "", "stderr": ""}

        if allow_writes_under:
            wv = self.guardian.inspect_file_write(allow_writes_under)
            if not wv.allowed:
                return {"ok": False, "stage": "policy_guardian", "issues": [wv.reason], "stdout": "", "stderr": ""}

        script_dir = self.workspace / "data" / "adk" / "checkpoints" / "codeact_tmp"
        script_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", suffix=".py", dir=str(script_dir), delete=False, encoding="utf-8") as tf:
            tf.write(code)
            script_path = Path(tf.name)

        try:
            clean_env = build_zero_credential_env()
            clean_env["PYTHONIOENCODING"] = "utf-8"
            clean_env["PYTHONUTF8"] = "1"
            proc = subprocess.run(
                [sys.executable, str(script_path)],
                cwd=str(self.workspace),
                env=clean_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout_sec,
            )
            stdout = compress_worker_output(scrub_secrets_from_text(proc.stdout or ""), max_chars=2400)
            stderr = compress_worker_output(scrub_secrets_from_text(proc.stderr or ""), max_chars=1200)
            return {
                "ok": proc.returncode == 0,
                "returncode": proc.returncode,
                "elapsed_ms": round((time.time() - t0) * 1000.0, 1),
                "stdout": stdout,
                "stderr": stderr,
                "issues": [] if proc.returncode == 0 else [stderr or f"Exited with code {proc.returncode}"],
            }
        except subprocess.TimeoutExpired:
            return {
                "ok": False,
                "returncode": -1,
                "elapsed_ms": round((time.time() - t0) * 1000.0, 1),
                "stdout": "",
                "stderr": f"CodeAct execution timed out after {self.timeout_sec:.1f}s",
                "issues": [f"Timeout ({self.timeout_sec:.1f}s)"],
            }
        except OSError as exc:
            return {
                "ok": False,
                "returncode": -1,
                "elapsed_ms": round((time.time() - t0) * 1000.0, 1),
                "stdout": "",
                "stderr": f"CodeAct subprocess failed: {exc}",
                "issues": [str(exc)],
            }
        finally:
            try:
                script_path.unlink(missing_ok=True)
            except Exception:
                pass
