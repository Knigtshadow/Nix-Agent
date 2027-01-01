"""Let a local vision model look at a finished video's frames, and cap the fixing at three rounds.

    python tools/frame_review.py video.mp4

Run it after each render and fix what it lists. It prints {"verdict", "round", "defects", "sheet", "say"}. verdict is
"pass", "fix", "stop" (three rounds used: hand it to the user) or "unseen" (no local model could look: open the sheet
yourself). The frames never leave this computer. Delete video.review.json to start the count again.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

import cv2

import motion_check
import reel_check

ROUNDS = 3

FRAMES = 8   # moments looked at, about 5 seconds each on this PC

# one frame and fixed yes/no questions: given a whole contact sheet and an open question, the model invented faults
# and missed real ones
ASK = """One frame of a video. Answer each question from what you see, then stop.
1. Do any two pieces of text sit on top of each other?
2. Is any word cut off by the left or right edge of the picture?
3. Is the main subject too dark to make out, or is the frame empty?
4. Is any Arabic text shown as separate, unjoined letters?
Reply with JSON only: {"overlap": {"yes": bool, "words": ""}, "cut": {"yes": bool, "words": ""}, "dark_or_empty": {"yes": bool}, "arabic_broken": {"yes": bool, "words": ""}}"""

FAULTS = {"overlap": ("Text sits on top of other text", "Move them apart or show them one after the other."),
          "cut": ("A word is cut off by the edge", "Make it smaller, break the line or move it in."),
          "dark_or_empty": ("The subject is too dark to see, or the frame is empty", "Light the subject or put it on screen."),
          "arabic_broken": ("Arabic letters are not joined", "Use a renderer that shapes Arabic, with a font that has it.")}


def read_answer(said: str) -> dict[str, str] | None:
    """{fault: the words it is about} from one answer, or None when the model did not answer as asked."""
    found = re.search(r"\{.*\}", said or "", re.S)
    try:
        rows = json.loads(found[0]) if found else {}
        if not set(FAULTS) <= set(rows):
            return None
        return {k: str(rows[k].get("words") or "")[:200] for k in FAULTS if rows[k].get("yes") is True}
    except (ValueError, TypeError, AttributeError):
        return None


def look(video: Path) -> tuple[list[dict] | None, str]:
    """(faults the local model sees, why it could not look)."""
    import omni_swarm

    frames = reel_check._samples(video, 0.5, 540)[0]
    picked = [frames[int((i + .5) * len(frames) / FRAMES)] for i in range(FRAMES)]
    picked = list({time: frame for time, frame in picked}.items())
    eyes, found = omni_swarm.Eyes(), []
    try:
        if not eyes.start():
            return None, eyes.why
        unread = 0
        for time, frame in picked:
            picture = "data:image/png;base64," + base64.b64encode(cv2.imencode(".png", frame)[1].tobytes()).decode()
            ask = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": picture}}, {"type": "text", "text": ASK}]}]
            faults = read_answer(eyes.chat(ask).get("content"))
            if faults is None:
                faults = read_answer(eyes.chat(ask).get("content"))   # now and then the model runs on; a second try helps
            if faults is None:
                unread += 1
                continue
            for kind, words in faults.items():
                what, fix = FAULTS[kind]
                said_words = set(words.lower().split())
                # the same fault seen again a second later is one fault, though the model may quote fewer of its words
                if not any(k == kind and (said_words <= seen or seen <= said_words) for k, seen, _ in found):
                    found.append((kind, said_words, {"at": round(time, 2), "what": f"{what}: {words}" if words else what, "fix": fix}))
        if unread * 2 > len(picked):
            return None, "the local model's answers could not be read"
        return [row for _, _, row in found], ""
    except OSError as exc:
        return None, f"the local model did not answer: {exc}"
    finally:
        eyes.close()


def review(video, see=look) -> dict:
    video = Path(video)
    if not video.is_file():
        raise FileNotFoundError(f"there is no video at {video}")
    state_file, best = video.with_suffix(".review.json"), video.with_name(f"{video.stem}.best{video.suffix}")
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    mark = hashlib.sha256(video.read_bytes()).hexdigest()
    if state.get("last", {}).get("mark") == mark:
        return state["last"]["result"]            # the same file again does not use up a round
    if state.get("passed"):
        state = {}                                # changed after passing: a new count
    done = state.get("round", 0)
    if done >= ROUNDS:
        return {"verdict": "stop", "round": done, "defects": [], "sheet": "", "say": f"All {ROUNDS} rounds are used. Hand the video to the user."}

    sheet = reel_check.sheet(video, video.with_suffix(".review.png"))
    seen, why = see(video)
    measured = [{"at": p["at"], "what": p["text"], "fix": ""} for p in motion_check.check_video(video) if p["level"] == "reject"]
    defects = measured + (seen or [])
    turn = done + 1
    worse = "best" in state and len(defects) > state["best"]
    if not worse and seen is not None:
        state["best"] = len(defects)
        shutil.copy2(video, best)

    if seen is None:
        verdict, say = "unseen", f"No model looked ({why}). Open the sheet and check the frames yourself."
    elif not defects:
        verdict, say = "pass", "No faults found."
    elif turn >= ROUNDS:
        verdict, say = "stop", f"Faults remain after {ROUNDS} rounds. Tell the user what is still wrong."
    else:
        verdict, say = "fix", "Fix only these, render again and review again."
    if worse:
        say = f"This version has more faults than an earlier one, kept at {best}. Go back to it. " + say
    result = {"verdict": verdict, "round": turn, "defects": defects, "sheet": str(sheet), "say": say}
    state.update(round=turn, passed=verdict == "pass", last={"mark": mark, "result": result})
    state_file.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    return result


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        raise SystemExit(0 if len(sys.argv) > 1 else 2)
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(review(sys.argv[1]), ensure_ascii=False, indent=1))
