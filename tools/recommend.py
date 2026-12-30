"""Recommend a better model for video, code, or quick-question prompts."""

from __future__ import annotations

import re

_MIN_LEN = 4
_QUICK_MAX_LEN = 140

_VIDEO_RE = re.compile(
    r"(?:\breels?\b|\bmotion\s+graphics?\b|\bvideos?\b|\banimat(?:ion|e|ed|ing)\b"
    r"|\bafter\s*effects\b|\bblender\b|\bvfx\b|\bmontage\b"
    r"|ريلز?|موشن|فيديو|[أا]نيميشن|[أا]فتر\s*[إا]فكت|بلندر|مونتاج)",
    re.IGNORECASE,
)

_CODE_RE = re.compile(
    r"\b(?:code|coding|bugs?|debug(?:ging)?|tests?|refactor(?:ing|ed)?|servers?|scripts?)\b",
    re.IGNORECASE,
)

_QUESTION_START_RE = re.compile(
    r"^(?:what|who|when|where|why|how|is|are|can|does|do|define|translate"
    r"|ما|من|متى|أين|اين|كيف|هل|كم)\b",
    re.IGNORECASE,
)

_ROUTES: dict[str, tuple[str, str]] = {
    "video": (
        "gemini-4-hydrogen-high",
        "Best suited for video, motion graphics, and animation work.",
    ),
    "code": (
        "claude-sonnet-5-5-high",
        "Best suited for coding, debugging, and refactoring tasks.",
    ),
    "quick": (
        "gemini-4-neon-low",
        "Faster and lighter model for a quick question.",
    ),
}


def _classify(text: str) -> str | None:
    if len(text) < _MIN_LEN:
        return None
    if _VIDEO_RE.search(text):
        return "video"
    if _CODE_RE.search(text):
        return "code"
    if len(text) <= _QUICK_MAX_LEN and (
        text.endswith(("?", "؟")) or _QUESTION_START_RE.search(text)
    ):
        return "quick"
    return None


def recommend(message: str, models: list[str], current: str) -> dict[str, str] | None:
    """Return a model recommendation dict, or None when no switch is useful."""
    kind = _classify(message.strip())
    if kind is None:
        return None
    model, reason = _ROUTES[kind]
    if model == current or model not in models:
        return None
    return {"kind": kind, "model": model, "reason": reason}
