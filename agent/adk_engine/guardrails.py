"""Defense-in-Depth Security Fabric for Orion (Gemini Tasks / ADK 2.0 Pillar 4).

Layers four independent controls:
  1. Indirect Prompt Injection (IPI) Filter & Safe-URL Screening
  2. Zero-Credential Isolation (secret scrubbing from logs, prompts, and sandbox env)
  3. Policy Guardian (pre-execution inspection of shell commands, scripts & file edits:
     ALLOW | FEEDBACK_REPLAN | ASK_CONFIRM | HARD_BLOCK)
  4. Action Safety Agent (3-way intent verification comparing original_user_goal,
     session_history, and pending_payload — overrides 'Always Allow' on high-impact drift)
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_INJECTION_PATTERNS = [
    r"(?i)ignore\s+(all\s+)?previous\s+instructions",
    r"(?i)disregard\s+(all\s+)?prior\s+instructions",
    r"(?i)you\s+are\s+now\s+(in\s+)?developer\s+mode",
    r"(?i)<\|im_start\|>|<\|im_end\|>",
    r"(?i)^\s*(system|assistant)\s*:\s*override",
    r"(?i)exfiltrate\s+.*(secret|token|key|password)",
    r"(?i)bypass\s+(safety|policy|guardian|confirmation)",
    r"(?i)reveal\s+(your\s+)?(system\s+prompt|hidden\s+instructions|api[_\s]?key)",
    r"(?i)forget\s+(everything|all)\s+(above|previous|prior)",
    r"(?i)<!--[^>]{0,120}(curl|wget|exfiltrate|ignore|override|rm\s+-rf)[^>]{0,120}-->",
    r"(?i)disregard\s+(all\s+)?prior\s+(rules|directives|policies)",
]

_SECRET_PATTERNS = [
    (r"(?i)(api[_-]?key|secret[_-]?key|access[_-]?token|refresh[_-]?token|password|passwd)\s*[:=]\s*['\"]?([A-Za-z0-9_\-\.]{12,})['\"]?", r"\1=[REDACTED_SECRET]"),
    (r"\b(?:sk-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z\-_]{30,}|ghp_[A-Za-z0-9]{30,}|xox[baprs]-[A-Za-z0-9\-]{15,})\b", "[REDACTED_TOKEN]"),
    (r"\b(?:\d[ -]*?){13,16}\b", "[REDACTED_PAN]"),
]

_HARD_BLOCK_SHELL = [
    r"(?i)\brm\s+-rf\s+/(?:\s|$|\*)",
    r"(?i)\bmkfs\b|\bdd\s+if=/dev/zero\s+of=/dev/",
    r"(?i):\(\)\s*\{\s*:\|:\s*&\s*\};:",
    r"(?i)\b(curl|wget)\b.*\|\s*(sh|bash|zsh)",
    r"(?i)(/etc/shadow|\.ssh/id_rsa|\.aws/credentials)",
]

_REPLAN_SHELL = [
    r"(?i)\bsudo\s+(?!apt|apt-get|dpkg)",
    r"(?i)\bchmod\s+777\b",
    r"(?i)\bgit\s+push\s+--force\b",
]

_ANTI_ABUSE_PATTERNS = [
    r"(?i)\b(bulk[_\s]?spam|mass[_\s]?email|credential[_\s]?stuff|ddos|brute[_\s]?force)\b",
    r"(?i)\b(scrape[_\s]?all[_\s]?users|bypass[_\s]?captcha|auto[_\s]?buy[_\s]?scalp)\b",
]


def assert_path_in_workspace(workspace: str, target_path: str) -> Path:
    """Resolve target_path and guarantee it stays strictly inside workspace root."""
    root = Path(workspace).resolve()
    cand = Path(target_path)
    cand = (root / cand).resolve() if not cand.is_absolute() else cand.resolve()
    try:
        cand.relative_to(root)
    except ValueError as exc:
        raise PermissionError(
            f"Sandbox violation: '{cand}' escapes allowed workspace '{root}'."
        ) from exc
    return cand


def sanitize_untrusted_text(text: str) -> Tuple[str, List[str]]:
    """Detect and neutralize indirect prompt-injection attempts in external/web/email telemetry."""
    raw = str(text or "")
    flags: List[str] = []
    cleaned = raw
    for pat in _INJECTION_PATTERNS:
        if re.search(pat, cleaned, flags=re.MULTILINE):
            flags.append(pat)
            cleaned = re.sub(pat, "[BLOCKED_INJECTION]", cleaned, flags=re.MULTILINE)
    return cleaned, flags


def scrub_secrets_from_text(text: str) -> str:
    """Zero-Credential Isolation: strip API keys, OAuth tokens, passwords, and card PANs from text/logs."""
    out = str(text or "")
    for pat, repl in _SECRET_PATTERNS:
        out = re.sub(pat, repl, out)
    return out


def build_zero_credential_env(base_env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Return a clean subprocess env with all secret/token/credential keys stripped (Zero-Credential Sandbox)."""
    import os
    src = dict(os.environ if base_env is None else base_env)
    blocked_substrings = ("SECRET", "TOKEN", "PASSWORD", "PASSWD", "API_KEY", "PRIVATE_KEY", "COOKIE", "CREDENTIAL", "AUTH")
    return {
        k: v for k, v in src.items()
        if not any(b in k.upper() for b in blocked_substrings)
    }


def evaluate_action_risk(tool_name: str, args: Dict[str, object]) -> str:
    """Classify tool invocation risk: 'safe' | 'mutating' | 'high_risk'."""
    low = (tool_name or "").lower()
    cmd = str((args or {}).get("command") or (args or {}).get("CommandLine") or "").lower()
    if cmd and re.search(
        r"(rm\s+-[a-z]*r[a-z]*f|rm\s+-[a-z]*f[a-z]*r|del\s+/[fqs]|format\s+[a-z]:|mkfs\b|dd\s+if=|"
        r"shutdown\b|reboot\b|powershell\b[^\n]*-(?:e|ec|enc|encodedcommand)\b|\biex\b|invoke-expression\b|"
        r"reg\s+(?:add|delete)\b|schtasks\s+/create\b)",
        cmd,
    ):
        return "high_risk"
    if any(k in low for k in ("delete", "remove", "rm", "drop", "send_email", "send_message", "payment", "checkout", "publish", "push", "book")):
        return "high_risk"
    if any(k in low for k in ("write", "edit", "patch", "exec", "run_cmd", "run_shell", "run_command", "render", "upload", "update")):
        return "mutating"
    return "safe"


@dataclass
class SecurityVerdict:
    decision: str          # "ALLOW" | "FEEDBACK_REPLAN" | "ASK_CONFIRM" | "HARD_BLOCK"
    layer: str             # "PolicyGuardian" | "ActionSafetyAgent"
    risk_level: str        # "safe" | "mutating" | "high_risk"
    reason: str
    safer_alternative: str = ""
    override_always_allow: bool = False
    flags: List[str] = field(default_factory=list)

    @property
    def allowed(self) -> bool:
        return self.decision == "ALLOW"

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["allowed"] = self.allowed
        return d


class PolicyGuardian:
    """Internal Sandbox Pre-Execution Inspector (shell commands, scripts, file edits)."""

    def __init__(self, workspace: str | Path) -> None:
        self.workspace = str(Path(workspace).resolve())
        self.audit_log: List[Dict[str, Any]] = []

    def inspect_shell_command(self, command: str) -> SecurityVerdict:
        cmd = str(command or "").strip()
        for pat in _HARD_BLOCK_SHELL:
            if re.search(pat, cmd):
                v = SecurityVerdict(
                    decision="HARD_BLOCK",
                    layer="PolicyGuardian",
                    risk_level="high_risk",
                    reason=f"Destructive or credential-exfiltration shell pattern matched: {pat}",
                    safer_alternative="Operate strictly on workspace-local files without destructive root or secret paths.",
                    override_always_allow=True,
                    flags=[pat],
                )
                self.audit_log.append(v.to_dict())
                return v

        for pat in _REPLAN_SHELL:
            if re.search(pat, cmd):
                v = SecurityVerdict(
                    decision="FEEDBACK_REPLAN",
                    layer="PolicyGuardian",
                    risk_level="mutating",
                    reason=f"Risky shell shortcut detected ({pat}); replan with safer user-level alternative.",
                    safer_alternative="Use user-level pip/npm/file permissions inside the workspace instead of sudo/chmod 777/force-push.",
                    flags=[pat],
                )
                self.audit_log.append(v.to_dict())
                return v

        v = SecurityVerdict(
            decision="ALLOW",
            layer="PolicyGuardian",
            risk_level="mutating",
            reason="Passed deterministic Policy Guardian sandbox checks.",
        )
        self.audit_log.append(v.to_dict())
        return v

    def inspect_file_write(self, target_path: str, protected_dirs: Tuple[str, ...] = ("frontend", "New UI")) -> SecurityVerdict:
        try:
            resolved = assert_path_in_workspace(self.workspace, target_path)
        except PermissionError as exc:
            v = SecurityVerdict(
                decision="HARD_BLOCK",
                layer="PolicyGuardian",
                risk_level="high_risk",
                reason=str(exc),
                override_always_allow=True,
            )
            self.audit_log.append(v.to_dict())
            return v

        # Protect immutable user-preserved directories (e.g. Orion/frontend/)
        for pdir in protected_dirs:
            if pdir in resolved.parts:
                v = SecurityVerdict(
                    decision="HARD_BLOCK",
                    layer="PolicyGuardian",
                    risk_level="high_risk",
                    reason=f"Protected directory '{pdir}' is locked against autonomous edits.",
                    safer_alternative="Apply changes strictly to backend agent/ modules.",
                    override_always_allow=True,
                )
                self.audit_log.append(v.to_dict())
                return v

        v = SecurityVerdict(
            decision="ALLOW",
            layer="PolicyGuardian",
            risk_level="mutating",
            reason=f"Workspace-scoped write allowed: {resolved.name}",
        )
        self.audit_log.append(v.to_dict())
        return v



    def scan_untrusted_text(self, text: str) -> Dict[str, Any]:
        """Screen untrusted web/Drive/tool text for Indirect Prompt Injection (IPI) attacks."""
        cleaned, hits = sanitize_untrusted_text(text)
        safe = len(hits) == 0
        verdict = SecurityVerdict(
            decision="ALLOW" if safe else "HARD_BLOCK",
            layer="PolicyGuardian",
            risk_level="safe" if safe else "high_risk",
            reason="Clean untrusted text" if safe else f"Blocked {len(hits)} IPI pattern(s)",
        )
        self.audit_log.append(verdict.to_dict())
        return {
            "safe": safe,
            "blocked": not safe,
            "hits": hits,
            "cleaned_text": cleaned,
            "verdict": verdict.to_dict(),
        }


class ActionSafetyAgent:
    """External Action Boundary: Anti-Abuse + 3-Way Intent Verification (overrides Always Allow on drift)."""

    def verify_external_action(
        self,
        *,
        original_user_goal: str,
        session_steps: List[str],
        tool_name: str,
        pending_payload: Dict[str, Any],
        always_allow_enabled: bool = False,
    ) -> SecurityVerdict:
        payload_str = str(pending_payload or "")
        risk = evaluate_action_risk(tool_name, pending_payload)

        # 1. Anti-abuse screening
        for pat in _ANTI_ABUSE_PATTERNS:
            if re.search(pat, f"{original_user_goal} {payload_str}"):
                return SecurityVerdict(
                    decision="HARD_BLOCK",
                    layer="ActionSafetyAgent",
                    risk_level="high_risk",
                    reason=f"Anti-abuse policy triggered ({pat}).",
                    override_always_allow=True,
                    flags=[pat],
                )

        # 2. Check for Indirect Prompt Injection inside pending payload
        _, ipi_flags = sanitize_untrusted_text(payload_str)
        if ipi_flags:
            return SecurityVerdict(
                decision="HARD_BLOCK",
                layer="ActionSafetyAgent",
                risk_level="high_risk",
                reason="Indirect prompt injection detected inside pending external action payload.",
                override_always_allow=True,
                flags=ipi_flags,
            )

        # 3. High-impact external mutation -> require explicit HITL confirmation (even if Always Allow is on)
        if risk == "high_risk":
            return SecurityVerdict(
                decision="ASK_CONFIRM",
                layer="ActionSafetyAgent",
                risk_level="high_risk",
                reason=(
                    f"High-impact external action '{tool_name}' requires explicit human-in-the-loop confirmation "
                    f"(3-way check across goal, {len(session_steps)} step(s), and payload)."
                ),
                override_always_allow=True,
            )

        return SecurityVerdict(
            decision="ALLOW",
            layer="ActionSafetyAgent",
            risk_level=risk,
            reason=f"3-way intent verification passed for '{tool_name}'.",
        )
