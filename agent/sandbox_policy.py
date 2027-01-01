"""Orion — Command Sandbox Policy Engine (stdlib only).

Evaluates shell commands before execution:
  - When `sandbox_enabled=True`:
      * Enforces workspace boundary (clamps `effective_cwd` inside `workspace_root`).
      * Blocks destructive / privileged / system-level commands (`rm -rf /`,
        `format`, `diskpart`, `reg delete`, `net user`, `bcdedit`, `shutdown`, etc.).
      * Blocks writes or deletions targeting `C:\\Windows` (or other OS/system paths)
        or any path resolving outside `workspace_root` via `Out-File`, `Set-Content`,
        `Add-Content`, `Remove-Item`, `Clear-Content`, `Move-Item`, `Copy-Item`,
        `New-Item`, `del`, `rmdir`, `rm`, or shell redirection (`>`, `>>`).
      * Injects `ORION_SANDBOX=1` and `ORION_SANDBOX_ROOT=<workspace_root>`.
  - When `sandbox_enabled=False`:
      * Allows full unrestricted host shell execution.
      * Injects `ORION_SANDBOX=0`.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

# Patterns for destructive or privileged system-level commands blocked in sandbox mode
_DESTRUCTIVE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"(?i)(?:^|[;&|]\s*)rm\s+(?:-[a-zA-Z]*[rf][a-zA-Z]*\s+)*(?:-[a-zA-Z]*[rf][a-zA-Z]*\s+)?(?:/\*?(?:\s|$)|~(?:/|\s|$)|[A-Za-z]:[/\\]?\s*$|[A-Za-z]:[/\\]\*|\.\.[/\\]\.\.)",
        ),
        "Destructive recursive deletion (`rm -rf` on root/parent/system path) is blocked in sandbox mode.",
    ),
    (
        re.compile(r"(?i)(?:^|[;&|]\s*)(?:format(?:\.com|\.exe)?\s+[A-Za-z]:|format-volume\b)"),
        "Disk formatting (`format` / `Format-Volume`) is blocked in sandbox mode.",
    ),
    (
        re.compile(r"(?i)(?:^|[;&|]\s*)format\b(?=\s+(?:/[a-zA-Z0-9:]+|[A-Za-z]:)|\s*$)"),
        "Disk formatting (`format`) is blocked in sandbox mode.",
    ),
    (
        re.compile(r"(?i)(?:^|[;&|]\s*)diskpart(?:\.exe)?\b"),
        "Disk partitioning (`diskpart`) is blocked in sandbox mode.",
    ),
    (
        re.compile(r"(?i)(?:^|[;&|]\s*)reg(?:\.exe)?\s+(?:delete|add|import|restore|save)\b"),
        "Windows Registry modification (`reg delete`/`add`) is blocked in sandbox mode.",
    ),
    (
        re.compile(r"(?i)(?:^|[;&|]\s*)net(?:\.exe)?\s+(?:user|localgroup|accounts|stop|share)\b"),
        "System account/service management (`net user` / `net localgroup`) is blocked in sandbox mode.",
    ),
    (
        re.compile(r"(?i)(?:^|[;&|]\s*)bcdedit(?:\.exe)?\b"),
        "Boot configuration modification (`bcdedit`) is blocked in sandbox mode.",
    ),
    (
        re.compile(r"(?i)(?:^|[;&|]\s*)(?:shutdown(?:\.exe)?|restart-computer|stop-computer)\b"),
        "System power/shutdown commands (`shutdown`) are blocked in sandbox mode.",
    ),
    (
        re.compile(r"(?i)(?:^|[;&|]\s*)(?:vssadmin\s+delete|wmic\s+shadowcopy\s+delete|cipher\s+/w|takeown\b|icacls\s+[A-Za-z]:\\Windows)"),
        "Destructive system administration command is blocked in sandbox mode.",
    ),
]

# Protected OS / system directory prefixes (case-insensitive)
_SYSTEM_PATH_RE = re.compile(
    r"(?i)(?:[A-Za-z]:[/\\](?:Windows|Program Files(?: \(x86\))?|ProgramData|System32|Boot|Recovery)\b|"
    r"%(?:WINDIR|SYSTEMROOT|PROGRAMFILES|PROGRAMDATA)%|\$env:(?:WINDIR|SystemRoot|ProgramFiles|ProgramData)\b|"
    r"(?:^|[\s'\"(=])/(?:etc|usr|bin|sbin|boot|dev|proc|sys|root)(?:/|$|[\s'\"]))"
)

# PowerShell / shell write & delete operations whose target paths must stay inside workspace_root
_PS_WRITE_CMD_RE = re.compile(
    r"(?i)\b(?:Out-File|Set-Content|Add-Content|Remove-Item|Clear-Content|Move-Item|Copy-Item|New-Item|Rename-Item|del|erase|rd|rmdir|ri|rm)\b"
)

# Explicit parameter-based path extraction: -Path, -LiteralPath, -FilePath, -Destination
_PARAM_PATH_RE = re.compile(
    r"(?i)-(?:LiteralPath|FilePath|Destination|Path)\s+(?:\"([^\"]+)\"|'([^']+)'|([^\s;|&]+))"
)

# Positional path argument immediately following a write/delete cmdlet (skipping flags)
_CMD_SEGMENT_SPLIT_RE = re.compile(r"\s*(?:&&|\|\||;|\|)\s*")

# Shell output redirection: > path or >> path (excluding 2>&1 / >&2)
_REDIR_PATH_RE = re.compile(
    r"(?:^|[^0-9&])(?:>>?|2>>?|1>>?)\s*(?!&\d)(?:\"([^\"]+)\"|'([^']+)'|([^\s;|&]+))"
)

# Absolute Windows path or UNC path anywhere in a write/delete segment
_ABS_WIN_PATH_RE = re.compile(r"(?:\"([A-Za-z]:[/\\][^\"]*)\"|'([A-Za-z]:[/\\][^']*)'|([A-Za-z]:[/\\][^\s;|&\"']+)|(\\\\[^\s;|&\"']+))")


def _resolve_dir(path_str: str, fallback: Path) -> Path:
    raw = (path_str or "").strip()
    if not raw:
        return fallback
    try:
        return Path(os.path.expandvars(raw)).expanduser().resolve()
    except Exception:  # noqa: BLE001
        return fallback


def _is_within_workspace(target: Path, workspace_root: Path) -> bool:
    try:
        t_norm = os.path.normcase(str(target.resolve()))
        w_norm = os.path.normcase(str(workspace_root.resolve()))
        return os.path.commonpath([t_norm, w_norm]) == w_norm
    except Exception:  # noqa: BLE001
        return False


def _resolve_candidate_path(raw_path: str, effective_cwd: Path) -> Path | None:
    cand = (raw_path or "").strip().strip("\"'")
    if not cand or cand.startswith("-") or cand.startswith("$") and not cand.lower().startswith("$env:"):
        return None
    # Expand Windows/POSIX env vars like %WINDIR% or $env:SystemRoot
    expanded = os.path.expandvars(cand)
    m_env = re.match(r"(?i)^\$env:([A-Za-z0-9_]+)(.*)$", expanded)
    if m_env:
        env_val = os.environ.get(m_env.group(1), "")
        if env_val:
            expanded = env_val + m_env.group(2)
    try:
        p = Path(expanded).expanduser()
        if not p.is_absolute():
            p = effective_cwd / p
        return p.resolve()
    except Exception:  # noqa: BLE001
        return None


def _extract_write_target_paths(segment: str) -> list[str]:
    targets: list[str] = []

    # 1. Explicit -Path / -FilePath / -LiteralPath / -Destination parameters
    for m in _PARAM_PATH_RE.finditer(segment):
        val = next((g for g in m.groups() if g), "")
        if val:
            targets.append(val)

    # 2. Shell redirections (> / >>)
    for m in _REDIR_PATH_RE.finditer(segment):
        val = next((g for g in m.groups() if g), "")
        if val:
            targets.append(val)

    # 3. If segment uses a write/delete command, extract absolute paths and positional args
    if _PS_WRITE_CMD_RE.search(segment):
        for m in _ABS_WIN_PATH_RE.finditer(segment):
            val = next((g for g in m.groups() if g), "")
            if val:
                targets.append(val)

        # Also check positional token after the command name (e.g. `Remove-Item ../secret.txt` or `Out-File ..\out.txt`)
        m_cmd = _PS_WRITE_CMD_RE.search(segment)
        if m_cmd:
            tail = segment[m_cmd.end():].strip()
            tokens = re.findall(r"\"([^\"]+)\"|'([^']+)'|(\S+)", tail)
            skip_next = False
            for tup in tokens:
                tok = next((g for g in tup if g), "")
                if not tok:
                    continue
                if skip_next:
                    skip_next = False
                    continue
                if tok.startswith("-"):
                    # Flags that take a non-path value like -Encoding UTF8 or -Value "..."
                    if tok.lower() in ("-encoding", "-value", "-width", "-itemtype", "-filter", "-include", "-exclude"):
                        skip_next = True
                    continue
                targets.append(tok)
                break

    return targets


def evaluate_command(
    command: str,
    cwd: str,
    workspace_root: str,
    sandbox_enabled: bool,
) -> dict[str, Any]:
    """Evaluate whether a shell command is permitted under the current sandbox policy."""
    ws_root = _resolve_dir(workspace_root, Path.cwd().resolve())
    requested_cwd = _resolve_dir(cwd, ws_root)

    if not sandbox_enabled:
        return {
            "allowed": True,
            "sandboxed": False,
            "reason": "Sandbox disabled; full unrestricted host shell execution allowed.",
            "env_overrides": {"ORION_SANDBOX": "0"},
            "effective_cwd": str(requested_cwd),
        }

    # Clamp effective_cwd strictly inside workspace_root
    effective_cwd = requested_cwd if _is_within_workspace(requested_cwd, ws_root) else ws_root
    env_overrides = {
        "ORION_SANDBOX": "1",
        "ORION_SANDBOX_ROOT": str(ws_root),
    }

    cmd_text = (command or "").strip()
    if not cmd_text:
        return {
            "allowed": True,
            "sandboxed": True,
            "reason": "Empty command permitted within workspace sandbox.",
            "env_overrides": env_overrides,
            "effective_cwd": str(effective_cwd),
        }

    # 1. Check destructive / privileged system commands
    for pattern, reason in _DESTRUCTIVE_PATTERNS:
        if pattern.search(cmd_text):
            return {
                "allowed": False,
                "sandboxed": True,
                "reason": reason,
                "env_overrides": env_overrides,
                "effective_cwd": str(effective_cwd),
            }

    # 2. Check each command segment for writes/deletes to protected system paths or outside workspace_root
    for segment in _CMD_SEGMENT_SPLIT_RE.split(cmd_text):
        seg = segment.strip()
        if not seg:
            continue

        has_write_or_redir = bool(_PS_WRITE_CMD_RE.search(seg) or _REDIR_PATH_RE.search(seg))

        # Block any write/delete referencing protected system directories (e.g., C:\Windows)
        if has_write_or_redir and _SYSTEM_PATH_RE.search(seg):
            return {
                "allowed": False,
                "sandboxed": True,
                "reason": "Writing to or deleting protected OS/system directories (e.g. C:\\Windows) is blocked in sandbox mode.",
                "env_overrides": env_overrides,
                "effective_cwd": str(effective_cwd),
            }

        # Validate every extracted write/delete target path stays inside workspace_root
        if has_write_or_redir:
            for raw_target in _extract_write_target_paths(seg):
                # Allow null device (NUL, /dev/null)
                if raw_target.strip().lower() in ("nul", "null", "/dev/null", "$null"):
                    continue
                resolved = _resolve_candidate_path(raw_target, effective_cwd)
                if resolved is not None and not _is_within_workspace(resolved, ws_root):
                    return {
                        "allowed": False,
                        "sandboxed": True,
                        "reason": (
                            f"Target path '{raw_target}' resolves outside workspace sandbox "
                            f"('{ws_root}')."
                        ),
                        "env_overrides": env_overrides,
                        "effective_cwd": str(effective_cwd),
                    }

    return {
        "allowed": True,
        "sandboxed": True,
        "reason": "Command permitted within workspace sandbox.",
        "env_overrides": env_overrides,
        "effective_cwd": str(effective_cwd),
    }


def get_sandbox_status(sandbox_enabled: bool, workspace_root: str) -> dict[str, Any]:
    """Return structured sandbox status metadata for UI and API endpoints."""
    ws_root = _resolve_dir(workspace_root, Path.cwd().resolve())
    enabled = bool(sandbox_enabled)
    if enabled:
        return {
            "ok": True,
            "sandbox_enabled": True,
            "mode": "sandboxed",
            "workspace_root": str(ws_root),
            "env_overrides": {
                "ORION_SANDBOX": "1",
                "ORION_SANDBOX_ROOT": str(ws_root),
            },
            "protections": [
                "Workspace directory boundary clamping",
                "Destructive system command blocking (rm -rf /, format, diskpart, reg delete, net user, bcdedit, shutdown)",
                "Protected OS directory write/delete blocking (C:\\Windows, Program Files, /etc)",
                "Out-of-workspace file write/delete blocking (Out-File, Set-Content, Remove-Item, redirection)",
            ],
            "summary": f"Sandbox ON — shell commands are restricted to {ws_root}.",
        }
    return {
        "ok": True,
        "sandbox_enabled": False,
        "mode": "unrestricted",
        "workspace_root": str(ws_root),
        "env_overrides": {"ORION_SANDBOX": "0"},
        "protections": [],
        "summary": "Sandbox OFF — full unrestricted host shell execution is enabled.",
    }
