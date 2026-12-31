"""Suggest a better-suited model for what is being typed."""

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
    r"\b(?:code|coding|bugs?|debug(?:ging)?|tests?|refactor(?:ing|ed)?|servers?|scripts?"
    r"|functions?|compile|stack\s*trace|exceptions?|python|javascript|typescript|rust)\b"
    r"|كود|برمج|الباج|باج ",
    re.IGNORECASE,
)

_IMAGE_RE = re.compile(
    r"\b(?:images?|pictures?|photos?|logos?|posters?|thumbnails?|illustrations?|mockups?|banners?)\b"
    r"|صور[ةه]?|لوجو|بوستر|بانر",
    re.IGNORECASE,
)

# A picture word alone is not a request to make one ("fix the logo alignment").
_MAKE_RE = re.compile(
    r"\b(?:make|create|design|generate|draw|edit|retouch)\b|صمم|اعمل|ارسم|ولد|عدل",
    re.IGNORECASE,
)

_HARD_RE = re.compile(
    r"\b(?:architect(?:ure)?|trade-?offs?|research|analy[sz]e|analysis|audit|strategy|roadmap"
    r"|design\s+the\s+system|prove)\b"
    r"|حلل|تحليل|بحث|خطة",
    re.IGNORECASE,
)

_PRIVATE_RE = re.compile(
    r"\b(?:offline|private(?:ly)?|confidential|on\s+(?:this|my)\s+(?:pc|device|computer))\b"
    r"|بدون\s*(?:نت|انترنت|إنترنت)|خاص\s+جدا",
    re.IGNORECASE,
)

_QUESTION_START_RE = re.compile(
    r"^(?:what|who|when|where|why|how|is|are|can|does|do|define|translate"
    r"|ما|من|متى|أين|اين|كيف|هل|كم)\b",
    re.IGNORECASE,
)

# Per kind: models in order of preference, extra models that are already good
# enough (no card), and the reason shown.
_ROUTES: dict[str, tuple[tuple[str, ...], tuple[str, ...], str]] = {
    "private": (
        ("local:Qwen3.5-9B-Q4_K_M", "local:Qwen3.8-27B-UD-Q4_K_M", "local:"),
        (),
        "Runs on this PC, so the text stays here.",
    ),
    "video": (
        ("gemini-4-hydrogen-high", "gemini-helium-high", "claude-sonnet-5-5-high"),
        ("gemini-4-hydrogen-xhigh", "claude-opus-5-5-high"),
        "Best suited for video, motion graphics, and animation work.",
    ),
    "image": (
        ("gemini-desktop/neon", "gemini-desktop/helium"),
        (),
        "The Gemini app can generate the pictures.",
    ),
    "code": (
        ("claude-sonnet-5-5-high", "claude-opus-5-5-medium", "gemini-4-hydrogen-high"),
        ("claude-opus-5-5-high",),
        "Best suited for coding, debugging, and refactoring tasks.",
    ),
    "hard": (
        ("claude-opus-5-5-high", "gemini-4-hydrogen-xhigh", "claude-sonnet-5-5-high"),
        (),
        "Deeper reasoning for planning, research, and analysis.",
    ),
    "quick": (
        ("gemini-4-neon-low", "gemini-helium-low", "upstage/solar-mini-4-5:free"),
        ("gemini-4-neon-medium", "gemini-4-carbon-low", "local:"),
        "Faster and lighter model for a quick question.",
    ),
}


def _classify(text: str) -> str | None:
    if len(text) < _MIN_LEN:
        return None
    for kind, pattern in (
        ("private", _PRIVATE_RE),
        ("video", _VIDEO_RE),
        ("code", _CODE_RE),
        ("image", _IMAGE_RE),
        ("hard", _HARD_RE),
    ):
        if pattern.search(text) and (kind != "image" or _MAKE_RE.search(text)):
            return kind
    if len(text) <= _QUICK_MAX_LEN and (
        text.endswith(("?", "؟")) or _QUESTION_START_RE.search(text)
    ):
        return "quick"
    return None


def _matches(model: str, wanted: str) -> bool:
    """``local:`` stands for any local model; everything else is an exact id."""
    return model.startswith(wanted) if wanted.endswith(":") else model == wanted


def recommend(message: str, models: list[str], current: str) -> dict[str, str] | None:
    """Return a model recommendation dict, or None when no switch is useful."""
    kind = _classify(message.strip())
    if kind is None:
        return None
    preferred, fine, reason = _ROUTES[kind]
    # The first choice and anything listed as good enough need no card.
    best = next((m for wanted in preferred for m in models if _matches(m, wanted)), None)
    if best is None or best == current or any(_matches(current, w) for w in fine):
        return None
    if kind in ("quick", "private") and any(_matches(current, w) for w in preferred):
        return None
    return {"kind": kind, "model": best, "reason": reason}
