"""Assumption-explicit intent analyzer for Nix-Agent-2 (ported & hardened from Nix Agent 3).

Turns vague, casual prompts into structured intent with explicit assumptions
without blocking on multi-step questionnaires. Works 100% offline via heuristics
and optionally refines via any connected Nix-Agent-2 LLM callable.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable, Dict, Optional

CREATIVE_TOKENS = frozenset({
    "reel", "reels", "video", "animation", "animate", "animated", "cinematic",
    "movie", "film", "scene", "short", "shorts", "tiktok", "instagram", "ad",
    "advert", "advertisement", "trailer", "3d", "2d", "blender", "storyboard",
    "edit", "montage", "viral", "story", "cartoon", "anime", "clip", "ektifa",
})

CODER_TOKENS = frozenset({
    "app", "api", "bug", "fix", "code", "build", "website", "debug", "refactor",
    "test", "tests", "backend", "frontend", "script", "server", "function",
    "class", "endpoint", "database", "deploy", "error", "crash", "program",
    "tool", "cli", "bot", "dashboard", "python", "javascript", "node", "react", "html",
})

STYLES = {
    "dark": ["dark", "thriller", "horror", "noir", "mystery", "creepy"],
    "emotional": ["emotional", "sad", "heartfelt", "touching", "nostalgic"],
    "minimal": ["minimal", "minimalist", "clean", "pinterest", "aesthetic", "calm"],
    "playful": ["fun", "funny", "cute", "pixar", "comedy"],
    "hype": ["hype", "fast", "energetic", "trending", "punchy"],
    "cinematic": ["cinematic", "epic", "dramatic", "luxury", "fintech"],
}

FORMATS = {
    "3d": ["3d", "blender", "cgi", "render"],
    "2d": ["2d", "anime", "cartoon", "motion graphics", "animated", "animation"],
    "movie": ["movie", "film", "trailer", "scene", "short film"],
    "reel": ["reel", "reels", "tiktok", "shorts", "instagram", "ad", "advert", "advertisement", "viral"],
}


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def _extract_json_obj(raw: str) -> Optional[Dict[str, Any]]:
    t = (raw or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.S)
    try:
        val = json.loads(t)
        return val if isinstance(val, dict) else None
    except json.JSONDecodeError:
        pass
    s, e = t.find("{"), t.rfind("}")
    if s != -1 and e > s:
        try:
            val = json.loads(t[s : e + 1])
            return val if isinstance(val, dict) else None
        except json.JSONDecodeError:
            return None
    return None


def heuristic_intent(goal: str, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Deterministic offline intent classifier with explicit assumptions."""
    opts = dict(options or {})
    low = (goal or "").lower()
    w = _words(goal)
    c_hits, d_hits = len(w & CREATIVE_TOKENS), len(w & CODER_TOKENS)
    domain = opts.get("domain") or (
        "creative" if c_hits > d_hits else "coder" if d_hits > c_hits else ("creative" if c_hits else "coder")
    )
    assumptions: list[str] = []

    fmt = opts.get("format")
    if not fmt:
        fmt = next(
            (k for k in ("3d", "2d", "movie", "reel")
             if any(re.search(rf"\b{re.escape(t)}\b", low) for t in FORMATS[k])),
            "reel",
        )
        if domain == "creative" and not any(t in low for t in sum(FORMATS.values(), [])):
            assumptions.append("No format specified — assuming a 9:16 vertical reel.")

    style = opts.get("style") or next(
        (k for k, words in STYLES.items() if any(t in low for t in words)), None
    )
    if not style:
        style = "cinematic" if fmt in ("movie", "3d") else "hype" if fmt == "reel" else "playful"
        if domain == "creative":
            assumptions.append(f"No mood/style specified — assuming '{style}'.")

    m = re.search(r"(\d{1,3})\s*(?:-|\s)?\s*(?:s|sec|secs|seconds?)\b", low)
    duration = opts.get("duration") or (int(m.group(1)) if m else None)
    if not duration:
        duration = 45 if fmt == "movie" else 30
        if domain == "creative":
            assumptions.append(f"No duration specified — assuming {duration}s.")
    duration = max(5, min(int(duration), 180))

    brand = opts.get("brand") or ("ektifa" if ("ektifa" in low or "اكتفاء" in (goal or "")) else None)

    stack = None
    if domain == "coder":
        stack = opts.get("stack") or (
            "node" if re.search(r"\b(node|express|react|javascript|js|electron)\b", low)
            else "web" if re.search(r"\b(website|landing|html|page|frontend)\b", low)
            else "python"
        )
        if not opts.get("stack"):
            assumptions.append(f"No stack specified — assuming '{stack}'.")

    mode = opts.get("mode") or (
        "debug" if re.search(r"\b(fix|bug|error|crash|broken|debug|traceback|fails?)\b", low) else "build"
    )
    clarity = min(1.0, 0.35 + 0.15 * len(w & (CREATIVE_TOKENS | CODER_TOKENS)) + 0.1 * (len(w) > 6))
    return {
        "domain": domain,
        "format": fmt,
        "style": style,
        "duration": duration,
        "brand": brand,
        "stack": stack,
        "mode": mode,
        "assumptions": assumptions,
        "clarity": round(clarity, 2),
        "source": "heuristic",
    }


def analyze_intent(
    goal: str,
    llm_fn: Optional[Callable[[str, str], str]] = None,
    options: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Analyze user goal offline first, optionally refining via a live LLM callable(system, prompt) -> str."""
    base = heuristic_intent(goal, options)
    if not llm_fn:
        return base
    sys_p = (
        "You interpret vague requests for Nix-Agent-2. Infer intent generously without asking questions "
        "and list assumptions. Reply ONLY with valid JSON: "
        '{"domain":"creative|coder","format":"reel|movie|2d|3d","style":"cinematic|hype|emotional|minimal|dark|playful",'
        '"duration":int,"stack":"python|node|web|null","mode":"build|debug","assumptions":[str],"clarity":0.0}' 
    )
    try:
        raw = llm_fn(sys_p, f"Goal: {goal}\nBaseline hints: {json.dumps(base)}")
        got = _extract_json_obj(raw)
        if got:
            opts = options or {}
            for k in ("domain", "format", "style", "stack", "mode"):
                if got.get(k) and not opts.get(k):
                    base[k] = got[k]
            if isinstance(got.get("duration"), (int, float)) and not opts.get("duration"):
                base["duration"] = max(5, min(int(got["duration"]), 180))
            if isinstance(got.get("assumptions"), list):
                base["assumptions"] = [str(a)[:200] for a in got["assumptions"][:8]]
            base["source"] = "llm"
    except Exception:
        pass
    return base
