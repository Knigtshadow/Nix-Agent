"""Pluggable Claude Agent SDK / Anthropic Coding Sidecar Worker for Nix-Agent-2.

Sits cleanly behind the AG-UI + Harness multi-engine router (`engine="claude_sdk"`):
- Uses `claude_agent_sdk` / `anthropic` SDK when installed and API key is configured,
  with real multi-turn conversation history and PolicyGuardian-gated workspace file/tool context injection.
- Gracefully falls back to Nix-Agent-2's native ADK `call_adk_llm_structured` when offline or unconfigured,
  forwarding the full sanitized multi-turn history and injected workspace file context.
- Enforces PolicyGuardian checks on every workspace file read, proposed edit, and proposed command
  (strictly blocking workspace escapes, secret/credential files, and autonomous `frontend/` edits).
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .guardrails import (
    PolicyGuardian,
    SecurityVerdict,
    assert_path_in_workspace,
    sanitize_untrusted_text,
    scrub_secrets_from_text,
)
from .llm_bridge import call_adk_llm_structured
from .task_director import compress_worker_output, select_thinking_level

_SENSITIVE_FILE_PATTERNS = (
    r"(?i)(^|[\\/])\.env(\.|$)",
    r"(?i)(^|[\\/])\.ssh([\\/]|$)",
    r"(?i)(^|[\\/])\.aws([\\/]|$)",
    r"(?i)(^|[\\/])id_(rsa|ed25519|ecdsa)(\.pub)?$",
    r"(?i)\.(pem|key|p12|pfx|keystore|jks)$",
    r"(?i)(^|[\\/])(credentials|secrets?|tokens?)\.(json|ya?ml|toml|ini|txt)$",
)

_IGNORED_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", ".mypy_cache", ".pytest_cache"}


class ClaudeSdkWorker:
    """Production sidecar engine for deep repository analysis, bug fixing, and code refactoring."""

    default_model = "claude-sonnet-4-5"

    def __init__(self, workspace: str | Path, *, model: Optional[str] = None) -> None:
        self.workspace = Path(workspace).resolve()
        self.model = model or self.default_model
        self.guardian = PolicyGuardian(self.workspace)

    def runtime_status(self) -> Dict[str, Any]:
        has_anthropic = False
        has_claude_sdk = False
        try:
            import anthropic  # type: ignore  # noqa: F401
            has_anthropic = True
        except Exception:
            pass
        try:
            import claude_agent_sdk  # type: ignore  # noqa: F401
            has_claude_sdk = True
        except Exception:
            pass
        has_key = bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())
        return {
            "engine": "claude_sdk",
            "model": self.model,
            "claude_agent_sdk_installed": has_claude_sdk,
            "anthropic_sdk_installed": has_anthropic,
            "api_key_configured": has_key,
            "mode": "live_anthropic" if (has_anthropic and has_key) else "adk_bridge_fallback",
        }

    # ------------------------------------------------------------------
    # PolicyGuardian-gated workspace inspection & safe context injection
    # ------------------------------------------------------------------

    def inspect_context_path(self, target_path: str) -> SecurityVerdict:
        """Verify that a context file path stays inside workspace and does not expose credentials."""
        try:
            resolved = assert_path_in_workspace(str(self.workspace), target_path)
        except PermissionError as exc:
            v = SecurityVerdict(
                decision="HARD_BLOCK",
                layer="PolicyGuardian",
                risk_level="high_risk",
                reason=str(exc),
                safer_alternative="Reference only files strictly inside the active workspace.",
                override_always_allow=True,
            )
            self.guardian.audit_log.append(v.to_dict())
            return v

        rel_str = str(resolved.relative_to(self.workspace))
        for pat in _SENSITIVE_FILE_PATTERNS:
            if re.search(pat, rel_str) or re.search(pat, str(resolved)):
                v = SecurityVerdict(
                    decision="HARD_BLOCK",
                    layer="PolicyGuardian",
                    risk_level="high_risk",
                    reason=f"Blocked sensitive/credential file from context injection: '{rel_str}'",
                    safer_alternative="Exclude secrets, keys, and .env files from LLM context.",
                    override_always_allow=True,
                    flags=[pat],
                )
                self.guardian.audit_log.append(v.to_dict())
                return v

        v = SecurityVerdict(
            decision="ALLOW",
            layer="PolicyGuardian",
            risk_level="safe",
            reason=f"Workspace-scoped read allowed: {rel_str}",
        )
        self.guardian.audit_log.append(v.to_dict())
        return v

    def inspect_proposed_edit(self, target_path: str) -> SecurityVerdict:
        """Gate any proposed file write via PolicyGuardian (strictly protects frontend/)."""
        return self.guardian.inspect_file_write(target_path)

    def inspect_proposed_command(self, command: str) -> SecurityVerdict:
        """Gate any proposed shell command via PolicyGuardian."""
        return self.guardian.inspect_shell_command(command)

    def read_workspace_file(self, target_path: str, *, max_chars: int = 8000) -> Dict[str, Any]:
        """Safely read a workspace file through PolicyGuardian, secret scrubbing, and IPI sanitization."""
        verdict = self.inspect_context_path(target_path)
        if not verdict.allowed:
            return {
                "ok": False,
                "path": target_path,
                "blocked": True,
                "reason": verdict.reason,
                "content": "",
                "ipi_flags": [],
            }

        resolved = assert_path_in_workspace(str(self.workspace), target_path)
        rel_str = str(resolved.relative_to(self.workspace))
        if not resolved.exists() or not resolved.is_file():
            return {
                "ok": False,
                "path": rel_str,
                "blocked": False,
                "reason": f"File not found: {rel_str}",
                "content": "",
                "ipi_flags": [],
            }

        try:
            raw = resolved.read_text(encoding="utf-8", errors="replace")
        except Exception as exc:
            return {
                "ok": False,
                "path": rel_str,
                "blocked": False,
                "reason": f"Read error: {exc}",
                "content": "",
                "ipi_flags": [],
            }

        scrubbed = scrub_secrets_from_text(raw)
        sanitized, ipi_flags = sanitize_untrusted_text(scrubbed)
        bounded = compress_worker_output(sanitized, max_chars=max(200, int(max_chars)))
        return {
            "ok": True,
            "path": rel_str,
            "blocked": False,
            "chars": len(bounded),
            "truncated": len(sanitized) > len(bounded),
            "content": bounded,
            "ipi_flags": ipi_flags,
        }

    def list_workspace_dir(self, rel_dir: str = ".", *, limit: int = 100) -> Dict[str, Any]:
        """Safely list non-sensitive files under a workspace directory."""
        verdict = self.inspect_context_path(rel_dir)
        if not verdict.allowed:
            return {"ok": False, "path": rel_dir, "blocked": True, "reason": verdict.reason, "entries": []}
        resolved = assert_path_in_workspace(str(self.workspace), rel_dir)
        if not resolved.exists() or not resolved.is_dir():
            return {"ok": False, "path": rel_dir, "blocked": False, "reason": "Directory not found.", "entries": []}

        entries: List[str] = []
        for item in sorted(resolved.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if item.name in _IGNORED_DIRS:
                continue
            rel = str(item.relative_to(self.workspace))
            if any(re.search(pat, rel) for pat in _SENSITIVE_FILE_PATTERNS):
                continue
            entries.append(f"{rel}/" if item.is_dir() else rel)
            if len(entries) >= max(1, int(limit)):
                break
        return {"ok": True, "path": str(resolved.relative_to(self.workspace)), "blocked": False, "entries": entries}

    def search_workspace_text(self, query: str, *, rel_dir: str = ".", max_matches: int = 25) -> Dict[str, Any]:
        """Safe read-only text search across workspace files gated by PolicyGuardian."""
        q = str(query or "").strip()
        if not q:
            return {"ok": False, "reason": "Empty search query.", "matches": []}
        verdict = self.inspect_context_path(rel_dir)
        if not verdict.allowed:
            return {"ok": False, "blocked": True, "reason": verdict.reason, "matches": []}

        root = assert_path_in_workspace(str(self.workspace), rel_dir)
        if not root.exists():
            return {"ok": False, "reason": "Search directory not found.", "matches": []}

        matches: List[Dict[str, Any]] = []
        q_low = q.lower()
        for path in sorted(root.rglob("*")):
            if len(matches) >= max(1, int(max_matches)):
                break
            if not path.is_file():
                continue
            if any(part in _IGNORED_DIRS for part in path.parts):
                continue
            if path.stat().st_size > 512_000:
                continue
            rel = str(path.relative_to(self.workspace))
            if any(re.search(pat, rel) for pat in _SENSITIVE_FILE_PATTERNS):
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
            for idx, line in enumerate(text.splitlines(), start=1):
                if q_low in line.lower():
                    clean_line, _ = sanitize_untrusted_text(scrub_secrets_from_text(line.strip()))
                    matches.append({"file": rel, "line": idx, "text": clean_line[:240]})
                    if len(matches) >= max(1, int(max_matches)):
                        break
        return {"ok": True, "query": q, "matches": matches}

    def build_file_context(
        self,
        context_files: Optional[List[str]],
        *,
        max_file_chars: int = 8000,
        max_total_chars: int = 24000,
    ) -> Dict[str, Any]:
        """Read and assemble PolicyGuardian-verified workspace files into a bounded context block."""
        injected: List[Dict[str, Any]] = []
        blocked: List[Dict[str, Any]] = []
        missing: List[str] = []
        ipi_flags: List[str] = []
        blocks: List[str] = []
        used_chars = 0

        for raw_path in context_files or []:
            remaining = max(0, int(max_total_chars) - used_chars)
            if remaining < 200:
                break
            res = self.read_workspace_file(str(raw_path), max_chars=min(int(max_file_chars), remaining))
            ipi_flags.extend(res.get("ipi_flags") or [])
            if res.get("blocked"):
                blocked.append({"path": str(raw_path), "reason": res.get("reason", "")})
                continue
            if not res.get("ok"):
                missing.append(str(raw_path))
                continue
            block = f"### Workspace File: {res['path']}\n```\n{res['content']}\n```"
            blocks.append(block)
            used_chars += len(block)
            injected.append({"path": res["path"], "chars": res["chars"], "truncated": res["truncated"]})

        return {
            "context_block": "\n\n".join(blocks),
            "injected_files": injected,
            "blocked_files": blocked,
            "missing_files": missing,
            "ipi_flags": ipi_flags,
        }

    def assemble_messages(
        self,
        prompt: str,
        *,
        messages: Optional[List[Dict[str, Any]]] = None,
        context_files: Optional[List[str]] = None,
        tool_context: Optional[Dict[str, Any]] = None,
        max_file_chars: int = 8000,
        max_total_context_chars: int = 24000,
    ) -> Dict[str, Any]:
        """Build sanitized multi-turn message list + PolicyGuardian-verified file/tool context."""
        ipi_flags: List[str] = []
        normalized_turns: List[Dict[str, str]] = []

        for turn in messages or []:
            if not isinstance(turn, dict):
                continue
            role = str(turn.get("role") or "user").strip().lower()
            if role not in ("user", "assistant"):
                role = "user"
            raw_content = turn.get("content", "")
            if isinstance(raw_content, (dict, list)):
                raw_content = json.dumps(raw_content, ensure_ascii=False, default=str)
            clean_turn, turn_flags = sanitize_untrusted_text(scrub_secrets_from_text(str(raw_content)))
            ipi_flags.extend(turn_flags)
            if clean_turn.strip():
                normalized_turns.append({"role": role, "content": clean_turn})

        file_ctx = self.build_file_context(
            context_files,
            max_file_chars=max_file_chars,
            max_total_chars=max_total_context_chars,
        )
        ipi_flags.extend(file_ctx["ipi_flags"])

        tool_block = ""
        if tool_context:
            raw_tool = json.dumps(tool_context, ensure_ascii=False, indent=2, default=str)
            clean_tool, tool_flags = sanitize_untrusted_text(scrub_secrets_from_text(raw_tool))
            ipi_flags.extend(tool_flags)
            tool_block = f"### Tool Context\n```json\n{compress_worker_output(clean_tool, max_chars=4000)}\n```"

        clean_prompt, prompt_flags = sanitize_untrusted_text(scrub_secrets_from_text(prompt))
        ipi_flags.extend(prompt_flags)

        user_parts: List[str] = []
        if file_ctx["context_block"]:
            user_parts.append(file_ctx["context_block"])
        if tool_block:
            user_parts.append(tool_block)
        user_parts.append(clean_prompt)
        final_user_content = "\n\n".join(p for p in user_parts if p)

        # Ensure alternating/valid Anthropic message sequence ending with user turn
        assembled: List[Dict[str, Any]] = list(normalized_turns)
        if assembled and assembled[-1]["role"] == "user":
            assembled[-1] = {
                "role": "user",
                "content": f"{assembled[-1]['content']}\n\n{final_user_content}",
            }
        else:
            assembled.append({"role": "user", "content": final_user_content})

        # Flattened transcript for single-prompt fallback backends
        flattened_lines: List[str] = []
        for idx, m in enumerate(assembled, start=1):
            flattened_lines.append(f"[{idx} · {m['role'].upper()}]\n{m['content']}")
        flattened_prompt = "\n\n".join(flattened_lines)

        return {
            "messages": assembled,
            "flattened_prompt": flattened_prompt,
            "clean_prompt": clean_prompt,
            "injected_files": file_ctx["injected_files"],
            "blocked_files": file_ctx["blocked_files"],
            "missing_files": file_ctx["missing_files"],
            "ipi_flags": list(dict.fromkeys(ipi_flags)),
            "turns": len(assembled),
        }

    def _anthropic_tool_definitions(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": "read_workspace_file",
                "description": "Safely read a text file inside the Nix-Agent-2 workspace (PolicyGuardian-enforced).",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Workspace-relative file path to read."},
                        "max_chars": {"type": "integer", "description": "Optional character cap (default 8000)."},
                    },
                    "required": ["path"],
                },
            },
            {
                "name": "list_workspace_dir",
                "description": "List non-sensitive files and folders in a workspace directory.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Workspace-relative directory path (default '.')."},
                    },
                },
            },
            {
                "name": "search_workspace_text",
                "description": "Search for a text substring across workspace files (read-only, PolicyGuardian-enforced).",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Case-insensitive substring to search for."},
                        "path": {"type": "string", "description": "Optional subdirectory to narrow the search."},
                    },
                    "required": ["query"],
                },
            },
        ]

    def _dispatch_workspace_tool(self, name: str, tool_input: Dict[str, Any]) -> Dict[str, Any]:
        if name == "read_workspace_file":
            return self.read_workspace_file(
                str(tool_input.get("path", "")),
                max_chars=int(tool_input.get("max_chars", 8000)),
            )
        if name == "list_workspace_dir":
            return self.list_workspace_dir(str(tool_input.get("path", ".")))
        if name == "search_workspace_text":
            return self.search_workspace_text(
                str(tool_input.get("query", "")),
                rel_dir=str(tool_input.get("path", ".")),
            )
        return {"ok": False, "reason": f"Unsupported workspace tool: {name}"}

    def run_task(
        self,
        prompt: str,
        *,
        system_instruction: str = "",
        offline_mode: bool = False,
        max_tokens: int = 4096,
        context_files: Optional[List[str]] = None,
        messages: Optional[List[Dict[str, Any]]] = None,
        tool_context: Optional[Dict[str, Any]] = None,
        max_file_chars: int = 8000,
        max_total_context_chars: int = 24000,
        enable_tools: bool = True,
        max_tool_turns: int = 4,
    ) -> Dict[str, Any]:
        t0 = time.time()
        assembled = self.assemble_messages(
            prompt,
            messages=messages,
            context_files=context_files,
            tool_context=tool_context,
            max_file_chars=max_file_chars,
            max_total_context_chars=max_total_context_chars,
        )
        clean_prompt = assembled["clean_prompt"]
        ipi_flags = assembled["ipi_flags"]
        thinking_level = select_thinking_level(clean_prompt, complexity_score=4)
        status = self.runtime_status()
        sys_prompt = (
            system_instruction
            or "You are a senior Nix-Agent-2 engineering worker. Never modify frontend/."
        )
        tool_trace: List[Dict[str, Any]] = []

        # 1. Native Anthropic SDK multi-turn + safe workspace tool-use loop when configured and online
        err_note = ""
        if not offline_mode and status["mode"] == "live_anthropic":
            try:
                import anthropic  # type: ignore

                client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
                conv_messages: List[Dict[str, Any]] = list(assembled["messages"])
                tools = self._anthropic_tool_definitions() if enable_tools else []
                final_text_parts: List[str] = []

                for _turn in range(max(1, int(max_tool_turns))):
                    req_kwargs: Dict[str, Any] = {
                        "model": self.model,
                        "max_tokens": max_tokens,
                        "system": sys_prompt,
                        "messages": conv_messages,
                    }
                    if tools:
                        req_kwargs["tools"] = tools
                    msg = client.messages.create(**req_kwargs)
                    blocks = list(msg.content or [])
                    tool_uses = [b for b in blocks if getattr(b, "type", "") == "tool_use"]
                    text_chunks = [getattr(b, "text", "") for b in blocks if getattr(b, "type", "") == "text"]
                    if text_chunks:
                        final_text_parts.append("".join(text_chunks))

                    if not tool_uses:
                        break

                    # Record assistant tool_use turn and execute PolicyGuardian-gated workspace tools
                    conv_messages.append({"role": "assistant", "content": blocks})
                    tool_results: List[Dict[str, Any]] = []
                    for tu in tool_uses:
                        t_name = str(getattr(tu, "name", ""))
                        t_id = str(getattr(tu, "id", ""))
                        t_input = getattr(tu, "input", {}) or {}
                        out = self._dispatch_workspace_tool(t_name, t_input if isinstance(t_input, dict) else {})
                        tool_trace.append({"tool": t_name, "input": t_input, "ok": bool(out.get("ok")), "blocked": bool(out.get("blocked"))})
                        tool_results.append(
                            {
                                "type": "tool_result",
                                "tool_use_id": t_id,
                                "content": json.dumps(out, ensure_ascii=False, default=str),
                            }
                        )
                    conv_messages.append({"role": "user", "content": tool_results})

                text = "\n".join(p for p in final_text_parts if p).strip()
                return {
                    "ok": bool(text),
                    "engine": "claude_sdk",
                    "backend": "anthropic_api",
                    "model": self.model,
                    "thinking_level": thinking_level,
                    "ipi_flags": ipi_flags,
                    "turns": len(conv_messages),
                    "injected_files": assembled["injected_files"],
                    "blocked_files": assembled["blocked_files"],
                    "missing_files": assembled["missing_files"],
                    "tool_trace": tool_trace,
                    "text": text,
                    "latency_ms": round((time.time() - t0) * 1000.0, 1),
                }
            except Exception as exc:
                err_note = str(exc)

        # 2. Offline dry-run mode (still exercises full PolicyGuardian file/multi-turn injection)
        if offline_mode:
            return {
                "ok": True,
                "engine": "claude_sdk",
                "backend": "offline_dry_run",
                "model": self.model,
                "thinking_level": thinking_level,
                "ipi_flags": ipi_flags,
                "turns": assembled["turns"],
                "injected_files": assembled["injected_files"],
                "blocked_files": assembled["blocked_files"],
                "missing_files": assembled["missing_files"],
                "tool_trace": tool_trace,
                "text": (
                    f"[offline_mode] ClaudeSdkWorker ready ({status['mode']}). "
                    f"Turns: {assembled['turns']}, injected_files: {len(assembled['injected_files'])}, "
                    f"blocked_files: {len(assembled['blocked_files'])}, "
                    f"prompt sanitized ({len(clean_prompt)} chars)."
                ),
                "latency_ms": round((time.time() - t0) * 1000.0, 1),
            }

        # 3. Native Nix-Agent-2 ADK bridge fallback (with full multi-turn + PolicyGuardian file context)
        resp = call_adk_llm_structured(
            prompt=assembled["flattened_prompt"],
            model=self.model,
            system_instruction=sys_prompt,
            workspace=self.workspace,
            effort="High",
            tier="orchestrator",
        )
        return {
            "ok": bool(resp and resp.ok),
            "engine": "claude_sdk",
            "backend": resp.backend if resp else "none",
            "model": resp.model if resp else self.model,
            "thinking_level": thinking_level,
            "ipi_flags": ipi_flags,
            "turns": assembled["turns"],
            "injected_files": assembled["injected_files"],
            "blocked_files": assembled["blocked_files"],
            "missing_files": assembled["missing_files"],
            "tool_trace": tool_trace,
            "text": resp.text if resp else "",
            "error": (resp.error if resp else "") or err_note,
            "latency_ms": round((time.time() - t0) * 1000.0, 1),
        }
