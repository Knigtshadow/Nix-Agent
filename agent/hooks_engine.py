"""Lifecycle hooks for Orion (Claude Code Hooks parity, stdlib only).

Hooks run custom commands at precise points in the agent execution loop:

    SessionStart        once, before the first model invocation
    UserPromptSubmit    when the user submits a prompt (blockable via exit code 2)
    PreToolUse          before a tool executes (blockable; gate: allow/auto_approve/
                        ask/force_ask/deny/deny_unless_prior_grant; may overwrite args)
    PostToolUse         after a tool completes
    PostToolUseFailure  after a tool fails with an error
    PreInvocation       before each model call (inject steps, terminate)
    PostInvocation      after each model call (inject steps, force_continue)
    PreCompact          before conversation compaction
    PostCompact         after conversation compaction
    SubagentStart       when a subagent starts
    SubagentStop        when a subagent finishes
    Stop                when the loop ends (blockable via exit code 2; "continue" re-enters)

Configuration is merged across:
    1. Global:    ``~/.gemini/config/hooks.json`` (highest authority, never overwritten)
    2. Workspace: ``.agents/hooks.json``
    3. Local:     ``.orion/hooks.local.json``

Decision precedence (strict, non-downgradable):
    deny (5) > force_ask (4) > ask / deny_unless_prior_grant (3) > allow / auto_approve (1)
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

DECISION_RANK: dict[str, int] = {
    "deny": 5,
    "force_ask": 4,
    "ask": 3,
    "deny_unless_prior_grant": 3,
    "allow": 1,
    "auto_approve": 1,
}

BLOCKABLE_EVENTS: frozenset[str] = frozenset({
    "PreToolUse",
    "UserPromptSubmit",
    "Stop",
})

TOOL_MATCH_EVENTS: frozenset[str] = frozenset({
    "PreToolUse",
    "PostToolUse",
    "PostToolUseFailure",
})

SUPPORTED_EVENTS: frozenset[str] = frozenset({
    "SessionStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "PostToolUseFailure",
    "PreInvocation",
    "PostInvocation",
    "PreCompact",
    "PostCompact",
    "SubagentStart",
    "SubagentStop",
    "Stop",
})

_TOOL_ALIASES: dict[str, tuple[str, ...]] = {
    "Bash": ("Bash", "run_command", "shell", "terminal"),
    "Edit": ("Edit", "edit_file"),
    "Write": ("Write", "write_file"),
    "Read": ("Read", "read_file"),
    "Glob": ("Glob", "glob_files"),
    "Grep": ("Grep", "search"),
    "WebFetch": ("WebFetch", "fetch_url"),
    "WebSearch": ("WebSearch", "web_search"),
}

_IF_EXPR_RE = re.compile(r"^\s*([^()]+?)\s*\((.*)\)\s*$")


def _load_file(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def discover_hooks(workspace: Path, home_dir: Path | None = None) -> dict:
    """Merge global -> workspace -> local hooks without letting workspace/local overwrite global.

    Global hooks keep their canonical names and cannot be replaced or disabled by
    workspace (`.agents/hooks.json`) or local (`.orion/hooks.local.json`) configs.
    Colliding workspace/local hook names are namespaced (`workspace:<name>`, `local:<name>`)
    so both tiers execute and strict decision precedence (`deny` wins) always holds.
    """
    home = Path(home_dir) if home_dir is not None else Path(os.path.expanduser("~"))
    ws = Path(workspace)
    tiers = (
        ("global", home / ".gemini" / "config" / "hooks.json"),
        ("workspace", ws / ".agents" / "hooks.json"),
        ("local", ws / ".orion" / "hooks.local.json"),
    )

    merged: dict[str, dict] = {}
    for tier_name, cfg_path in tiers:
        raw = _load_file(cfg_path)
        for name, spec in raw.items():
            if not isinstance(spec, dict):
                continue
            if spec.get("enabled", True) is False:
                # Never allow a lower tier to disable an already-registered global hook.
                continue
            entry_spec = dict(spec)
            entry_spec.setdefault("_tier", tier_name)
            if name not in merged:
                merged[name] = entry_spec
            else:
                # Preserve existing higher-authority hook; namespace lower-tier hook.
                scoped_name = f"{tier_name}:{name}"
                idx = 2
                while scoped_name in merged:
                    scoped_name = f"{tier_name}:{name}:{idx}"
                    idx += 1
                merged[scoped_name] = entry_spec
    return merged


def _match_single(pattern: str, tool_name: str) -> bool:
    pat = pattern.strip()
    if not pat or pat == "*":
        return True
    if pat == tool_name:
        return True
    aliases = _TOOL_ALIASES.get(pat)
    if aliases and tool_name in aliases:
        return True
    if fnmatch.fnmatchcase(tool_name, pat):
        return True
    try:
        return re.fullmatch(pat, tool_name) is not None
    except re.error:
        return False


def _match(matcher: str, tool_name: str) -> bool:
    """Match a tool name against exact, pipe (`Edit|Write`), comma (`Edit,Write`), glob, or regex."""
    m = (matcher or "").strip()
    if not m or m == "*":
        return True
    # Full regex check first so complex grouped regexes like ^(Edit|Write)$ work natively
    if m == tool_name:
        return True
    try:
        if re.fullmatch(m, tool_name) is not None:
            return True
    except re.error:
        pass
    # Comma- and pipe-separated matchers (e.g. "Edit|Write", "Bash, Edit")
    for comma_part in m.split(","):
        for pipe_part in comma_part.split("|"):
            if _match_single(pipe_part, tool_name):
                return True
    return False


def _extract_arg_candidates(args: Any) -> list[str]:
    if not isinstance(args, dict):
        return [str(args)] if args is not None else []
    candidates: list[str] = []
    for primary in ("command", "cmd", "path", "file_path", "target", "url", "pattern", "query"):
        val = args.get(primary)
        if val is not None and str(val).strip():
            candidates.append(str(val).strip())
    for k, v in args.items():
        if k in ("command", "cmd", "path", "file_path", "target", "url", "pattern", "query"):
            continue
        if isinstance(v, (str, int, float, bool)) and str(v).strip():
            candidates.append(str(v).strip())
    try:
        candidates.append(json.dumps(args, sort_keys=True, ensure_ascii=False))
    except Exception:  # noqa: BLE001
        pass
    return candidates


def _match_if(condition: str, tool_name: str, args: dict | None) -> bool:
    """Evaluate Claude Code style `if` matcher such as `Bash(rm *)` or `Edit(*.py)`."""
    cond = (condition or "").strip()
    if not cond:
        return True
    m = _IF_EXPR_RE.match(cond)
    if m:
        tool_pat, arg_pat = m.group(1).strip(), m.group(2).strip()
        if not _match(tool_pat, tool_name):
            return False
        if not arg_pat or arg_pat == "*":
            return True
        candidates = _extract_arg_candidates(args)
        for cand in candidates:
            if fnmatch.fnmatchcase(cand, arg_pat):
                return True
            if "*" not in arg_pat and "?" not in arg_pat and arg_pat in cand:
                return True
        return False
    # Bare condition without parentheses: match against tool name or primary arg text
    if _match(cond, tool_name):
        return True
    for cand in _extract_arg_candidates(args):
        if fnmatch.fnmatchcase(cand, cond):
            return True
    return False


def _run_handler(handler: dict, payload: dict, workspace: Path, event: str = "") -> dict:
    command = str(handler.get("command") or "").strip()
    if not command:
        return {}
    timeout = max(1, min(int(handler.get("timeout") or 30), 120))
    fail_closed = bool(handler.get("failClosed") or handler.get("fail_closed"))
    try:
        proc = subprocess.run(
            command,
            shell=True,
            cwd=str(workspace),
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except Exception as exc:  # noqa: BLE001
        if fail_closed:
            return {"decision": "deny", "reason": f"Hook failed closed ({type(exc).__name__}): {exc}"}
        return {}

    parsed: dict = {}
    stdout = (proc.stdout or "").strip()
    if stdout:
        try:
            obj = json.loads(stdout)
            if isinstance(obj, dict):
                parsed = obj
        except ValueError:
            if fail_closed and proc.returncode != 2:
                return {"decision": "deny", "reason": f"Hook failed closed: invalid JSON output (exit {proc.returncode})"}

    # Claude Code exit-code 2 blocking semantics on blockable events
    if proc.returncode == 2 and event in BLOCKABLE_EVENTS:
        stderr_msg = (proc.stderr or "").strip()
        reason = (
            parsed.get("reason")
            or stderr_msg
            or (stdout if not parsed else "")
            or f"Hook blocked {event} (exit code 2)"
        )
        parsed["decision"] = "deny"
        parsed["reason"] = str(reason)[:600]
        parsed["exitCode"] = 2
        return parsed

    if proc.returncode != 0 and fail_closed:
        err_msg = (proc.stderr or stdout or f"exit code {proc.returncode}").strip()
        return {"decision": "deny", "reason": f"Hook failed closed (exit {proc.returncode}): {err_msg[:400]}"}

    return parsed


def _merge_decision(merged: dict, result: dict) -> None:
    """Merge a single handler result into `merged` enforcing strict DECISION_RANK precedence."""
    new_dec = result.get("decision")
    if isinstance(new_dec, str) and new_dec.strip():
        cur_dec = merged.get("decision")
        new_rank = DECISION_RANK.get(new_dec, 0)
        cur_rank = DECISION_RANK.get(cur_dec, -1) if cur_dec else -1
        if new_rank > cur_rank:
            merged["decision"] = new_dec
            if result.get("reason"):
                merged["reason"] = result["reason"]
        elif new_rank == cur_rank and new_rank > 0:
            if not merged.get("reason") and result.get("reason"):
                merged["reason"] = result["reason"]
    elif result.get("reason") and not merged.get("reason"):
        merged["reason"] = result["reason"]

    if result.get("exitCode") == 2 and merged.get("decision") == "deny":
        merged["exitCode"] = 2

    if result.get("terminationBehavior"):
        if merged.get("terminationBehavior") != "terminate":
            merged["terminationBehavior"] = result["terminationBehavior"]

    if isinstance(result.get("overwrite"), dict):
        merged.setdefault("overwrite", {}).update(result["overwrite"])
    if isinstance(result.get("permissionOverrides"), list):
        merged.setdefault("permissionOverrides", []).extend(
            str(x) for x in result["permissionOverrides"]
        )
    steps = result.get("injectSteps")
    if isinstance(steps, list):
        merged["injectSteps"].extend(s for s in steps if isinstance(s, dict))


def run_event(event: str, hooks: dict, payload: dict, workspace: Path) -> dict:
    """Run every matching handler registered for `event` (in parallel) and merge decisions.

    Returns a dict with optional keys: decision, reason, overwrite,
    permissionOverrides, injectSteps, terminationBehavior.
    Strict severity for tool gating:
        deny (5) > force_ask (4) > ask / deny_unless_prior_grant (3) > allow / auto_approve (1).
    """
    merged: dict = {"injectSteps": []}
    tool_call = payload.get("toolCall") if isinstance(payload, dict) else None
    tool_name = str((tool_call or {}).get("name") or "")
    tool_args = (tool_call or {}).get("args") if isinstance(tool_call, dict) else None

    tasks: list[dict] = []
    for _name, spec in (hooks or {}).items():
        if not isinstance(spec, dict):
            continue
        entries = spec.get(event, [])
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            if event in TOOL_MATCH_EVENTS:
                if not _match(str(entry.get("matcher") or ""), tool_name):
                    continue
                if entry.get("if") and not _match_if(str(entry["if"]), tool_name, tool_args):
                    continue
            for handler in entry.get("hooks", []) or []:
                if not isinstance(handler, dict):
                    continue
                if event in TOOL_MATCH_EVENTS and handler.get("if"):
                    if not _match_if(str(handler["if"]), tool_name, tool_args):
                        continue
                tasks.append(handler)

    if not tasks:
        merged.pop("injectSteps", None)
        return merged

    if len(tasks) == 1:
        results = [_run_handler(tasks[0], dict(payload), workspace, event=event)]
    else:
        max_workers = min(8, len(tasks))
        with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="orion-hook") as pool:
            futures = [
                pool.submit(_run_handler, h, dict(payload), workspace, event)
                for h in tasks
            ]
            results = [f.result() for f in futures]

    for res in results:
        if isinstance(res, dict) and res:
            _merge_decision(merged, res)

    if not merged.get("injectSteps"):
        merged.pop("injectSteps", None)
    return merged


def inject_messages(inject_steps: list[dict]) -> list[dict]:
    """Convert hook injectSteps into chat messages for the model."""
    out: list[dict] = []
    for step in inject_steps or []:
        if isinstance(step.get("systemMessage"), dict):
            content = (
                step["systemMessage"].get("systemMessage")
                or step["systemMessage"].get("text")
                or ""
            )
            if content:
                out.append({"role": "system", "content": f"[hook] {content}"})
        elif isinstance(step.get("userMessage"), str):
            out.append({"role": "user", "content": step["userMessage"]})
        elif isinstance(step.get("ephemeralMessage"), str):
            out.append({"role": "system", "content": f"[ephemeral hook] {step['ephemeralMessage']}"})
        elif isinstance(step.get("errorMessage"), dict):
            msg = step["errorMessage"].get("userMessage") or "Blocked by hook policy."
            out.append({"role": "user", "content": f"[policy] {msg}"})
    return out


def gate_decision(
    decision: str | None,
    preset: str,
    prior_grants: set[str] | list[str] | tuple[str, ...] | frozenset[str] | bool | None = None,
    tool_name: str = "",
) -> str:
    """Map a hook decision to an action for the backend.

    Returns one of: allow, ask, force_ask, deny.
    Honors `prior_grants` for `deny_unless_prior_grant`.
    """
    if decision == "deny":
        return "deny"
    if decision == "force_ask":
        return "force_ask"
    if decision == "ask":
        # Turbo never auto-approves: user confirmation is always required.
        return "ask"
    if decision == "deny_unless_prior_grant":
        if prior_grants is True:
            return "allow"
        if isinstance(prior_grants, (set, list, tuple, frozenset)):
            if tool_name:
                if tool_name in prior_grants or "*" in prior_grants:
                    return "allow"
            elif prior_grants:
                return "allow"
        return "deny"
    if decision in ("auto_approve", "allow", None, ""):
        return "allow"
    return "allow"
