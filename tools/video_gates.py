"""The steps of a video, each with a test that reads the project's files. The model proposes, these tests decide.

Every engine's studio calls pass through omni_tools.run, and run asks here:
  refuse()  is this call too early?
  after()   did it bring the film forward, and what is still missing? Without progress: change the method, get a second opinion, stop.
  unfinished()  may the agent end its turn?
Nothing here asks a model, so it works the same for all of them.
"""
from __future__ import annotations

import json
import re
import threading
import unicodedata
from pathlib import Path

import omni
import storyboard

CHANGE, HELP, STOP = 12, 18, 24   # studio calls in a row that finish nothing
STOPPED = "ORION STOP: "   # loop_guard ends the run on this
READY = "READY: "   # the same, but the work is finished
SAME = 3   # looks at an unchanged film before the run is ended: with the first look four, where loop_guard would stop it without saying what is missing
SENT_BACK = 3   # times one turn may be sent back to finish the film
NOT_COUNTED = ("blender_guide", "studio_brain", "studio_learn", "coder_brain", "coder_learn")
KEPT = "omni/gates.json"

_SIZE = re.compile(r"(?<!\d)(\d{3,4})\s*[x×*]\s*(\d{3,4})(?!\d)")
_OF_A_FILE = re.compile(r"\b(?:logo|picture|image|photo|icon|file|source|صورة|لوجو|شعار)\b", re.IGNORECASE)
_LOGO = re.compile(r"logo|wordmark|brand|لوجو|شعار", re.IGNORECASE)
_4K = re.compile(r"\b4k\b|\buhd\b", re.IGNORECASE)
_TALL = re.compile(r"\b(?:reels?|vertical|portrait|tiktok|shorts|story|stories|9\s*[:x]\s*16)\b|ريلز?|طولي", re.IGNORECASE)
_FLAT = re.compile(r"\b(?:2d|flat(?: design| style)?|no 3d|not 3d|without 3d|words only|only words|text only|typograph\w*|kinetic type|lyric video)\b|ثنائي|مسطح|كلام بس|كلمات فقط", re.IGNORECASE)
_SILENT = re.compile(r"\b(?:silent|no (?:sound|music|audio)|without (?:sound|music|audio)|mute)\b|(?:بدون|من غير|بلا) (?:صوت|موسيقى)", re.IGNORECASE)
_MAKE = re.compile(r"\b(?:make|create|build|produce|design|generate|animate|direct)\b|اعمل|عايز|صمم|انشئ|أنشئ|نفذ", re.IGNORECASE)
_FILM = re.compile(r"\b(?:videos?|reels?|films?|movies?|teasers?|trailers?|promos?|commercials?|motion graphics?|animations?|ads?)\b|فيديو|ريلز?|فيلم|اعلان|إعلان", re.IGNORECASE)
_GO_ON = re.compile(r"\W*(?:continue|go on|carry on|proceed|keep going|finish (?:it|the (?:video|reel|film))|resume|كمل|استمر|خلص)\b", re.IGNORECASE)
_PART = re.compile(r"\b(?:only|just)\b[^.\n]{0,40}\b(?:story|storyboard|script|concept|plan|pictures?|idea|shot)\b|\bshow me\b[^.\n]{0,60}\b(?:first|before)\b|"
                   r"\bbefore (?:you|building|rendering)\b|\b(?:storyboard|story|script|plan|concept) first\b|\bwait for (?:my|me)\b|\b(?:ask|check with|confirm with|tell) me (?:first|before)\b|\bstop and ask\b|\bmy (?:go|approval|ok|okay|permission)\b|موافقتي|(?:اسألني|اسالني|استنى)|\bdon'?t (?:build|render)\b|"
                   r"\b(?:change|replace|remove|fix|move|swap|rename)\b|(?:غير|عدل|احذف|شيل)|القصة بس|قبل ما", re.IGNORECASE)

_runs: dict[str, dict] = {}
_lock = threading.Lock()


def _home(folder: Path) -> str:
    return str(Path(folder).resolve())


def _run(folder: Path) -> dict:
    with _lock:
        return _runs.setdefault(_home(folder), {"want": None, "whole": False, "quiet": 0, "best": None, "made": -1, "told": "", "sent_back": 0, "at_sent": None, "looked": 0, "changed": False, "stories": 0, "shotless": 0})


def wanted(message: str) -> dict:
    """What the user's own words fix for the whole film: frame, flat or 3D, sound."""
    text, want = message or "", {}
    for m in _SIZE.finditer(text):
        w, h = int(m[1]), int(m[2])
        if min(w, h) >= 480 and not _OF_A_FILE.search(text[max(0, m.start() - 30):m.start()]):
            want["frame"] = [w, h]
            break
    else:
        if _4K.search(text) and _FILM.search(text):
            want["frame"] = [2160, 3840] if _TALL.search(text) else [3840, 2160]
    if _FLAT.search(text):
        want["flat"] = True
    if _SILENT.search(text):
        want["silent"] = True
    return want


def whole_film(message: str) -> bool:
    """Is the agent to carry a film to its end now? A change, a question or 'the storyboard first' is not that."""
    text = message or ""
    return bool(_GO_ON.match(text) or _MAKE.search(text) and _FILM.search(text)) and not _PART.search(text) and not text.rstrip().endswith(("?", "؟"))


def begin(folder: Path, message: str) -> None:
    """A new message from the user: the counting starts again. Nothing is written until the studio is used."""
    run = _run(folder)
    with _lock:
        if run["want"] is None:
            run["want"] = omni._read(Path(folder) / KEPT, {})
        if new := wanted(message):
            run["want"] = {**run["want"], **new}
        if whole_film(message) and not _GO_ON.match(message or "") and len(message) > 24:   # what the script is measured against, also after "continue"
            run["want"] = {**run["want"], "brief": message[:3000]}
        run.update(whole=whole_film(message), quiet=0, best=None, made=-1, told="", sent_back=0, at_sent=None, changed=False, stories=0, shotless=0)


def want(folder: Path) -> dict:
    run = _run(folder)
    if run["want"] is None:
        run["want"] = omni._read(Path(folder) / KEPT, {})
    return run["want"] if isinstance(run["want"], dict) else {}


# ---------- the tests ----------

def _words(text) -> set[str]:
    return set(re.findall(r"\w+", _even(text)))


def _even(text) -> str:
    """The same word written two ways is one word: capitals, Arabic vowel marks and the forms of alef."""
    plain = "".join(c for c in unicodedata.normalize("NFKC", str(text or "").lower()) if not unicodedata.combining(c) and c != "\u0640")
    return re.sub("[\u0623\u0625\u0622]", "\u0627", plain)


def _texts(value) -> list[str]:
    """Every word a Blender scene writes."""
    if isinstance(value, dict):
        return [str(v) for k, v in value.items() if k == "text" and isinstance(v, str)] + [t for v in value.values() if isinstance(v, (dict, list)) for t in _texts(v)]
    return [t for v in value for t in _texts(v)] if isinstance(value, list) else []


def _scene_of(folder: Path, layer: dict) -> Path | None:
    parts = Path(str(layer.get("src") or "")).as_posix().split("/")
    return folder / "omni" / "renders" / parts[2] / "scene.json" if parts[:2] == ["omni", "renders"] and len(parts) > 3 else None


def _shown(folder: Path, layer: dict) -> bool:
    """Can this layer be drawn at all?"""
    src = str(layer.get("src") or "")
    if not layer["visible"] or layer["type"] in ("audio", "null", "camera", "light", "adjustment"):
        return False
    return not (src and (omni.flat_model(layer) or "://" not in src and not (folder / src).is_file()))


def _share(layer: dict, begin_at: float, end: float) -> float:
    return max(0.0, min(layer["end"], end) - max(layer["start"], begin_at)) / max(end - begin_at, .01)


def _shots(board: dict) -> list[tuple[dict, float, float]]:
    out, at = [], 0.0
    for shot in board.get("shots") or []:
        out.append((shot, at, at + shot["seconds"]))
        at += shot["seconds"]
    return out


def _out_of_sight(folder: Path, layers: list[dict]) -> list[str]:
    """Measured, not judged: what Blender found outside the picture, and words behind a film that fills the frame."""
    found = []
    for x in layers:
        scene = _scene_of(folder, x) if _shown(folder, x) else None
        if scene and (scene.parent / "faults.json").is_file():
            found += [f"{scene.parent.name}: {f}" for f in omni._read(scene.parent / "faults.json", []) if isinstance(f, str)]
    whole = float(omni.load(folder)["width"])
    for i, x in enumerate(layers):   # the first layer is on top
        if x["type"] != "text" or not x["visible"]:
            continue
        over = next((y for y in layers[:i] if y["type"] == "video" and _shown(folder, y) and str(y.get("src")).lower().endswith(".mp4") and float(y.get("width") or 0) >= .98 * whole
                     and float(y.get("opacity", 1)) >= .99 and not y["keys"].get("opacity") and not y.get("matte") and _share(y, x["start"], x["end"]) > .95), None)
        if over:
            found.append(f"the words of {x['id']} are hidden behind {over['id']}: studio_act {{\"op\":\"order\",\"id\":\"{x['id']}\",\"index\":0}}")
    return list(dict.fromkeys(found))


def _hero(folder: Path, layers: list[dict], a: float, b: float, flat: bool) -> str:
    """'' when the shot has its own moving subject, otherwise what is wrong."""
    here = [x for x in layers if _share(x, a, b) >= .6 and _shown(folder, x)]
    if any(x["type"] in ("model", "video") for x in here):
        return ""
    own = [x for x in here if x["end"] - x["start"] <= 1.6 * (b - a) + .5]   # a still under the whole film is its background
    if flat:
        return "" if any(x["type"] in ("image", "shape", "text") for x in own) else "shows nothing of its own"
    still = next((x for x in own if x["type"] == "image"), None)
    return f"only shows the still picture {still['id']}" if still else "shows nothing of its own"


def _needs_picture(shot: dict) -> bool:
    """A fall, a cloth, steam, a chart or words are built straight away; drawing them first only costs time."""
    try:
        import alpha_story

        return alpha_story.tool(f"{shot.get('visual') or ''} {shot.get('animation') or ''}")["picture"]
    except Exception:  # noqa: BLE001
        return True


def steps(folder: Path) -> list[dict]:
    """[{key, name, missing:[...], how}] in working order. An empty missing means the step is done."""
    folder = Path(folder)
    board = (storyboard.load(folder)["storyboard"] or {}) if (folder / storyboard.STORYBOARD).is_file() else {}
    comp, wish = omni.load(folder), want(folder)
    layers, shots, flat = comp["layers"], _shots(board), bool(wish.get("flat"))
    out = []

    def step(key, name, missing, how):
        out.append({"key": key, "name": name, "missing": [str(m)[:220] for m in missing], "how": how})

    blank = [f"layer {x['id']} shows nothing ({x.get('src')})" for x in layers if x["visible"] and x.get("src") and x["type"] not in ("audio", "null") and not _shown(folder, x)]
    if shots:
        gaps = [f"{s['id']} has no {what}" for s, *_ in shots for what in ("visual", "animation") if not s.get(what)]
        step("story", "Story", (["the concept"] if not board.get("concept") else []) + (["research notes with their source"] if not board.get("research") else []) + gaps,
             "studio_story with only what is missing")
        size = wish.get("frame")
        step("frame", "Frame", [f"the frame is {comp['width']}x{comp['height']}, the user asked for {size[0]}x{size[1]}"] if size and [comp["width"], comp["height"]] != list(size) else [],
             'studio_act {"op":"comp","width":..,"height":..}')
        empty = {s["id"]: why for s, a, b in shots if (why := _hero(folder, layers, a, b, flat))}
        drawn = {s["id"]: str(s.get("image") or "") for s, *_ in shots}
        there = {k: bool(v) and (folder / v).is_file() for k, v in drawn.items()}
        if not flat:   # moving words and shapes need no picture
            step("pictures", "Guide pictures", [f"{k} has no picture" for k in empty if not there[k] and _needs_picture(next(s for s, *_ in shots if s["id"] == k))],
                 "studio_pictures for these shots only, or build the shot in 3D without a picture")
            taken = {str(omni._read(p, {}).get("picture") or "") for p in (folder / "omni" / "models").glob("layers-*/layers.json")}
            step("layers", "Layers", [f"{k}: {drawn[k]} is not taken apart" for k in empty if there[k] and Path(drawn[k]).name not in taken],
                 "studio_layers with that picture, or build the shot in studio_blender without it")
        words = []
        for s, a, b in shots:
            need = _words(re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", str(s.get("on_screen") or "")))   # what stands in brackets is a note
            have, letters, logo = set(), "", False
            for x in sorted(layers, key=lambda x: (x["start"], x["x"])):
                if _shown(folder, x) and (_share(x, a, b) > .2 or _share(x, a, b) * (b - a) >= .2):   # one quick word of several counts
                    have |= _words(x.get("text"))
                    logo = logo or x["type"] in ("image", "model") and bool(_LOGO.search(f"{x['name']} {x.get('src')}"))
                    letters += "".join(re.findall(r"\w", _even(x.get("text")))) if len(str(x.get("text") or "").strip()) < 3 else " "
                    scene = _scene_of(folder, x)
                    if scene and scene.is_file():
                        have |= _words(" ".join(_texts(omni._read(scene, {}))))
            gone = [w for w in dict.fromkeys(re.findall(r"\w+", _even(s.get("on_screen")))) if w in need - have and w not in letters]
            if logo:   # a logo is a picture of its name: it stands for one whole line
                line_ = next((p for p in re.split(r"[/\n|]", _even(s.get("on_screen"))) if _words(p) and _words(p) <= set(gone)), "")
                gone = [w for w in gone if w not in _words(line_)]
            if gone:
                words.append(f"{s['id']}: not on screen: {', '.join(gone)[:90]} (the story says “{' '.join(str(s['on_screen']).split())[:70]}”)")
        step("build", "Build" if flat else "3D build", blank + _out_of_sight(folder, layers) + [f"{k} {why}" for k, why in empty.items()] + words,
             "layers that move, with studio_act" if flat else 'studio_blender for one shot with "output":"film" and its start, then the next shot; words as text layers')
        if not wish.get("silent"):
            sound = [x for x in layers if x["type"] == "audio" and x["visible"] and (folder / str(x.get("src") or "-")).is_file()]
            step("sound", "Sound", [] if sound else ["there is no sound"], "studio_sound")
    elif blank:
        step("build", "Build", blank, "give each a real file or remove it")
    if layers:
        step("check", "Check", _checked(folder, comp), "studio_look with wait=true, then fix what it measures")
    return out


def _stamp(comp: dict) -> int:
    return hash(json.dumps(comp, sort_keys=True, default=str))


def _checked(folder: Path, comp: dict) -> list[str]:
    try:
        import motion_check

        found = [f"{p['at']:g}s {p.get('layer') or ''}: {p['text']}" for p in motion_check.check_comp(comp)
                 if (p["level"] == "reject" or p.get("code") == "still") and p.get("code") != "no_sound"]   # the sound step has its own test
    except Exception:  # noqa: BLE001 - a broken checker must not hold up the film
        found = []
    if _run(folder)["looked"] != _stamp(comp):
        return found + ["nobody has looked since the last change"]
    sheet, notes = folder / "omni" / "preview.jpg", omni._read(folder / "omni" / "preview.json", {})
    if sheet.is_file() and isinstance(notes, dict):
        found += [str(x) for x in notes.get("notes") or []] + [f"file not found: {x}" for x in notes.get("missing") or []]
    return found


# ---------- what run() asks ----------

def _busy(folder: Path) -> bool:
    import omni_make

    return any("working" in x for x in omni_make.lines(folder))


def refuse(name: str, args: dict, folder: Path) -> str:
    """Why this call comes too early, or ''. Only while the agent carries a whole film: a single wish of the user is never held up."""
    run = _run(folder)
    if run["quiet"] >= STOP:
        return _stopped(folder)
    if not run["whole"]:
        return ""
    has = (folder / storyboard.STORYBOARD).is_file() and bool((storyboard.load(folder)["storyboard"] or {}).get("shots"))
    if not has and name in ("studio_pictures", "studio_blender", "studio_sound", "studio_swarm"):
        return "Not yet: the story comes first. Send studio_story with the concept, research notes and every shot, then call this again."
    if name in ("studio_sound", "studio_swarm"):
        build = next((s for s in steps(folder) if s["key"] == "build"), None)
        bare = [m for m in build["missing"] if "of its own" in m] if build else []
        if bare:
            return f"Not yet: {'; '.join(bare[:6])}. Build these shots first, {'the sound follows the finished timing' if name == 'studio_sound' else 'the crew improves shots that exist'}."
    return ""


def story_round(folder: Path) -> int:
    """How many times the story was sent since the user's message: an editor who never stops correcting is a loop."""
    run = _run(folder)
    with _lock:
        run["stories"] = run.get("stories", 0) + 1
        return run["stories"]


def no_shots(folder: Path) -> int:
    """How many times a story came without a single shot since the user's message."""
    run = _run(folder)
    with _lock:
        run["shotless"] = run.get("shotless", 0) + 1
        return run["shotless"]


def wrong_maker(folder: Path) -> str:
    """What to say when the older film maker is called while a film is being made in the studio. '' when that is fine."""
    if not _run(folder).get("whole"):
        return ""
    return ("This film is made in the studio, not with blender_film. Send the scene straight to studio_blender: {\"scene\":{\"name\",\"seconds\",\"objects\":[...],\"only\":[2 or 3 seconds to look at first]}}. "
            "It knows floor, bowl, pour, steam and physics, checks the scene itself and answers with pictures. No spec file is needed.")


def _made(folder: Path, comp: dict) -> int:
    """How much real material the film has: grows with work, not with looking or with the same edit again."""
    kept = [x for x in comp["layers"] if _shown(folder, x) or x["type"] == "audio"]
    return len(kept) + sum(len(x["keys"]) for x in kept) + sum(1 for _ in (folder / "omni" / "renders").glob("*/scene.json")) + sum(1 for _ in (folder / "omni" / "models").glob("layers-*/layers.json"))


def _stopped(folder: Path) -> str:
    open_step = next((s for s in steps(folder) if s["missing"]), None)
    what = f"the step “{open_step['name']}” does not get finished: {'; '.join(open_step['missing'][:3])}" if open_step else "nothing in the film changes any more"
    return f"{STOPPED}{STOP} studio steps in a row finished nothing; {what}.\nEnd your turn now: tell the user this in your own words and ask how to go on."


def _unseen(folder: Path) -> str:
    """Said when the newest picture of the film is older than the film: then nobody can have judged it."""
    sheet, comp = folder / "omni" / "preview.jpg", folder / "omni" / "comp.json"
    if comp.is_file() and not (sheet.is_file() and sheet.stat().st_mtime >= comp.stat().st_mtime - 1):
        return " No picture of this version could be drawn, because Omni Studio is closed: tell the user that nobody has seen the whole frame with words and logo yet, and ask them to open it."
    return ""


def line(found: list[dict], folder: Path | None = None) -> str:
    """The state of the film in one or two lines."""
    now = next((s for s in found if s["missing"]), None)
    marks = ", ".join(f"{s['name']} {'done' if not s['missing'] else 'open (' + str(len(s['missing'])) + ')'}" for s in found)
    if not now:
        return f"[Film steps, tested by Orion: {marks}. All tests pass: if the user wants the finished video, export it with studio_look export=true, then tell them its path.{_unseen(folder) if folder else ''}]"
    return f"[Film steps, tested by Orion: {marks}.\nNext, {now['name']}: {'; '.join(now['missing'][:4])}. How: {now['how']}.]"


def after(name: str, args: dict, folder: Path, said: str) -> str:
    """The tool's answer, with what the tests say when that is news or when the work stands still."""
    if name in NOT_COUNTED or name == "studio_look" and (args.get("guide") or args.get("export")):   # waiting for a long export is not looking in circles
        return said
    folder, run = Path(folder), _run(folder)
    comp = omni.load(folder)
    if name == "studio_look":
        run["looked"] = _stamp(comp)
    else:
        run["changed"] = run["changed"] or name not in ("studio_watch",)
    found = steps(folder)
    if not found:
        return said
    if run["want"] and omni._read(folder / KEPT, {}) != run["want"]:
        omni._write(folder / KEPT, run["want"])
    left, made, busy = sum(len(s["missing"]) for s in found if s["key"] != "check"), _made(folder, comp), _busy(folder)
    done = sum(not s["missing"] for s in found)
    with _lock:
        ahead = run["best"] is None or done > run["best"][0] or left < run["best"][1] or made > run["made"]
        if ahead or busy:
            run["quiet"] = 0
        else:
            run["quiet"] += 1
        run["best"] = (done, left) if run["best"] is None else (max(done, run["best"][0]), min(left, run["best"][1]))
        run["made"], quiet = max(made, run["made"]), run["quiet"]
        state = line(found, folder)
        news = state != run["told"] and (run["whole"] or name == "studio_look")
        if news:
            run["told"] = state
    now = next((s for s in found if s["missing"]), None)
    if name == "studio_look":
        run["same"] = run.get("same", 0) + 1 if "NOTHING CHANGED" in said else 0
        if not now and run["whole"] and run["same"] >= 2:
            ready = f"every step of the film is done and tested, and nothing has changed since.{_unseen(folder)}"
            return f"{STOPPED}{READY}{ready}" if run["same"] >= SAME else f"FINISHED: {ready} Do not look again and change nothing. End your turn now: tell the user in a few words what the film shows and where it is."
        if run["same"] >= SAME and not busy:
            return _stopped(folder).replace(f"{STOP} studio steps in a row finished nothing", f"the same film was looked at {SAME + 1} times without changing it")
    if quiet >= STOP:
        return _stopped(folder)
    if now and quiet == CHANGE:
        return (f"CHANGE THE METHOD: {CHANGE} studio steps in a row finished nothing. Stuck on {now['name']}: {'; '.join(now['missing'][:3])}. "
                f"Do not repeat what you did. Another way: {now['how']}. If that was your way, make the shot simpler.\n{said}")
    if now and quiet == HELP:
        return (f"GET HELP NOW: {HELP} studio steps in a row finished nothing. Describe the fault ({now['missing'][0]}) to another model with ask_gemini or ask_partner, or ask studio_brain find, "
                f"and do what it says. After {STOP} Orion stops the run and asks the user.\n{said}")
    return f"{said}\n\n{state}" if news else said


def unfinished(folder: Path, last_words: str = "") -> str:
    """Why the agent should not end its turn yet, or ''. At most SENT_BACK times, only after real work, and never when it asks the user something."""
    run = _run(folder)
    if not run["whole"] or not run["changed"] or run["sent_back"] >= SENT_BACK or run["quiet"] >= CHANGE:
        return ""
    if re.search(r"[?؟]\W*$", last_words.strip()[-200:]):
        return ""
    found = steps(Path(folder))
    now = next((s for s in found if s["missing"]), None)
    if not now:
        return ""
    at = (sum(not s["missing"] for s in found), run["made"])
    if run["at_sent"] == at:   # sent back once and nothing came of it: the user should hear that instead
        return ""
    run["sent_back"] += 1
    run["at_sent"] = at
    wait = " Something is still being made: studio_look with wait=true first." if _busy(Path(folder)) else ""
    return f"The film is not finished.{wait} {line(found)}\nGo on with that step. If you cannot, tell the user exactly which step is open and why; do not call the film done."
