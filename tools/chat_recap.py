"""What was said in this chat, for an agent that did not hear it: after a restart, or when another model answered in between."""
from __future__ import annotations

from collections import Counter

TURNS, EACH, MOST = 10, 900, 6000


def recap(rows: list[dict], since: float = 0) -> str:
    """rows: the chat's messages in order (role, content, name, created), the request being answered last. '' when nothing was missed."""
    rows = list(rows)
    last = max((i for i, r in enumerate(rows) if r.get("role") == "user"), default=len(rows))   # the request itself is sent anyway
    rows = [r for r in rows[:last] if float(r.get("created") or 0) > since]
    said = [(r["role"], str(r["content"]).strip()) for r in rows
            if r.get("role") in ("user", "assistant") and str(r.get("content") or "").strip() and not str(r["content"]).startswith("[Compacted Context]")]
    if not said:
        return ""
    lines = [f"{'User' if who == 'user' else 'Answer'}: {text if len(text) <= EACH else text[:EACH] + ' ...'}" for who, text in said[-TURNS:]]
    first = next((text for who, text in said if who == "user"), "")
    while len("\n".join(lines)) > MOST and len(lines) > 1:
        lines.pop(0)
    if first and not any(first[:200] in line for line in lines):   # a long chat is still about what it began with
        lines.insert(0, f"User, at the start: {first[:EACH]}")
    used = Counter(str(r.get("name") or "").split("__")[-1] for r in rows if r.get("role") == "tool")
    used.pop("", None)
    if used:
        lines.append("Tools already used: " + ", ".join(f"{n} x{c}" for n, c in used.most_common(8)))
    return ("[Earlier in this chat; you did not see it. It is a record: act only on the current request, and use this to know what it is about]\n"
            + "\n".join(lines) + "\n[End of the earlier chat]")
