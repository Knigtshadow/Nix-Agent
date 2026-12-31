"""The longer jobs behind Omni Studio: the storyboard, its pictures (drawn by the Gemini app) and Blender scenes.

Each job works in the background and shows every result in the studio the moment it exists, so the agent can go on building.
"""
from __future__ import annotations

import re
import shutil
import threading
import time
import uuid
from pathlib import Path

import helpers
import omni
import storyboard

PICTURES = (".png", ".jpg", ".jpeg", ".webp")
BUSY = "still answering another"
_jobs: dict[tuple[str, str], "Job"] = {}
_lock = threading.Lock()


class Job:
    def __init__(self, kind: str, total: int):
        self.kind, self.total, self.done, self.note, self.over = kind, total, 0, "starting", threading.Event()

    def line(self) -> str:
        return f"{self.kind}: {self.done} of {self.total} done, {'finished' if self.over.is_set() else 'working'}. {self.note}".strip()


def start(folder: Path, kind: str, total: int, work) -> Job:
    """Run work(job) in the background. One job of a kind per project."""
    key = (str(folder.resolve()), kind)
    with _lock:
        old = _jobs.get(key)
        if old and not old.over.is_set():
            raise ValueError(f"{old.line()} Wait for it: studio_look with wait=true.")
        job = _jobs[key] = Job(kind, total)

    def run():
        try:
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
    return [job.line() for (where, _), job in _jobs.items() if where == home]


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


def story(folder: Path, args: dict, agent: str) -> dict:
    """Add to the storyboard or change it. Shots with a known id are updated, others are added at the end."""
    shots = args.get("shots") or []
    if not isinstance(shots, list) or not all(isinstance(s, dict) for s in shots):
        raise ValueError("shots must be a list of objects")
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
        board.update({k: args[k] for k in ("title", "concept", "audience", "format", "style", "review") if args.get(k)})
        known = {r["note"] for r in board["research"]}
        board["research"] += [r for r in notes if r["note"] not in known]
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
        board = storyboard.save(folder, board)["storyboard"]
        total = sum(s["seconds"] for s in board["shots"])
        shape = None
        if shots and not any(la["type"] != "audio" for la in omni.load(folder)["layers"]):   # nothing drawn yet: the plan sets the frame
            wide, high = storyboard.FORMATS[board["format"]][:2]
            shape = {"op": "comp", "width": wide, "height": high, "seconds": total}
    steps = [{"op": "say", "text": f"Found: {r['note']}"} for r in notes[:6]]
    steps += [{"op": "say", "text": f"Shot {i + 1}, {s['purpose']}: {s['on_screen'] or s['visual']}"} for i, s in enumerate(board["shots"])
              if any(x.get("id") in (None, s["id"]) for x in shots)][:12]
    if shape:
        steps.insert(0, shape)
    omni.act(folder, steps or [{"op": "say", "text": "Updating the storyboard"}], agent)
    score = storyboard.score(folder, board)
    gaps = [f"{s['id']} has no {what}" for s in board["shots"] for what in ("script", "visual", "animation", "prompt") if not s[what]]
    return {"shots": {k: f"{a:g}-{b:g}s" for k, (a, b) in _begins(board).items()}, "plan_score": score["measured"],
            "weak": [f"{c['name']}: {c['note']}" for c in score["checks"] if c["points"] < c["of"] * .8], "missing": gaps[:20],
            "research_notes": len(board["research"]), "total_seconds": total, **({"left_from_before": left} if left else {})}


GUIDE = """Story: {"title","concept","audience","format":"reel"|"ad"|"feed"|"promo"|"explainer"|"cartoon","style":"the look every picture shares",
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


def _brief(panels: list[dict], style: str, scratch: str, shape: str, refs: list[str]) -> str:
    rows = [f"Output folder (inside the attached folder): {scratch}",
            "Make one image for each item below with your image generation tool, using your newest Nano Banana image model, and save each in the "
            f"output folder under the exact name given, as .png or .jpg, just as the image tool returns it. {shape} unless an item says otherwise. "
            "Save each one as soon as it is ready, straight into the attached folder on this computer. Nothing needs converting, resizing or checking: "
            "do not run code or use a remote computer for this. The reference pictures are already in the attached folder: look at them there, do not upload them anywhere.",
            f"Shared look for every image: {style or 'cinematic, clean, consistent colours'}",
            "No lettering, logos or watermarks in the images: type is added later in the edit."]
    if refs:
        rows.append(f"Keep to the colours, style and objects of these pictures: {', '.join(refs)}")
    rows += [f"- {p['name']}: {p['prompt']}" for p in panels]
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
            panels.append({"name": re.sub(r"[^\w-]+", "-", shot["id"])[:50], "prompt": text, "shot": shot["id"]})
    for extra in args.get("extra") or []:
        if isinstance(extra, dict) and extra.get("prompt"):
            panels.append({"name": re.sub(r"[^\w-]+", "-", str(extra.get("name") or "picture"))[:50], "shot": "", "cut": extra.get("cutout") is True,
                           "prompt": str(extra["prompt"])[:1500] + (" Alone and whole, centred, on one flat plain background colour that does not appear in it, no shadow."
                                                                    if extra.get("cutout") is True else "")})
    for panel in panels:   # names must differ, or one picture would hide another
        while panel["name"] in names:
            panel["name"] += "-b"
        names.add(panel["name"])
    if not panels:
        raise ValueError("nothing to draw: every shot has its picture, or no shot has a prompt or visual. Give shots (ids) to redo some.")
    if len(panels) > 24:
        raise ValueError("at most 24 pictures at a time")
    refs = [_inside(folder, r) for r in (args.get("refs") or [])[:4]]
    if any(r.suffix.lower() not in PICTURES for r in refs):
        raise ValueError("refs must be pictures in the project folder")
    shape, comp = _shape(folder)
    style, place = str(args.get("style") or (board or {}).get("style") or ""), args.get("place") is not False
    when = _begins(board) if board else {}

    def work(job: Job):
        left = list(panels)

        def tell(text: str):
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
                    if len(left) == before:
                        trouble = f"Gemini saved nothing and said: {' '.join(str(said).split())[:240]}"
                        break
                except (RuntimeError, OSError) as exc:
                    trouble = str(exc)[:300]
                    break
            if not left or trouble:
                break
        job.note = (f"Not made: {', '.join(p['name'] for p in left)}. {trouble}" if left else "All pictures are in omni/story and in the storyboard.").strip()
        omni.act(folder, [{"op": "say", "text": job.note}], "Gemini")

    return start(folder, "Pictures", len(panels), work)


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
                steps.append({"op": "set", "id": ref, "set": {"src": src}})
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
        show(made["src"], made["type"], f"3D scene ready: {spec['title']}")
        omni_model.tidy(made["work"])
        job.done, job.note = total, f"Layer {ref} shows {made['src']}. Blender file: {made['blend']}. Change it by sending the same name with only what differs."

    return start(folder, "Blender", total, work)
