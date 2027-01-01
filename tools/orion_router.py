"""Orion Router: Orion Alpha and Orion Coder read a request, and plain code picks the level of the model that does the work.

    python tools/orion_router.py decide "rewrite the login code"
    python tools/orion_router.py report          how the held-out coding requests would be sent

Nothing here knows the server. The server asks decide(), runs the turn through a Watch, and asks it failure().
"""
from __future__ import annotations

import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

LOG = Path(__file__).resolve().parent.parent / "data" / "router" / "log.jsonl"
SURE = .45          # below this a label is a guess
CODE_ALONE = .5     # Orion Coder's own "this is about code", when the word lists saw nothing
MANY_FILES = 3

# What can hurt, by name. It explains the danger detector's yes (coder_danger.py) and stands in when that is missing.
_RISKY = {
    "login": r"log-?ins?|sign-?in|auth\w*|oauth|sessions?|sso|تسجيل الدخول|تسجيل دخول",
    "payments": r"pay(?:ment|ments|pal|out|outs)?|stripe|billing|invoices?|refunds?|checkout|دفع|فاتوره|فواتير",
    "secrets": r"passwords?|secrets?|api[ _-]?keys?|credentials?|private keys?|tokens?|كلم[هات]+ السر|باسورد\w*|مفاتيح",
    "permissions": r"permissions?|roles?|access control|admin|صلاحيات|صلاحيه",
    "security": r"secur\w+|vulnerab\w+|injection|xss|csrf|encrypt\w*|exploit\w*|sanitiz\w+|ثغر\w*|امان|اختراق|تشفير",
    "other people's data": r"(?:another|other) (?:user|customer|person|patient|client|tenant)\w*(?:'s)?|personal data|gdpr|مستخدم تاني|مستخدمين تانيين|مستخدم اخر|بيانات العملا\w*",
    "data that can be lost": r"migrat\w+|drop (?:the )?(?:table|column|database)|(?:delete|wipe|purge|truncate|erase)\w*|force[ -]push|backups?|امسح|احذف|حذف|ترحيل",
    "a live system": r"production|prod|deploy\w*|release to|rollback|بروداكشن|السيرفر الحقيقي",
    "code from outside": r"from the internet|untrusted|third[- ]party script|curl [^|]*\|",
}
_RISKY = {k: re.compile(rf"(?<![\w])(?:(?:و|ال|بال|لل|ب|ل)?(?:{v})(?:ه|ها)?)(?![\w])", re.I) for k, v in _RISKY.items()}
_BUILD = re.compile(r"(?<!\w)(?:websites?|web ?apps?|landing pages?|backend|frontend|dashboard|موقع|ويب سايت|داشبورد)(?!\w)", re.I)
_TESTS = re.compile(r"\b(?:pytest|unittest|py_compile|npm (?:run )?test|vitest|jest|cargo test|go test)\b")
_NOT_OK = re.compile(r"""["']ok["']\s*:\s*(?:false|False)""")


@dataclass(frozen=True)
class Decision:
    level: str                  # moderate, advanced
    reasons: tuple[str, ...]
    brains: str                 # motion, coder, both, none


def _risky(message: str) -> list[str]:
    import unified_brain_router

    plain = unified_brain_router._plain(message)
    return [name for name, words in _RISKY.items() if words.search(plain)]


def decide(message: str, files=(), last_level: str = "", route=None, predict=None, about_code=None, danger=None) -> Decision:
    """The level for one request. Any reason makes it advanced; a brain that fails is a reason, never an error."""
    import alpha_design
    import coder_brain
    import coder_danger
    import unified_brain_router

    why, brains = [], "none"
    try:
        seen = (route or unified_brain_router.route)(message)
        brains = seen.route
        code = (about_code or coder_brain.about_code)(message)
        if brains == "none" and code >= CODE_ALONE:
            brains = "coder"
        elif brains == "motion" and code >= CODE_ALONE and _BUILD.search(message):
            brains = "both"   # a website and its video: the word lists see only the video
        if brains in ("coder", "both"):
            said = (predict or coder_brain.predict)(message)
            if not said:
                raise ValueError("no labels")
            if said["risk"][0][0] == "high":
                why.append("high risk")
            felt, touched = (danger or coder_danger.danger)(message), _risky(message)
            if touched if felt is None else felt >= coder_danger.SURE:
                why.append("touches " + " and ".join(touched[:2]) if touched else "a mistake could do real harm")
            if min(said["risk"][0][1], said["job"][0][1]) < SURE:
                why.append("unsure about the code change")
        if brains in ("motion", "both"):
            job = (seen.labels.get("motion") or {}).get("job")
            if not job:
                raise ValueError("no labels")
            if job[0] == "create" and not alpha_design.asked(message):
                why.append("new video")
        if brains == "both":
            why.append("code and video")
    except Exception:  # noqa: BLE001 - unsure is a reason for the stronger model, not for no answer
        why.append("a brain could not be read")
    if len(files or ()) >= MANY_FILES:
        why.append(f"{len(files)} attached files")
    if last_level == "advanced":
        why.append("this chat is already advanced")
    return Decision("advanced" if why else "moderate", tuple(why) or ("simple step",), brains)


# ---------- did the turn pass? ----------

class Watch:
    """Sits between the agent and the chat. With hold, the end of the turn waits until somebody decided about a second try."""

    def __init__(self, emit, hold: bool = False):
        self._emit, self._hold, self._kept = emit, hold, []
        self._tools: dict[str, dict] = {}
        self._text = self._error = self._check = ""
        self.stopped = self.told = False   # told: the chat is going to show an error anyway

    def __call__(self, kind: str, data: dict) -> None:
        data = data or {}
        if kind == "delta":
            self._text = (self._text + str(data.get("text") or ""))[-400:]
        elif kind == "stopped":
            self.stopped = True
        elif kind == "error":
            self._error, self.told = str(data.get("message") or "the run ended in an error"), True
        elif kind == "done" and data.get("ok") is False:
            self._error = self._error or "the run ended in an error"
        elif kind == "tool":
            self._tools[str(data.get("id"))] = data
        elif kind == "tool_result":
            self._see(data)
        if self._hold and kind in ("done", "error", "stopped"):   # each of these ends the run in the chat
            self._kept.append((kind, data))
        else:
            self._emit(kind, data)

    def _see(self, data: dict) -> None:
        call = self._tools.get(str(data.get("id"))) or {}
        name, output = str(call.get("name") or ""), str(data.get("output") or "")
        if name.endswith("verify_change") or name.endswith("run_command") and _TESTS.search(str((call.get("args") or {}).get("command") or "")):
            self._check = output[:300] or "no output" if data.get("ok") is False or _NOT_OK.search(output) else ""

    def failure(self, stuck: str = "", open_step: str = "") -> str:
        """Why the turn did not pass, or ''. The user's own Stop and a question to the user are not failures."""
        if stuck:   # the loop guard stops a run through the same flag as the user, so it is asked first
            return stuck
        if self.stopped:
            return ""
        if self._error:
            return self._error
        if re.search(r"[?؟]\W*$", self._text.strip()[-200:]):
            return ""
        if open_step:
            return f"the film is not finished: {open_step}"
        return f"the last check failed: {self._check}" if self._check else ""

    def flush(self) -> None:
        kept, self._kept = self._kept, []
        for kind, data in kept:
            self._emit(kind, data)

    def drop(self) -> None:
        self._kept = []


def open_step(folder: Path) -> str:
    """The film step this run left open, or ''. Only reads: video_gates counts its own send-backs."""
    try:
        import video_gates

        run = video_gates._run(folder)
        if not run["whole"] or not run["changed"]:
            return ""
        found = video_gates.steps(Path(folder))
        return video_gates.line(found) if any(s["missing"] for s in found) else ""
    except Exception:  # noqa: BLE001 - a broken film test is not a failed turn
        return ""


def reading(brain: str, message: str) -> str:
    """What one trained model makes of a message, in its own words. It only reads; it writes no code and no video."""
    import coder_brain
    import motion_brain
    import unified_brain_router

    if brain == "orion-blender":
        import blender_brain

        said = blender_brain.tell(message) or "Orion Blender finds no part of Blender for this message."
    elif brain == "orion-coder":
        said = coder_brain.advise(message) or "Orion Coder does not see a coding request in this message."
    else:
        said = (motion_brain.advise(message) if unified_brain_router.route(message).route in ("motion", "both")
                else "Orion Alpha does not see a video or design request in this message.")
    return said.strip() + "\n\nThis is the trained model's own reading. Pick **Orion Router** to have the work done."


# ---------- the log ----------

def record(cid: str, message: str, decision: Decision, model: str, outcome: str, moved_up: bool, path: Path | None = None) -> None:
    """One line per turn, on this PC only. Never raises."""
    try:
        import coder_brain

        try:
            kept = "" if coder_brain.holds_secret(message) else message[:4000]
        except Exception:  # noqa: BLE001 - not sure it is clean: leave it out
            kept = ""
        path = path or LOG
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "cid": cid, "message": kept, "level": decision.level,
                                "reasons": list(decision.reasons), "model": model, "outcome": outcome[:600], "moved_up": moved_up},
                               ensure_ascii=False) + "\n")
    except Exception as exc:  # noqa: BLE001
        print(f"router log not written: {exc}", file=sys.stderr)


def last_level(cid: str, path: Path | None = None) -> str:
    """The level this chat's last routed turn ended on, or ''."""
    try:
        lines = (path or LOG).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return ""
    for text in reversed(lines):
        try:
            row = json.loads(text)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("cid") == cid and cid:
            return str(row.get("level") or "")
    return ""


def report() -> dict:
    """Where the held-out coding requests would go. Their labels were never trained on."""
    import brain_gate
    import coder_brain

    held = set(json.loads(brain_gate.HELD.read_text(encoding="utf-8")))
    rows = {r["text"]: r for r in coder_brain.examples() if r["text"] in held and r.get("lang")}
    sent = {t: decide(t) for t in rows}
    high = [t for t, r in rows.items() if r.get("risk") == "high"]
    up = sum(d.level == "advanced" for d in sent.values())
    return {"total": len(rows), "advanced": up, "share": round(up / len(rows), 3), "high_risk": len(high),
            "high_risk_missed": [t for t in high if sent[t].level == "moderate"],
            "low_risk_sent_up": sum(sent[t].level == "advanced" for t, r in rows.items() if r.get("risk") == "low"),
            "seen_as_code": sum(d.brains in ("coder", "both") for d in sent.values())}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:] == ["report"]:
        print(json.dumps(report(), ensure_ascii=False, indent=1))
    elif sys.argv[1:2] == ["decide"] and len(sys.argv) > 2:
        print(decide(" ".join(sys.argv[2:])))
    else:
        print(__doc__)
