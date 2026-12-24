"""Critique-Triggered Web Self-Correction Sub-Agent for Aether v4.0.

When the user declares a generation is wrong, flawed, or needs fixing:
1. Diagnoses the current Blender scene + Spatial QA + Utility Health Report.
2. Researches Blender StackExchange, Blender 5.2 docs, and Wikimedia for targeted fixes.
3. Builds a structured Repair Proposal (stored in `STATE.pending_repair_proposal`)
   for user review ([Approve & Apply] / [Rollback]) before mutating the scene.
4. Persists verified lessons into `LEARNING` / `BlenderRAG` after successful execution.
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List

from ..core.state import STATE
from ..providers import PROVIDER_REGISTRY

_UA = {"User-Agent": "AetherBlenderAI/4.0 (https://blender.org)"}

_CRITIQUE_PATTERNS = (
    r"\b(wrong|broken|mistake|flaw|ugly|fake|terrible|bad|awful|horrible)\b",
    r"\b(not right|doesn'?t look|does not look|looks off|looks bad|too dark|too bright)\b",
    r"\b(floating|clipping|overlapping|intersecting|stretched|inside out)\b",
    r"\b(redo|fix this|fix it|fix the|completely wrong|failed)\b",
)


def is_critique_prompt(prompt: str) -> bool:
    """Return True if the user is reporting a mistake/flaw in the current scene."""
    low = (prompt or "").strip().lower()
    if not low:
        return False
    return any(re.search(p, low) for p in _CRITIQUE_PATTERNS)


def _http_get_json(url: str, timeout: float = 4.5) -> Dict[str, Any]:
    req = urllib.request.Request(url, headers=_UA, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def research_blender_fix_online(critique: str, context_hint: str = "") -> List[Dict[str, str]]:
    """Query Blender StackExchange API + Wikipedia for targeted 3D/Blender 5.2 fixes."""
    findings: List[Dict[str, str]] = []
    q = f"{critique} {context_hint}".strip()
    short_q = " ".join(q.split()[:6])

    # 1. Blender StackExchange Q&A search (public read-only API, no key required)
    try:
        enc = urllib.parse.quote(short_q)
        se_url = (
            f"https://api.stackexchange.com/2.3/search/advanced?order=desc&sort=relevance"
            f"&q={enc}&site=blender&pagesize=3&filter=default"
        )
        data = _http_get_json(se_url, timeout=4.5)
        for item in (data.get("items") or [])[:3]:
            title = str(item.get("title") or "").strip()
            link = str(item.get("link") or "").strip()
            tags = ", ".join(item.get("tags") or [])
            if title:
                findings.append({"source": "Blender StackExchange", "title": title[:110], "tags": tags, "url": link})
    except Exception:
        pass

    # 2. Wikipedia technical/design fallback
    if len(findings) < 2:
        try:
            enc_w = urllib.parse.quote(f"3D rendering {short_q}")
            w_url = (
                f"https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch={enc_w}"
                f"&srlimit=2&utf8=1&format=json"
            )
            w_data = _http_get_json(w_url, timeout=4.0)
            for item in (w_data.get("query", {}).get("search") or [])[:2]:
                title = str(item.get("title") or "").strip()
                if title:
                    findings.append({"source": "Wikipedia", "title": title[:110], "tags": "reference", "url": ""})
        except Exception:
            pass

    return findings


def build_repair_proposal(
    critique: str,
    scene_summary: Dict[str, Any],
    health_report: Dict[str, Any],
    provider_id: str = "",
    model_id: str = "",
) -> Dict[str, Any]:
    """Diagnose the flaw, research online, and create a reviewable Repair Proposal Card."""
    issues = health_report.get("issues") or []
    issue_hint = issues[0].get("category", "") if issues else ""
    web_findings = research_blender_fix_online(critique, context_hint=issue_hint)

    findings_text = "\n".join(
        f"- [{f['source']}] {f['title']} ({f['tags']})" for f in web_findings
    ) or "- Using local Blender 5.2 best-practice rules (offline fallback)"

    diagnosis = (
        f"User reported: '{critique}'. "
        f"Scene currently has {scene_summary.get('object_count', 0)} object(s), "
        f"Health Score: {health_report.get('score', '--')}/100, "
        f"Detected {len(issues)} utility issue(s)."
    )

    proposed_plan = (
        f"REPAIR PLAN FOR: {critique}\n"
        f"1. Diagnose & preserve good scene elements (do NOT wipe unrelated work).\n"
        f"2. Apply targeted Blender 5.2 fixes informed by web research:\n{findings_text}\n"
        f"3. Run 7-Point Utility Health Check + Spatial QA to confirm the flaw is resolved."
    )

    pid = provider_id or STATE.active_provider or "builtin_autonomous"
    mid = model_id or STATE.active_model or ""
    if pid != "builtin_autonomous":
        try:
            prov = PROVIDER_REGISTRY.get(pid)
            prompt = (
                "You are Aether's Senior Blender 5.2 Debugger. The user reported a flaw in the scene.\n"
                f"USER CRITIQUE: {critique}\n"
                f"DIAGNOSIS: {diagnosis}\n"
                f"UTILITY ISSUES: {json.dumps(issues[:5])}\n"
                f"WEB RESEARCH FINDINGS:\n{findings_text}\n\n"
                "Write a concise, actionable 3-5 step repair plan (to be reviewed by the user before applying). "
                "Return JSON: {\"thought\": \"diagnosis\", \"final_answer\": \"<concise repair plan>\", \"done\": true, \"tool_calls\": []}"
            )
            turn = prov.chat_turn([{"role": "user", "content": prompt}], scene_summary, [], model_id=mid)
            if turn.final_answer and len(turn.final_answer) > 30:
                proposed_plan = turn.final_answer
        except Exception as exc:
            STATE.log(f"Repair proposal LLM fallback: {exc}")

    proposal = {
        "ok": True,
        "critique": critique,
        "diagnosis": diagnosis,
        "web_findings": web_findings,
        "proposed_plan": proposed_plan,
        "execution_prompt": (
            f"APPLY REVIEWED FIX (DO NOT WIPE GOOD OBJECTS): {critique}\n"
            f"RESEARCHED FIX PLAN:\n{proposed_plan}\n"
            f"Execute the exact Blender 5.2 fixes now and verify with Spatial QA."
        ),
        "created_at": time.time(),
        "approved": False,
    }
    STATE.pending_repair_proposal = proposal
    return proposal
