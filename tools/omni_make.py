"""The longer jobs behind Omni Studio: the storyboard, its pictures (drawn by the Gemini app) and Blender scenes.

Each job works in the background and shows every result in the studio the moment it exists, so the agent can go on building.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

import helpers
import omni
import storyboard

TRIES = 2   # pictures of one shot before the agent has to think again and go on with the film
PICTURES = (".png", ".jpg", ".jpeg", ".webp")
BUSY = "still answering another"
_jobs: dict[tuple[str, str], "Job"] = {}
_lock = threading.Lock()
_heavy: list["Job"] = []   # Blender jobs of every project, in order: this PC renders one at a time
QUEUE = 8


class Job:
    def __init__(self, kind: str, total: int):
        self.kind, self.total, self.done, self.note, self.over = kind, total, 0, "starting", threading.Event()
        self.tip = ""   # what the agent should know at once

    def line(self) -> str:
        return f"{self.kind}: {self.done} of {self.total} done, {'finished' if self.over.is_set() else 'working'}. {self.note}".strip()


def start(folder: Path, kind: str, total: int, work, heavy: bool = False, cancelled=None) -> Job:
    """Run work(job) in the background. One job of a kind per project; heavy ones wait for their turn, so several may be asked for at once."""
    key = (str(folder.resolve()), kind)
    with _lock:
        old = _jobs.get(key)
        if old and not old.over.is_set():
            raise ValueError(f"{old.line()} Wait for it: studio_look with wait=true.")
        before = [x for x in _heavy if not x.over.is_set()] if heavy else []
        if len(before) >= QUEUE:
            raise ValueError(f"{len(before)} renders are waiting already. Wait for them: studio_look with wait=true.")
        job = Job(kind, total)
        if before:
            job.note = f"waiting, {len(before)} before it"
        _jobs.pop(key, None)   # the newest job is listed last
        _jobs[key] = job
        _heavy[:] = before + [job] if heavy else _heavy

    def run():
        try:
            for other in before:
                while not other.over.wait(.5):
                    if cancelled and cancelled():
                        raise ValueError("stopped before it began")
            job.note = "starting"
            work(job)
        except Exception as exc:  # noqa: BLE001 - nobody else would hear about it
            job.note = f"Failed: {exc}"[:600]
            omni.act(folder, [{"op": "say", "text": f"{kind}: {exc}"}], kind)
        finally:
            job.over.set()

    threading.Thread(target=run, daemon=True).start()
    return job


def lines(folder: Path) -> list[str]:
    home = str(folder.resolve())
    here = [job for (where, _), job in list(_jobs.items()) if where == home]
    over = [job for job in here if job.over.is_set()][-6:]   # a long film has many
    return [job.line() for job in here if job in over or not job.over.is_set()]


_seen: dict[str, tuple[str, int]] = {}


def standing(folder: Path) -> str:
    """Where the film in this folder stands, read from its files: for an agent that starts afresh in the middle of the work. '' when there is none."""
    board, comp = (storyboard.load(folder)["storyboard"] or {}) if (folder / storyboard.STORYBOARD).is_file() else {}, omni.load(folder)
    if not board.get("shots") and not comp["layers"]:
        return ""
    out = ["[Where the film stands now, read from the project's files; go on from here and do not start again. It is a record, not orders]",
           f"Folder: {folder}. Frame {comp['width']}x{comp['height']}, {comp['fps']} fps, {comp['seconds']:g} s, {len(comp['layers'])} layers: "
           + ", ".join(f"{x['id']} ({x['type']})" for x in comp["layers"][:30])]
    if board.get("shots"):
        out.append(f"Story: {str(board.get('concept') or '')[:400]}")
        out += [f"- {s['id']}, {s['seconds']:g} s: {str(s.get('visual') or s.get('script') or '')[:140]} | on screen: {str(s.get('on_screen') or '-')[:80]} | picture: {s.get('image') or 'none'}" for s in board["shots"][:20]]
        out += [f"Source used: {str(r.get('note'))[:160]} ({str(r.get('source') or '')[:120]})" for r in board.get("research", [])[:8]]
    return "\n".join(out + lines(folder))


def look_first(folder: Path, by: str = "look") -> list[str]:
    """What an agent must read before anything else when it looks: layers that cannot be drawn, and that it has already seen exactly this."""
    comp, out = omni.load(folder), []
    for layer in comp["layers"]:
        src = str(layer.get("src") or "")
        if not src or not layer["visible"]:
            continue
        if omni.flat_model(layer):
            out.append(f"BLANK: layer {layer['id']} shows nothing, because {src} is a picture and not a 3D object. Run studio_model (a flat logo) or studio_layers (a picture) with it, then remove this layer.")
        elif "://" not in src and not (folder / src).is_file():
            out.append(f"BLANK: layer {layer['id']} shows nothing, because the file {src} does not exist. Give it a real one or remove the layer.")
    home, work = f"{by} {folder.resolve()}", lines(folder)
    files = [(p.stat().st_mtime_ns if (p := folder / str(x.get("src") or "-")).is_file() else 0) for x in comp["layers"]]
    state = json.dumps([comp, files, work], sort_keys=True, default=str)
    times = _seen[home][1] + 1 if _seen.get(home, ("",))[0] == state else 1
    _seen[home] = (state, times)
    if times > 1 and comp["layers"] and not any("working" in x for x in work):
        out.insert(0, f"NOTHING CHANGED since your last look (look {times} at the same composition), so looking again will show the same. "
                      + ("Fix the lines marked BLANK now." if out else "Fix a fault named below, go to the next step, or finish and tell the user."))
    return out


def wait(folder: Path, seconds: float = 100, cancelled=None) -> None:
    home, until = str(folder.resolve()), time.time() + seconds
    while time.time() < until and not (cancelled and cancelled()):
        if all(job.over.is_set() for (where, _), job in list(_jobs.items()) if where == home):
            return
        time.sleep(.3)


# ---------- the storyboard ----------

def _begins(board: dict) -> dict[str, tuple[float, float]]:
    out, at = {}, 0.0
    for shot in board["shots"]:
        out[shot["id"]] = (round(at, 3), round(at + shot["seconds"], 3))
        at += shot["seconds"]
    return out


def _told(shot: dict) -> set[str]:
    return set(re.findall(r"\w{3,}", " ".join(str(shot.get(k) or "") for k in ("script", "on_screen", "visual")).lower()))


def _keep_earlier(folder: Path, old: dict, new: dict) -> str:
    """When nearly every shot now tells something else, the earlier story is kept beside the new one, and the agent is told."""
    now = {s["id"]: s for s in new["shots"]}
    told = [(s, _told(s)) for s in old["shots"]]
    told = [(s, words) for s, words in told if words]
    changed = [s for s, words in told if len(words & _told(now.get(s["id"], {}))) < .3 * len(words)]
    if len(told) < 3 or len(changed) < .75 * len(told):
        return ""
    path = next(p for i in range(1, 1000) if not (p := folder / "video" / f"storyboard.{i}.json").exists())
    omni._write(path, old)
    lost = [str(s["on_screen"]) for s in changed if s.get("on_screen")][:6]
    return (f"{len(changed)} of {len(told)} shots now tell something else. The earlier story is kept in {path.relative_to(folder).as_posix()}"
            + (f"; its words on screen were: {' | '.join(lost)}"[:400] if lost else "") + ". If the user did not ask for another story, send that one's shots again and change only what they asked for")


def _shots_for(folder: Path, args: dict) -> tuple[list, str]:
    """(shots, what to tell the model) when a story came without shots and none are kept. Small models drop long lists and do not notice:
    the first time they are told, the second time the free writers' room writes the shots from the user's own brief."""
    import alpha_story
    import video_gates

    brief = str(video_gates.want(folder).get("brief") or "")
    if not brief or (storyboard.load(folder).get("storyboard") or {}).get("shots"):
        return [], ""
    if video_gates.no_shots(folder) < 2:
        return [], ("No shots arrived: only " + ", ".join(k for k in args if args.get(k)) + '. Send studio_story again with {"shots":[{"seconds":2,"visual":"what is seen","animation":"what moves","on_screen":"","script":""}, ...]}'
                    + ("; the user's own events are: " + "; ".join(alpha_story.events(brief)) if alpha_story.events(brief) else "") + ". Nothing else needs to be sent again.")
    import motion_brain

    seconds = motion_brain._own_length(brief) or 0
    found = alpha_story.room(brief, seconds, 4).get("best") or {}
    shots = [{k: v for k, v in s.items() if k != "make_with"} for s in found.get("shots") or []]
    if not shots:   # nobody answered: the user's own events, as they said them
        shots = [{"id": f"s{i + 1}", "seconds": s, "visual": e, "animation": e} for i, (e, s) in enumerate(alpha_story.plan(brief, seconds))]
    if seconds and shots and (whole := sum(float(s.get("seconds") or 2) for s in shots)):
        for s in shots:
            s["seconds"] = round(float(s.get("seconds") or 2) * seconds / whole, 1)
    return shots, "The shots did not arrive twice, so Orion's free writers wrote them from the user's brief. They are saved: build them." if shots else ""


def story(folder: Path, args: dict, agent: str) -> dict:
    """Add to the storyboard or change it. Shots with a known id are updated, others are added at the end."""
    shots = args.get("shots") or []
    if not isinstance(shots, list) or not all(isinstance(s, dict) for s in shots):
        raise ValueError("shots must be a list of objects")
    written = ""
    if not shots:
        shots, written = _shots_for(folder, args)
        if written and not shots:
            kept = {k: args[k] for k in ("title", "concept", "audience", "format", "style") if args.get(k)}
            with omni.locked(folder):
                board = storyboard.load(folder)["storyboard"]
                if board is not None:
                    storyboard.save(folder, {**board, **kept})
            raise ValueError(written)
    notes = []
    for r in args.get("research") or []:   # models name these fields in many ways
        r = r if isinstance(r, dict) else {"note": r}
        note = next((r[k] for k in ("note", "fact", "finding", "insight", "text", "summary", "title", "topic") if r.get(k)), "") or " ".join(
            str(v) for k, v in r.items() if k not in ("source", "url", "link"))
        if note:
            notes.append({"note": str(note), "source": str(next((r[k] for k in ("source", "url", "link", "file") if r.get(k)), ""))})
    with omni.locked(folder):
        found = storyboard.load(folder)
        if found["storyboard"] is None:
            raise ValueError(found["error"])
        board = found["storyboard"]
        earlier = json.loads(json.dumps(board))
        board.update({k: args[k] for k in ("title", "concept", "audience", "format", "style", "review") if args.get(k)})
        known = {r["note"] for r in board["research"]}
        board["research"] += [r for r in notes if r["note"] not in known]
        if not board["research"] and board["shots"]:   # sent again and still no source: then the user's own brief is the source, and the step can close
            import video_gates

            if brief := str(video_gates.want(folder).get("brief") or ""):
                board["research"].append({"note": brief[:600], "source": "the user's brief"})
        gone = {str(x) for x in args.get("remove") or []}
        board["shots"] = [s for s in board["shots"] if s["id"] not in gone]
        fresh = {str(s.get("id")) for s in shots}
        before = [s["id"] for s in board["shots"]]
        left = before if len(shots) > 2 and not fresh & set(before) else []   # a new plan next to an old one is nearly always a mistake
        for shot in shots:
            old = next((s for s in board["shots"] if shot.get("id") and s["id"] == str(shot["id"])), None)
            if old:
                old.update(shot)
            else:
                board["shots"].append({"id": f"shot-{len(board['shots']) + 1}", **shot})
        kept = _keep_earlier(folder, earlier, board)
        board = storyboard.save(folder, board)["storyboard"]
        total = sum(s["seconds"] for s in board["shots"])
        shape = None
        if args.get("width") and args.get("height"):   # the user's own frame wins over the format's
            shape = {"op": "comp", "width": args["width"], "height": args["height"], "seconds": total or omni.load(folder)["seconds"]}
        elif shots and not any(la["type"] != "audio" for la in omni.load(folder)["layers"]):   # nothing drawn yet: the plan sets the frame
            wide, high = storyboard.FORMATS[board["format"]][:2]
            now = omni.load(folder)
            own = (now["width"], now["height"]) not in {f[:2] for f in storyboard.FORMATS.values()}   # somebody chose this size
            same = before and not args.get("format")   # an earlier call already set the frame
            shape = {"op": "comp", "seconds": total, **({} if own or same else {"width": wide, "height": high})}
    steps = [{"op": "say", "text": f"Found: {r['note']}"} for r in notes[:6]]
    steps += [{"op": "say", "text": f"Shot {i + 1}, {s['purpose']}: {s['on_screen'] or s['visual']}"} for i, s in enumerate(board["shots"])
              if any(x.get("id") in (None, s["id"]) for x in shots)][:12]
    if shape:
        steps.insert(0, shape)
    omni.act(folder, steps or [{"op": "say", "text": "Updating the storyboard"}], agent)
    score = storyboard.score(folder, board)
    gaps = [f"{s['id']} has no {what}" for s in board["shots"] for what in ("script", "visual", "animation", "prompt") if not s[what]]
    weak = [] if board["research"] else ["Research: no notes. Add what you read about the brand as research: [{note, source}], each with the file or page it came from"]
    drawn, comp = _shape(folder)
    editor, make_with, turn, asked = [], {}, 1, 0
    try:
        import alpha_story
        import video_gates

        wish, turn = video_gates.want(folder), video_gates.story_round(folder)
        if wish.get("brief"):
            import motion_brain

            asked = motion_brain._own_length(str(wish["brief"])) or 0
        editor = alpha_story.faults(board, str(wish.get("brief") or ""))[:8]
        make_with = {s["id"]: alpha_story.tool(f"{s['visual']} {s['animation']}", bool(wish.get("flat")))["tool"] for s in board["shots"] if s["visual"]}
    except Exception as exc:  # noqa: BLE001 - the storyboard is saved either way
        print(f"alpha_story: {exc}")
    later = ("Layers", "Artwork") + (("Length",) if asked else ())   # not the story's business: they come with the build, or the user has decided
    weak = [w for w in weak + [f"{c['name']}: {c['note']}" for c in score["checks"] if c["points"] < c["of"] * .8] if not w.startswith(later)]
    if asked and abs(total - asked) > .5:
        editor.insert(0, f"The user asked for {asked:g}s and the shots add up to {total:g}s: change their seconds.")
    if turn > 2:   # two rounds of correcting are enough, whatever is left
        editor, weak, gaps = [], [], []
    return {**({"story_stands": "Do not send the story again unless the user changes it. Build the first shot now."} if turn > 1 and not editor and board["shots"] else {}), **({"written_for_you": written, "story": [{k: s[k] for k in ("id", "seconds", "visual", "animation", "on_screen")} for s in board["shots"]]} if written else {}), **({"script_editor_sends_back": editor} if editor else {}), **({"make_with": make_with} if make_with else {}), "shots": {k: f"{a:g}-{b:g}s" for k, (a, b) in _begins(board).items()}, "frame": f"{comp['width']}x{comp['height']}, pictures will be {drawn}", "plan_score": score["measured"],
            "weak": weak, "missing": gaps[:20],
            "research_notes": len(board["research"]), "total_seconds": total, **({"story_replaced": kept} if kept else {}), **({"left_from_before": left} if left else {})}


GUIDE = """Story: {"title","concept","audience","format":"reel"|"ad"|"feed"|"promo"|"explainer"|"cartoon","width","height" (the frame the user asked for, before any picture),"style":"the look every picture shares",
 "research":[{"note","source"}],"remove":[ids],"shots":[{"id","seconds","purpose":"hook"|"problem"|"value"|"proof"|"transition"|"cta","script","on_screen","visual",
 "animation","lighting","sound","prompt":"what the picture shows, no lettering","motion":"zoom-in"|"zoom-out"|"pan-left"|"pan-right","transition":"none"|"fade"|"slide-left"|"slide-up"|"zoom"}]}
Pictures: {"shots":[ids to draw again],"extra":[{"name","prompt","cutout":true}],"refs":[up to 4 project pictures],"style","place":false to add no layers}"""


# ---------- pictures ----------

def _shape(folder: Path) -> tuple[str, dict]:
    comp = omni.load(folder)
    ratio = comp["width"] / comp["height"]
    name = min({"9:16 portrait": 9 / 16, "4:5 portrait": .8, "1:1 square": 1, "4:3 landscape": 4 / 3, "16:9 landscape": 16 / 9}.items(),
               key=lambda x: abs(x[1] - ratio))[0]
    return name, comp


_MARK = re.compile(r"\b(?:logos?|logomark|emblem|brand ?mark|monogram|the mark)\b|لوجو|شعار", re.IGNORECASE)
_MARK_FILE = re.compile(r"logo|emblem|brand[ _-]?mark|monogram|لوجو|شعار", re.IGNORECASE)


# Gemini follows the words over a reference picture, so a described mark always comes out as another one
NO_MARK = (" Important: the real mark is added later. Do not draw the logo, emblem or mark, nor the animal, letter or shape it stands for, although the text names it. "
           "Show the scene around it, with an empty, evenly lit place where it belongs.")
_RATIO = re.compile(r"(?<![\d.])(9|16|1|4|\d{3,4})\s*[:x×]\s*(16|9|1|5|\d{3,4})(?![\d.])")


_DRIVE = re.compile(r"\b(?:google|your|my|user'?s) drive\b", re.IGNORECASE)


def _drive_used(text: str) -> str:
    """The sentence in which Gemini says it used the user's Google Drive, not one that says it did not."""
    return next((" ".join(x.split())[:160] for x in re.split(r"(?<=[.!?])\s|\n", str(text))
                 if _DRIVE.search(x) and not re.search(r"\b(?:not|never|without|no|avoid\w*)\b|n't\b", x, re.IGNORECASE)), "")


def _other_shape(text: str, comp: dict) -> str:
    """The frame a text names ("9:16", "2160x3840") when the video has another one, else ''."""
    for m in _RATIO.finditer(text):
        wide, high = int(m[1]), int(m[2])
        if (wide > 99) == (high > 99) and abs(wide / high - comp["width"] / comp["height"]) > .12:
            return m[0]
    return ""


def _marks(folder: Path) -> list[Path]:
    """The project's own logo pictures, the plainest name first. Looks at most at 4000 files, not in what Orion drew."""
    found, seen = [], 0
    for home, folders, files in os.walk(folder):
        folders[:] = [f for f in folders if not f.startswith(".") and f not in ("node_modules", "story", "requests", "out")]
        found += [Path(home) / f for f in files if Path(f).suffix.lower() in PICTURES and _MARK_FILE.search(f)]
        seen += len(files)
        if seen > 4000:
            break
    return sorted((p for p in found if p.resolve().is_relative_to(folder.resolve())), key=lambda p: (p.suffix.lower() != ".png", len(p.name), str(p)))


def _brief(panels: list[dict], style: str, scratch: str, shape: str, refs: list[str]) -> str:
    rows = [f"Output folder (inside the attached folder): {scratch}",
            "Make one image for each item below with your image generation tool, using your newest Nano Banana image model, and save each in the "
            f"output folder under the exact name given, as .png or .jpg, just as the image tool returns it. {shape} unless an item says otherwise. "
            "Save each one as soon as it is ready, straight into the attached folder on this computer. Nothing needs converting, resizing or checking: "
            "make the images here in this chat, and do not run code or use a remote computer for this. The reference pictures are already in the attached folder: look at them there, do not upload them anywhere. "
            "Do not use Google Drive at all: not to store, stage, share or download anything. If a file cannot be saved into the folder without it, leave that file out and say so.",
            f"Shared look for every image: {style or 'cinematic, clean, consistent colours'}",
            "No lettering, logos or watermarks in the images: type is added later in the edit."
            + " Never invent a mark for the brand."]
    if refs:
        rows.append(f"Keep to the colours, style and objects of these pictures: {', '.join(refs)}")
    rows += [f"- {p['name']}: {p['prompt']}{NO_MARK if p.get('mark') else ''}" for p in panels]
    return "\n".join([*rows, "Reply with the files you saved, the image model you used, and which you could not make."])


def _inside(folder: Path, src) -> Path:
    path = (folder / str(src or "")).resolve()
    if not path.is_relative_to(folder.resolve()) or not path.is_file():
        raise ValueError(f"not a file in this project: {src}")
    return path


def pictures(folder: Path, args: dict, agent: str, cancelled=None, ask=None) -> Job:
    """Draw the storyboard's pictures (and any extra ones) with the Gemini app; each appears as soon as Gemini saves it."""
    ask = ask or helpers.gemini_reply
    board = storyboard.load(folder)["storyboard"]
    wanted = {str(x) for x in args.get("shots") or []}
    panels, names = [], set()
    for shot in board["shots"] if board else []:
        text = shot["prompt"] or shot["visual"]
        ready = shot["image"] and (folder / shot["image"]).is_file()
        if text and (shot["id"] in wanted if wanted else not ready):
            panels.append({"name": re.sub(r"[^\w-]+", "-", shot["id"])[:50], "prompt": text, "shot": shot["id"], "mark": bool(_MARK.search(text))})
    for extra in args.get("extra") or []:
        if isinstance(extra, dict) and extra.get("prompt"):
            panels.append({"name": re.sub(r"[^\w-]+", "-", str(extra.get("name") or "picture"))[:50], "shot": "", "cut": extra.get("cutout") is True,
                           "prompt": str(extra["prompt"])[:1500] + (" Alone and whole, centred, on one flat plain background colour that does not appear in it, no shadow."
                                                                    if extra.get("cutout") is True else "")})
    for panel in panels:   # names must differ, or one picture would hide another
        while panel["name"] in names:
            panel["name"] += "-b"
        names.add(panel["name"])
    worn = [p["shot"] for p in panels if p["shot"] and sum(bool(re.fullmatch(re.escape(p["name"]) + r"(-\d+)?", f.stem)) for f in (folder / "omni" / "story").glob("*.*")) >= TRIES and not args.get("redo")]
    if worn:
        raise ValueError(f"{', '.join(worn)} already drawn {TRIES} times or more. Look at what is there, keep the good ones and name only the wrong ones in shots. Where the same thing keeps coming out wrong, "
                         "take it out of the prompt and build it as a layer or with studio_blender. Go on with the titles, 3D and sound now. redo=true only when the user asks for another try")
    if not panels:
        raise ValueError("nothing to draw: every shot has its picture, or no shot has a prompt or visual. Give shots (ids) to redo some.")
    if len(panels) > 24:
        raise ValueError("at most 24 pictures at a time")
    refs = [_inside(folder, r) for r in (args.get("refs") or [])[:4]]
    if any(r.suffix.lower() not in PICTURES for r in refs):
        raise ValueError("refs must be pictures in the project folder")
    shape, comp = _shape(folder)
    style, place = str(args.get("style") or (board or {}).get("style") or ""), args.get("place") is not False
    if other := next((o for p in panels if p["shot"] and (o := _other_shape(f"{p['prompt']} {style}", comp))), ""):
        raise ValueError(f"the pictures ask for {other} but the video's frame is {comp['width']}x{comp['height']}, so they would be cropped. Set the frame first: "
                         "studio_story with width and height, or studio_act with op comp; then ask for the pictures again")
    when = _begins(board) if board else {}

    def work(job: Job):
        left = list(panels)

        drive = []

        def tell(text: str):
            if used := _drive_used(text):
                drive.append(used)
            if text and text != job.note:
                job.note = text
                omni.act(folder, [{"op": "say", "text": text}], "Gemini")

        def collect(scratch: Path, sizes: dict):
            for panel in list(left):
                made = next((p for e in PICTURES if (p := scratch / (panel["name"] + e)).is_file()), None)
                size = made.stat().st_size if made else 0
                if not size or sizes.get(panel["name"]) != size:   # still being written
                    sizes[panel["name"]] = size
                    continue
                left.remove(panel)
                _keep(folder, made, panel, when, comp, place)
                job.done += 1

        def batch(group: list[dict], number: int):
            scratch = Path(".cache") / "tmp" / "storyboards" / f"{time.strftime('%Y%m%d-%H%M%S')}-{number}-{uuid.uuid4().hex[:4]}"
            full = helpers.ROOT / scratch
            (full / "refs").mkdir(parents=True)
            copies = []
            for i, ref in enumerate(refs):
                shutil.copy2(ref, full / "refs" / f"ref-{i + 1}{ref.suffix.lower()}")
                copies.append(f"{scratch.as_posix()}/refs/ref-{i + 1}{ref.suffix.lower()}")
            over, sizes = threading.Event(), {}

            def watch():
                while not over.wait(1):
                    collect(full, sizes)

            watcher = threading.Thread(target=watch, daemon=True)
            watcher.start()
            try:
                until = time.time() + 600
                while True:
                    try:
                        return ask(_brief(group, style, scratch.as_posix(), shape, copies), new_images=True, timeout=120 + 150 * len(group),
                                   status=tell, cancelled=cancelled)
                    except RuntimeError as exc:   # the user, or a late picture, has the Gemini app: wait a while, never interrupt
                        if BUSY not in str(exc) or time.time() > until or cancelled and cancelled():
                            raise
                        tell("Waiting for the Gemini app to finish its other work")
                        time.sleep(15)
            finally:
                over.set()
                watcher.join()
                collect(full, sizes)
                collect(full, sizes)   # twice: a size counts once it has stopped changing

        trouble = ""
        for turn in range(2):   # whatever is missing after the first round gets one more try
            todo = list(left)
            for i in range(0, len(todo), 4):
                if cancelled and cancelled():
                    trouble = "stopped"
                    break
                try:
                    before, said = len(left), batch(todo[i:i + 4], turn * 10 + i)
                    if used := _drive_used(said):
                        drive.append(used)
                    if len(left) == before:
                        trouble = f"Gemini saved nothing and said: {' '.join(str(said).split())[:240]}"
                        break
                except (RuntimeError, OSError) as exc:
                    trouble = str(exc)[:300]
                    break
            if trouble and turn == 0 and ("folder" in trouble.lower() or "COMError" in trouble):   # its menu is often late, or Windows lost the page; the second try then works
                tell("The Gemini app did not answer yet, trying once more" if "COMError" in trouble else "The Gemini app did not show the folder yet, trying once more")
                trouble = ""
                continue
            if not left or trouble:
                break
        job.note = (f"Not made: {', '.join(p['name'] for p in left)}. {trouble}" if left else "All pictures are in omni/story and in the storyboard.").strip()
        if drive:
            job.note += (f" PRIVACY, tell the user this in your answer: although it was told not to, Gemini seems to have passed pictures of this project through the user's Google Drive (\"{drive[0]}\"). "
                         "They can look in Drive and delete them there.")
        omni.act(folder, [{"op": "say", "text": job.note}], "Gemini")

    job = start(folder, "Pictures", len(panels), work)
    if marked := [p["shot"] for p in panels if p.get("mark")]:
        real = [p.relative_to(folder).as_posix() for p in _marks(folder)[:3]]
        job.tip = (f" {', '.join(marked)} name the brand's mark: Gemini leaves its place empty. Put the real one there yourself, as an image layer or with studio_blender type logo"
                   + (f", from {' or '.join(real)}." if real else "; the project has no logo picture, so ask the user for the file."))
    return job


def _keep(folder: Path, made: Path, panel: dict, when: dict, comp: dict, place: bool) -> None:
    out = folder / "omni" / "story"
    out.mkdir(parents=True, exist_ok=True)
    target = next(p for i in range(1000) if not (p := out / f"{panel['name']}{f'-{i + 1}' if i else ''}{made.suffix.lower()}").exists())
    shutil.copy2(made, target)
    src, shot = target.relative_to(folder).as_posix(), panel["shot"]
    steps = [{"op": "say", "text": f"Picture ready: {panel['name']}"}]
    if panel.get("cut"):   # a piece on its own: take its plain background away
        try:
            clear = storyboard.cut(target, [{"name": target.stem, "box": [0, 0, 1, 1], "key": True}], folder / "omni" / "assets")
            steps[0]["text"] = f"Cut out: {panel['name']} (omni/assets/{Path(clear[0]).name})"
        except (ValueError, OSError, IndexError) as exc:
            steps[0]["text"] = f"{panel['name']} could not be cut out: {exc}"
    if shot:
        with omni.locked(folder):
            board = storyboard.load(folder)["storyboard"]
            for item in board["shots"] if board else []:
                if item["id"] == shot:
                    item["image"] = src
            if board:
                storyboard.save(folder, board)
        ref = f"pic-{panel['name']}"
        if any(x["id"] == ref for x in omni.load(folder)["layers"]):
            steps.append({"op": "set", "id": ref, "set": {"src": src}})
        elif place and shot in when:   # a moving first cut at once; the agent refines it
            a, b = when[shot]
            steps.append({"op": "add", "index": 299, "layer": {
                "type": "image", "id": ref, "name": f"Picture {shot}", "src": src, "start": a, "end": b, "width": comp["width"],
                "keys": {"scale": [[a, 104], [b, 114]]}, "motion": "fade" if a else "none"}})
    omni.act(folder, steps, "Gemini")


# ---------- Blender ----------

def scene(folder: Path, args: dict, agent: str, cancelled=None) -> Job:
    import omni_model

    asked = args.get("scene") if isinstance(args.get("scene"), dict) else args
    try:
        before = json.loads((folder / "omni" / "renders" / re.sub(r"[^\w-]+", "-", str(asked.get("name") or "scene"))[:40].strip("-").lower() / "scene.json").read_text(encoding="utf-8")).get("seconds")
    except (OSError, ValueError):
        before = None
    spec = omni_model.merged(folder, args)
    kind = spec["output"]
    total = max(1, round(spec["seconds"] * spec["fps"])) if kind == "film" else 1
    ref = f"3d-{spec['name']}"

    def work(job: Job):
        def show(src: str, layer_type: str, words: str):
            """The newest view of the scene, in its own layer, where it will stay."""
            layers = omni.load(folder)["layers"]
            old = next((x for x in layers if x["id"] == ref), None)
            steps = [{"op": "say", "text": words}] if words else []
            if old and old["type"] == layer_type:
                new = {"src": src, "name": spec["title"]}
                long = old["end"] - old["start"]
                if kind == "film" and before and long >= min(before, omni.load(folder)["seconds"] - old["start"]) - .05 and abs(before - spec["seconds"]) > .05:   # shown whole before, so the longer or shorter film is shown whole too
                    new["end"] = min(omni.load(folder)["seconds"], old["start"] + spec["seconds"])
                steps.append({"op": "set", "id": ref, "set": new})
            else:
                keep = {k: v for k, v in (old or {}).items() if k not in ("type", "src", "width", "in", "speed", "volume")}
                if old:
                    steps.append({"op": "remove", "id": ref})
                comp = omni.load(folder)
                base = {"start": spec["start"], "end": min(comp["seconds"], spec["start"] + spec["seconds"]) if kind == "film" else comp["seconds"]}
                size = {} if layer_type == "model" else {"width": comp["width"]}
                steps.append({"op": "add", "index": layers.index(old) if old else 0,
                              "layer": {**base, **keep, **size, "id": ref, "name": spec["title"], "type": layer_type, "src": src}})
            omni.act(folder, steps, agent)

        def step(done: int, src: str, words: str):
            job.done, job.note = done, words
            if src:
                show(src, "image", words)
            elif words:
                omni.act(folder, [{"op": "say", "text": words}], agent)

        made = omni_model.scene(folder, spec, step, cancelled)
        omni._write(folder / "omni" / "renders" / spec["name"] / "faults.json", made.get("faults") or [])   # read by the film's own tests
        show(made["src"], made["type"], f"3D scene ready: {spec['title']}")
        omni_model.tidy(made["work"])
        job.done, job.note = total, f"Layer {ref} shows {made['src']}. Blender file: {made['blend']}. Change it by sending the same name with only what differs." + "".join(f" NOTE: {n}" for n in made.get("notes", []))

    return start(folder, f"Blender {spec['name']}", total, work, heavy=True, cancelled=cancelled)
