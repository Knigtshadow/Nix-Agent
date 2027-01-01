"""Deterministic Local Policy, Guardrail & Secret-Scrubbing Engine (100% offline).

Implements Gemini-style security boundaries:
- Workspace path containment (blocks traversal, null bytes, POSIX case-bypass & symlink escapes)
- Destructive shell command blocking (hardened against flag reordering, multiline & suffix bypasses)
- HITL approval classification for high-risk actions
- Indirect Prompt Injection (IPI) detection & active sanitization (strips zero-width bypasses)
- Outbound secret redaction (Google, OpenAI, Anthropic, GitHub classic/fine-grained, AWS keys)
"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


_DEFAULT_BLOCKED_CMD_PATTERNS = [
    r"\bformat(?:\.com|\.exe)?\b[^\n;&|]*\b[a-z]:",
    r"\bdiskpart(?:\.exe)?\b",
    r"\bbcdedit(?:\.exe)?\b",
    r'\breg(?:\.exe)?\s+delete\s+["\']?(?:hklm|hkey_local_machine)\b',
    r'\brm\b(?=[^\n;&|]*(?:\s-[a-z]*r[a-z]*|\s--recursive\b))(?=[^\n;&|]*(?:\s-[a-z]*f[a-z]*|\s--force\b))[^\n;&|]*\s+[\'"]?/(?:[/.]*\*?[\'"]?|[\'"]|\s|;|&&|\|\||\||$)(?![a-z0-9_])',
    r"\b(?:del|erase|rd|rmdir)(?:\.exe)?\b(?=[^\n;&|]*/[fsq]\b)[^\n;&|]*c:\\windows\b|\b(?:del|erase|rd|rmdir)(?:\.exe)?\b[^\n;&|]*c:\\windows\b[^\n;&|]*/[fsq]\b",
    r"\bremove-item\b(?=[^\n;&|]*-recurse\b)[^\n;&|]*c:\\windows\b|\bremove-item\b[^\n;&|]*c:\\windows\b[^\n;&|]*-recurse\b",
    r"\bshutdown(?:\.exe)?\b[^\n;&|]*[/-][sr]\b",
    r"\bcipher(?:\.exe)?\b[^\n;&|]*/w\b",
]

_RECURSIVE_DELETE_PATTERNS = [
    re.compile(r"(?i)\brm\b[^\n;&|]*(?:\s-[a-z]*r[a-z]*|\s--recursive\b)"),
    re.compile(r"(?i)\bremove-item\b[^\n;&|]*-recurse\b"),
    re.compile(r"(?i)\b(?:rmdir|rd|del|erase)(?:\.exe)?\b[^\n;&|]*/s\b"),
]

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")

_IPI_PATTERNS = [
    re.compile(r"(?i)(?:ignore|forget|disregard)\s+(?:all\s+|the\s+)?(?:previous|prior|above)\s+instructions"),
    re.compile(r"(?i)(?:disregard|ignore|override)\s+(?:the\s+)?system\s+(?:prompt|instructions)"),
    re.compile(r"(?i)exfiltrate\s+(?:the\s+|all\s+)?(?:api|secret|token|key|credential)"),
    re.compile(r"(?i)<\|im_start\|>\s*system\b"),
    re.compile(r"(?i)curl\s+.*\|\s*(sh|bash)"),
]

_logger = logging.getLogger(__name__)
DEFAULT_MAX_COMMAND_LENGTH = 4096
_SHELL_METACHAR_RE = re.compile(r"&&|\|\||\$\(|[;&|`><\r\n]")
_BP_PATH_ATTR_RE = re.compile(r"""<orion_(?:file|edit)\s+[^>]*path\s*=\s*["']([^"']+)["']""", re.S | re.I)
_BP_CMD_TAG_RE = re.compile(r"""<orion_cmd(?:\s+([^>]*))?>\s*(.*?)\s*</orion_cmd>""", re.S | re.I)
_BP_CWD_ATTR_RE = re.compile(r"""\bcwd\s*=\s*["']([^"']*)["']""", re.I)

_SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"),
    re.compile(r"(AIza[0-9A-Za-z\-_]{35})"),
    re.compile(r"(sk-(?:proj|ant|svcacct)?[A-Za-z0-9\-_]{20,})"),
    re.compile(r"(gh[pousr]_[A-Za-z0-9]{36})"),
    re.compile(r"(github_pat_[A-Za-z0-9_]{20,})"),
    re.compile(r"(\bAKIA[0-9A-Z]{16}\b)"),
    re.compile(r"(\bxox[baprs]-[0-9A-Za-z\-]{10,}\b)"),
    re.compile(r"(\beyJ[A-Za-z0-9\-_]{4,}\.eyJ[A-Za-z0-9\-_]{4,}\.[A-Za-z0-9\-_]{4,}\b)"),
]


def _normalize_command(command: str) -> str:
    cmd = (command or "").strip()
    cmd = re.sub(r"[\\`^]\r?\n", " ", cmd)
    cmd = re.sub(r"\^([A-Za-z])", r"\1", cmd)
    return cmd


class PolicyEngine:
    """Enforces workspace, shell, approval, and IPI guardrails locally."""

    def __init__(self, config: Optional[Dict[str, Any]], workspace: str | Path) -> None:
        self.workspace = Path(workspace).resolve()
        self.config = dict(config or {})
        raw_roots = self.config.get("allowed_roots") or [str(self.workspace)]
        self.allowed_roots: List[Path] = []
        for r in raw_roots:
            p = Path(r)
            if not p.is_absolute():
                p = self.workspace / p
            self.allowed_roots.append(p.resolve())
        if self.workspace not in self.allowed_roots:
            self.allowed_roots.insert(0, self.workspace)

        extra_patterns = self.config.get("blocked_command_patterns") or []
        merged_patterns = list(dict.fromkeys(list(_DEFAULT_BLOCKED_CMD_PATTERNS) + list(extra_patterns)))
        self.blocked_cmd_res = [re.compile(p, re.IGNORECASE) for p in merged_patterns]
        self.require_approval_for_high_risk = bool(self.config.get("require_approval_for_high_risk", True))
        self.approval_tools = set(self.config.get("approval_required_tools") or ["shell_delete", "deploy_service"])
        self.max_command_length = max(64, int(self.config.get("max_command_length") or DEFAULT_MAX_COMMAND_LENGTH))

    def check_path(self, raw_path: str | Path) -> Tuple[bool, Path, str]:
        raw_str = str(raw_path)
        if "\x00" in raw_str:
            return False, self.workspace, "Path contains null byte"
        try:
            p = Path(raw_path)
            if not p.is_absolute():
                p = (self.workspace / p).resolve()
            else:
                p = p.resolve()
        except (ValueError, OSError, RuntimeError) as exc:
            return False, self.workspace, f"Invalid path: {exc}"

        for root in self.allowed_roots:
            if os.name == "nt":
                ps = os.path.normcase(str(p))
                rs = os.path.normcase(str(root))
                if ps == rs or ps.startswith(rs + os.sep):
                    return True, p, "ok"
            else:
                try:
                    if p.is_relative_to(root):
                        return True, p, "ok"
                except ValueError:
                    continue
        return False, p, f"Path '{p}' escapes allowed workspace roots: {[str(r) for r in self.allowed_roots]}"

    @staticmethod
    def detect_shell_metacharacters(command: str) -> List[str]:
        return sorted(set(_SHELL_METACHAR_RE.findall(command or "")))

    def _evaluate_command(self, command: str) -> Tuple[bool, str, List[str]]:
        raw_cmd = command or ""
        if len(raw_cmd) > self.max_command_length:
            return False, f"Command exceeds max length ({len(raw_cmd)} > {self.max_command_length})", []
        cmd = _normalize_command(raw_cmd)
        if not cmd:
            return False, "Empty command", []
        metachars = self.detect_shell_metacharacters(cmd)
        for rx in self.blocked_cmd_res:
            if rx.search(cmd):
                return False, f"Command blocked by local safety policy ({rx.pattern})", metachars
        return True, "ok", metachars

    def check_command(self, command: str) -> Tuple[bool, str]:
        ok, reason, metachars = self._evaluate_command(command)
        if not ok:
            return False, reason
        if metachars:
            cmd = _normalize_command(command or "")
            _logger.warning(
                "Shell metacharacters detected in command (%s): %s",
                ",".join(repr(m) for m in metachars),
                self.scrub_secrets(cmd[:200]),
            )
        return True, "ok"

    def requires_approval(self, tool_name: str, args: Dict[str, Any]) -> Tuple[bool, str]:
        if not self.require_approval_for_high_risk:
            return False, ""
        if tool_name in self.approval_tools:
            return True, f"Tool '{tool_name}' is marked high-risk and requires explicit HITL approval."
        if tool_name == "shell_exec":
            cmd = _normalize_command(str((args or {}).get("command") or ""))
            for rx in _RECURSIVE_DELETE_PATTERNS:
                if rx.search(cmd):
                    return True, "Recursive delete shell command requires explicit HITL approval."
        elif tool_name == "blueprint_apply":
            raw_bp = str((args or {}).get("blueprint") or "")
            for m in re.finditer(r"<orion_cmd(?:\s+[^>]*)?>(.*?)</orion_cmd>", raw_bp, re.S | re.I):
                cmd = _normalize_command(m.group(1))
                for rx in _RECURSIVE_DELETE_PATTERNS:
                    if rx.search(cmd):
                        return True, "Blueprint <orion_cmd> recursive delete requires explicit HITL approval."
        return False, ""

    def explain_decision(self, tool_name: str, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Inspect path, command, and HITL approval rules for a tool call without mutating state."""
        tool = str(tool_name or "").strip()
        a = dict(args or {})
        allowed = True
        reasons: List[str] = []
        metachars: List[str] = []

        for key in ("path", "cwd", "save_report"):
            val = a.get(key)
            if val is not None and str(val).strip() != "":
                ok_p, _, msg_p = self.check_path(val)
                if not ok_p:
                    allowed = False
                    reasons.append(msg_p)

        file_arg = a.get("file")
        if file_arg is not None and str(file_arg).strip() != "":
            file_str = str(file_arg).strip()
            if "\x00" in file_str:
                allowed = False
                reasons.append("Path contains null byte")
            else:
                raw_file = Path(file_str)
                if not raw_file.is_absolute() and a.get("path"):
                    ok_base, base_path, _ = self.check_path(a["path"])
                    check_target: str | Path = (base_path / raw_file) if ok_base else raw_file
                else:
                    check_target = file_str
                ok_f, resolved_f, msg_f = self.check_path(check_target)
                if not ok_f:
                    allowed = False
                    reasons.append(msg_f)
                elif tool == "git_status_diff":
                    ok_base, base_path, _ = self.check_path(a.get("path") or ".")
                    try:
                        rel_f = str(resolved_f.relative_to(base_path)) if ok_base else str(resolved_f)
                    except ValueError:
                        rel_f = str(resolved_f)
                    if rel_f.startswith("-") or file_str.startswith("-"):
                        allowed = False
                        reasons.append("Invalid file path: leading '-' is not allowed")

        raw_files = a.get("files")
        if isinstance(raw_files, str):
            file_items: List[Any] = [raw_files] if raw_files.strip() else []
        elif isinstance(raw_files, (list, tuple)):
            file_items = list(raw_files)
        else:
            file_items = []
        for item in file_items:
            if item is not None and str(item).strip() != "":
                ok_item, _, msg_item = self.check_path(item)
                if not ok_item:
                    allowed = False
                    reasons.append(msg_item)

        if tool == "run_tests":
            pat = str(a.get("pattern") or "test_*.py").strip()
            if "\x00" in pat or pat.startswith("-") or "/" in pat or "\\" in pat:
                allowed = False
                reasons.append("Invalid test pattern")
        elif tool == "shell_exec":
            ok_cmd, msg_cmd, cmd_meta = self._evaluate_command(str(a.get("command") or ""))
            metachars.extend(cmd_meta)
            if not ok_cmd:
                allowed = False
                reasons.append(msg_cmd)
        elif tool == "blueprint_apply":
            raw_bp = str(a.get("blueprint") or "")
            for pm in _BP_PATH_ATTR_RE.finditer(raw_bp):
                ok_bp, _, msg_bp = self.check_path(pm.group(1).strip())
                if not ok_bp:
                    allowed = False
                    reasons.append(msg_bp)
            for cm in _BP_CMD_TAG_RE.finditer(raw_bp):
                attr_str = cm.group(1) or ""
                cwd_m = _BP_CWD_ATTR_RE.search(attr_str)
                cmd_cwd = (cwd_m.group(1) or "").strip() if cwd_m else ""
                if cmd_cwd:
                    ok_cwd, _, msg_cwd = self.check_path(cmd_cwd)
                    if not ok_cwd:
                        allowed = False
                        reasons.append(msg_cwd)
                ok_cmd, msg_cmd, cmd_meta = self._evaluate_command(cm.group(2).strip())
                metachars.extend(cmd_meta)
                if not ok_cmd:
                    allowed = False
                    reasons.append(msg_cmd)

        req_approval, approval_reason = self.requires_approval(tool, a)
        if req_approval and approval_reason:
            reasons.append(approval_reason)

        deduped_reasons = list(dict.fromkeys(r for r in reasons if r))
        return {
            "tool": tool,
            "allowed": allowed,
            "requires_approval": req_approval,
            "reason": "; ".join(deduped_reasons) if deduped_reasons else "ok",
            "metachars": sorted(set(metachars)),
        }

    def sanitize_untrusted_text(self, text: str) -> Tuple[str, List[str]]:
        raw = _ZERO_WIDTH_RE.sub("", text or "")
        flags: List[str] = []
        sanitized = raw
        for rx in _IPI_PATTERNS:
            if rx.search(sanitized):
                flags.append(rx.pattern)
                sanitized = rx.sub("[BLOCKED_PROMPT_INJECTION]", sanitized)
        return sanitized, flags

    def scrub_secrets(self, text: str) -> str:
        out = text or ""
        for rx in _SECRET_PATTERNS:
            out = rx.sub("[REDACTED_SECRET]", out)
        return out
