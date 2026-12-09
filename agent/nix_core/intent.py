"""Intent understanding: turn vague, casual words into a structured, assumption-explicit request.

The system never blocks on clarifying questions. It infers what it can, lists its
assumptions so the user can correct them, and proceeds.
"""
from __future__ import annotations
import re
from .llm import LLMRouter, LLMUnavailable, LLMError

CREATIVE = {"reel", "reels", "video", "animation", "animate", "animated", "cinematic", "movie", "film", "scene",
            "short", "shorts", "tiktok", "instagram", "ad", "advert", "advertisement", "trailer", "3d", "2d",
            "blender", "storyboard", "edit", "montage", "viral", "story", "cartoon", "anime", "clip"}
CODER = {"app", "api", "bug", "fix", "code", "build", "website", "debug", "refactor", "test", "tests", "backend",
         "frontend", "script", "server", "function", "class", "endpoint", "database", "deploy", "error", "crash",
         "program", "tool", "cli", "bot", "dashboard", "python", "javascript", "node", "react", "html"}

STYLES = {    # order = priority: specific moods beat generic ones
    "dark": ["dark", "thriller", "horror", "noir", "mystery", "creepy"],
    "emotional": ["emotional", "sad", "heartfelt", "touching", "nostalgic"],
    "minimal": ["minimal", "minimalist", "clean", "pinterest", "aesthetic", "calm"],
    "playful": ["fun", "funny", "cute", "pixar", "comedy"],
    "hype": ["hype", "fast", "energetic", "trending", "punchy"],
    "cinematic": ["cinematic", "epic", "dramatic"],
}
FORMATS = {
    "3d": ["3d", "blender", "cgi", "render"],
    "2d": ["2d", "anime", "cartoon", "motion graphics", "animated", "animation"],
    "movie": ["movie", "film", "trailer", "scene", "short film"],
    "reel": ["reel", "reels", "tiktok", "shorts", "instagram", "ad", "advert", "advertisement", "viral"],
}


def _words(s):
    return set(re.findall(r"[a-z0-9]+", s.lower()))


def heuristic(goal: str, options: dict | None = None) -> dict:
    options = options or {}
    w = _words(goal)
    c, d = len(w & CREATIVE), len(w & CODER)
    domain = options.get("domain") or ("creative" if c > d else "coder" if d > c else ("creative" if c else "coder"))
    assumptions = []
    low = goal.lower()
    fmt = options.get("format")
    if not fmt:
        fmt = next((k for k in ("3d", "2d", "movie", "reel") if any(re.search(rf"\b{re.escape(t)}\b", low) for t in FORMATS[k])), "reel")
        if domain == "creative" and not any(t in low for t in sum(FORMATS.values(), [])):
            assumptions.append("No format given - assuming a vertical social-media reel.")
    style = options.get("style") or next((k for k, v in STYLES.items() if any(t in low for t in v)), None)
    if not style:
        style = "cinematic" if fmt in ("movie", "3d") else "hype" if fmt == "reel" else "playful"
        if domain == "creative":
            assumptions.append(f"No style given - assuming '{style}'.")
    m = re.search(r"(\d{1,3})\s*(?:-|\s)?\s*(?:s|sec|secs|seconds?)\b", low)
    duration = options.get("duration") or (int(m.group(1)) if m else None)
    if not duration:
        duration = 45 if fmt == "movie" else 25
        if domain == "creative":
            assumptions.append(f"No duration given - assuming {duration}s.")
    duration = max(5, min(int(duration), 180))
    stack = None
    if domain == "coder":
        stack = options.get("stack") or ("node" if re.search(r"\b(node|express|react|javascript|js)\b", low)
                                         else "web" if re.search(r"\b(website|landing|html|page|frontend)\b", low)
                                         else "python")
        if not options.get("stack"):
            assumptions.append(f"No stack given - assuming '{stack}'.")
    mode = options.get("mode") or ("debug" if re.search(r"\b(fix|bug|error|crash|broken|debug|traceback|fails?)\b", low) else "build")
    clarity = min(1.0, 0.35 + 0.15 * len(w & (CREATIVE | CODER)) + 0.1 * (len(w) > 6))
    return {"domain": domain, "format": fmt, "style": style, "duration": duration, "stack": stack, "mode": mode,
            "assumptions": assumptions, "clarity": round(clarity, 2), "source": "heuristic"}


def analyze(goal: str, router: LLMRouter | None, options: dict | None = None) -> dict:
    base = heuristic(goal, options)
    if not router or not router.available():
        return base
    sys_p = ("You interpret vague, casual requests for an AI agent platform. Infer intent generously and never ask "
             "questions; list your assumptions. Reply ONLY JSON: {\"domain\":\"creative|coder\",\"format\":\"reel|movie|2d|3d|\","
             "\"style\":\"cinematic|hype|emotional|minimal|dark|playful\",\"duration\":int seconds,\"stack\":\"python|node|web|\","
             "\"mode\":\"build|debug\",\"assumptions\":[str],\"clarity\":0-1}")
    try:
        got = router.json(sys_p, f"User request: {goal}\nHints: {base}", tier="fast", temperature=0.2)
        if isinstance(got, dict):
            for k in ("domain", "format", "style", "stack", "mode"):
                if got.get(k) and not (options or {}).get(k):
                    base[k] = got[k]
            if isinstance(got.get("duration"), (int, float)) and not (options or {}).get("duration"):
                base["duration"] = max(5, min(int(got["duration"]), 180))
            if isinstance(got.get("assumptions"), list):
                base["assumptions"] = [str(a) for a in got["assumptions"]][:8]
            base["source"] = "llm"
    except (LLMUnavailable, LLMError, ValueError):
        pass
    return base
