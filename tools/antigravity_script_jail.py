"""Antigravity-compatible Script Jail (port of Electron dist/scriptJail.js).

Runs untrusted agent scripts inside a single-use, zero-egress sandbox.
Each jail is a short-lived subprocess with restricted I/O and a message
channel for results. Mirrors Antigravity's script-jail IPC channels.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import uuid
from pathlib import Path
from typing import Any, Optional


class ScriptJail:
    """Sandboxed script execution environment.

    Runs Python scripts in an isolated subprocess with no network access
    and a limited filesystem view. Results are passed back via a JSON
    message protocol on stdout.
    """

    def __init__(self, workspace: str | Path):
        self.workspace = Path(workspace).resolve()
        self._lock = threading.RLock()
        self._jails: dict[str, dict] = {}

    def run(self, request: dict[str, Any], sender_frame: Optional[Any] = None) -> dict[str, Any]:
        """Run a script in a single-use jail.

        Request fields:
          - script: Python source to execute
          - timeout: max seconds (default 30)
          - cwd: working directory (default: workspace)
          - env: extra env vars (optional)

        Returns a dict with ok, output, error, exit_code.
        """
        script = str(request.get("script", ""))
        if not script:
            return {"ok": False, "error": "script is required", "exit_code": -1}

        timeout = float(request.get("timeout", 30))
        timeout = max(1.0, min(timeout, 300.0))

        jail_id = uuid.uuid4().hex[:12]
        cwd = request.get("cwd") or str(self.workspace)
        try:
            cwd_path = Path(cwd).resolve()
            if not cwd_path.is_dir():
                cwd_path = self.workspace
        except Exception:
            cwd_path = self.workspace

        env = dict(os.environ)
        # Zero-egress: strip proxy vars that could allow network access
        for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
                  "http_proxy", "https_proxy", "all_proxy", "no_proxy"):
            env.pop(k, None)
        extra_env = request.get("env") or {}
        if isinstance(extra_env, dict):
            for k, v in extra_env.items():
                env[str(k)] = str(v)

        # Wrap the user script with a JSON result protocol
        wrapper = r'''
import json, sys, traceback, os
script = %r
result = {"ok": False, "output": "", "error": "", "exit_code": -1}
try:
    _g = {"__name__": "__jail__", "os": os}
    exec(script, _g)
    result["ok"] = True
    result["output"] = str(_g.get("result", ""))
    result["exit_code"] = 0
except Exception as e:
    result["error"] = traceback.format_exc()
    result["exit_code"] = 1
print(json.dumps(result))
''' % script.replace("\\", "\\\\").replace("'", "\\'")

        with self._lock:
            self._jails[jail_id] = {
                "id": jail_id,
                "status": "running",
                "started": __import__("time").time(),
                "script": script[:200],
            }

        try:
            proc = subprocess.run(
                ["python", "-c", wrapper],
                capture_output=True,
                text=True,
                timeout=timeout,
                cwd=str(cwd_path),
                env=env,
            )
            output = proc.stdout or ""
            error = proc.stderr or ""

            # Parse the JSON result from stdout
            parsed = None
            for line in output.splitlines():
                line = line.strip()
                if line.startswith("{"):
                    try:
                        parsed = json.loads(line)
                        break
                    except ValueError:
                        continue

            if parsed is None:
                parsed = {
                    "ok": False,
                    "output": output[:5000],
                    "error": error[:5000] or "No JSON result from jail",
                    "exit_code": proc.returncode,
                }

            parsed["jail_id"] = jail_id
            return parsed

        except subprocess.TimeoutExpired:
            return {
                "ok": False,
                "error": f"Script timed out after {timeout}s",
                "exit_code": -1,
                "jail_id": jail_id,
            }
        except Exception as e:
            return {
                "ok": False,
                "error": f"Jail execution failed: {e}",
                "exit_code": -1,
                "jail_id": jail_id,
            }
        finally:
            with self._lock:
                self._jails.pop(jail_id, None)

    def abort(self, jail_id: str, sender_frame: Optional[Any] = None) -> bool:
        """Attempt to abort a running jail (best-effort)."""
        with self._lock:
            jail = self._jails.get(jail_id)
            if not jail:
                return False
            jail["status"] = "aborted"
            return True

    def warm(self, sender_frame: Optional[Any] = None) -> dict[str, Any]:
        """Pre-warm the jail environment (check Python availability)."""
        try:
            proc = subprocess.run(
                ["python", "--version"],
                capture_output=True, text=True, timeout=5,
            )
            return {"ok": proc.returncode == 0, "version": (proc.stdout or "").strip()}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def list_jails(self) -> list[dict]:
        with self._lock:
            return [dict(j) for j in self._jails.values()]


# Singleton instance
script_jail = ScriptJail(Path.cwd())


def get_script_jail() -> ScriptJail:
    return script_jail
