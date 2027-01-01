"""A crew for Omni Studio: many agents build one video at the same time, each with its own cursor, on models that cost nothing.

Words, plans and actions come from the free Nous model (or a model on this PC); looking at the picture is done by a local model
that can see. Nothing here ever calls a paid model. Every worker may touch only its own shot, and a shot that ends up worse is put back.
"""
from __future__ import annotations

import base64
import json
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import omni
import omni_make

CREW = 8          # at once; the free model answers this many without queueing
TURNS = 9         # of one worker
EDGE = .6         # seconds a shot may reach into its neighbours, for transitions
NAMES = ("Nova", "Vega", "Lyra", "Orla", "Rigel", "Mira", "Atlas", "Juno", "Cleo", "Iris", "Taro", "Zed")
PROXY = "http://127.0.0.1:8645/v1/chat/completions"
TASTE = """You are a senior motion designer working inside Omni Studio beside other designers. You own ONE shot. Work only with the act tool, in small groups.
House rules:
- One idea a shot, one thing to look at. The 3D film or picture is the hero; words support it and never cover it.
- Order of arrival: background, hero, headline, details. Overlap them by 0.08 to 0.2 seconds. Settle by 40% of the shot, then drift slowly to the cut.
- Vary how things arrive. Use what fits the idea: the effects pixels, scan, slices, dots, iris, wipe with keys on "done" (1 hidden, 0 shown), or the text anims decode, rise, spread. Never the same one twice in a shot.
- Eases: keys are [second, value]; use 3 or more keys to overshoot by 3 to 6 percent and settle. Nothing moves at constant speed, nothing spins without a reason.
- Real 3D (a "model" layer) can turn (ry, rx), come apart (explode 0 to 100), open (open 0 to 100) and build from cubes (build 0 to 100).
- Text: {text}, strong contrast, brand colours only.
- Backgrounds, films and watermarks drift one way, slowly. No wobble on them, and at most one overshoot on anything.
- Do not delete work that is good. Change only what makes the shot better. If the shot is already right, call done at once and say so."""


def taste(comp: dict) -> str:
    """The house rules, with sizes for this video's own frame."""
    w, h = comp["width"], comp["height"]
    top, bottom = (.12, .833) if h > w * 1.2 else (.07, .93)   # upright: the app's own buttons lie over both ends
    return TASTE.replace("{text}", f"at least {round(min(w, h) * .0315)} px, inside x {round(w * .074)} to {round(w * .926)} and y {round(h * top)} to {round(h * bottom)} of this {w}x{h} frame")


def craft(shot: dict) -> str:
    """Two pieces of Orion Alpha's craft that fit this shot. Free models know little of it; without the brain the work goes on."""
    try:
        import motion_brain

        return motion_brain.tips(" ".join(str(shot.get(k) or "") for k in ("purpose", "visual", "animation", "lighting"))[:800])
    except Exception:  # noqa: BLE001
        return ""


# ---------- models that cost nothing ----------
def free_model() -> str:
    import local_anthropic_bridge

    name = local_anthropic_bridge._discover_free_model()
    return name if name.endswith(":free") else ""   # never guess: a name without :free could cost money


def _post(url: str, body: dict, wait: float) -> dict:
    ask = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", "Authorization": "Bearer local"})
    with urllib.request.urlopen(ask, timeout=wait) as reply:
        return json.load(reply)["choices"][0]["message"]


def chat(messages: list[dict], tools: list[dict] | None, eyes: "Eyes", stopped) -> dict:
    """One answer from the free model; when it is busy or gone, from the model on this PC."""
    said = "no free model is available"
    for pause in (0, 3, 9):
        name = free_model()
        if not name or stopped():
            break
        if pause:
            time.sleep(pause)
        try:
            return _post(PROXY, {"model": name, "messages": messages, "max_tokens": 6000, "temperature": .5, **({"tools": tools} if tools else {})}, 150)
        except (urllib.error.URLError, OSError, KeyError, IndexError, ValueError) as exc:
            said = str(exc)
            if isinstance(exc, urllib.error.HTTPError) and exc.code in (400, 401, 402, 403):
                break
    if stopped():
        raise ValueError("stopped")
    if not eyes.start():
        raise ValueError(f"{said}, and no local model could start: {eyes.why}")
    return eyes.chat(messages, tools)


class Eyes:
    """A local model that can see. Started when first needed, on its own port, and closed with the crew."""

    def __init__(self):
        self.proc = self.tie = None
        self.port, self.why, self.lock = 0, "", threading.Lock()

    def start(self) -> bool:
        with self.lock:
            if self.proc and self.proc.poll() is None:
                return True
            if self.why:
                return False
            sys.path.insert(0, str(omni.ROOT / "agent"))
            import llamacpp_engine
            import local_runtime

            binary = llamacpp_engine._find_llama_server()
            pairs = [(m, p) for d in llamacpp_engine.get_llamacpp_engine()._all_model_dirs() if d.is_dir() for p in d.rglob("*mmproj*.gguf")
                     for m in p.parent.glob("*.gguf") if "mmproj" not in m.name.lower()]
            if not binary or not pairs:
                self.why = "no local model that can see is installed (Models page: one with an mmproj file)"
                return False
            model, sight = min(pairs, key=lambda x: x[0].stat().st_size)
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                self.port = s.getsockname()[1]
            self.proc = subprocess.Popen([binary, "-m", str(model), "--mmproj", str(sight), "--host", "127.0.0.1", "--port", str(self.port), "--ctx-size", "12288",
                                          "--fit", "on", "--parallel", "1", "--jinja", "--reasoning-budget", "0"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         env=local_runtime.environment(binary), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.tie = local_runtime.die_with_orion(self.proc)
            until = time.time() + 120
            while time.time() < until and self.proc.poll() is None:
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=2):
                        return True
                except OSError:
                    time.sleep(.5)
            self.why = "the local model did not start"
        self.close()
        return False

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        with self.lock:
            return _post(f"http://127.0.0.1:{self.port}/v1/chat/completions", {"messages": messages, "max_tokens": 1500, "temperature": .2, **({"tools": tools} if tools else {})}, 240)

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()   # only the one started here


# ---------- one worker ----------
def shot_layers(comp: dict, window: tuple[float, float]) -> list[dict]:
    a, b = window
    return [x for x in comp["layers"] if x["start"] >= a - EDGE and x["end"] <= b + EDGE and x["end"] - x["start"] > 0]


def riders(comp: dict, window: tuple[float, float]) -> dict[str, dict]:
    """{text id: the card it sits on}: a small shape under it, near it, at the same time."""
    layers, out = shot_layers(comp, window), {}
    for i, t in enumerate(layers):
        if t["type"] == "text":
            card = next((c for c in layers[i + 1:] if c["type"] == "shape" and c.get("kind") == "rect" and (c.get("height") or 0) < 420 and abs(c["y"] - t["y"]) < c["height"] / 2
                         and abs(c["x"] - t["x"]) < c["width"] / 2 and c["start"] < t["end"] and t["start"] < c["end"]), None)
            if card:
                out[t["id"]] = card
    return out


def _words(text) -> set[str]:
    return set(re.findall(r"\w+", str(text or "").lower()))


def allowed(actions, comp: dict, window: tuple[float, float], plan: dict | None = None) -> tuple[list[dict], list[str]]:
    """Keep only what belongs to this shot; a new layer is cut to the shot's own time."""
    known = set().union(_words((plan or {}).get("on_screen")), _words((plan or {}).get("script")), *(_words(x.get("text")) for x in shot_layers(comp, window)))
    whole = {x["id"] for x in comp["layers"] if x["type"] in ("video", "image") and (x.get("width") or comp["width"]) * x["scale"] / 100 >= .9 * comp["width"]}
    calm = {"pixels", "scan", "slices", "dots", "iris", "wipe", "blinds", "dissolve", "vignette", "grain", "lightsweep"}
    moves = {"x", "y", "scale", "width", "rx", "ry", "rz", "in", "speed", "start", "end"}
    a, b = window
    mine, good, refused = {x["id"] for x in shot_layers(comp, window)}, [], []
    names, on, place = {x["name"]: x["id"] for x in comp["layers"]}, riders(comp, window), {x["id"]: x for x in comp["layers"]}
    for one in actions if isinstance(actions, list) else []:
        op = one.get("op") if isinstance(one, dict) else None
        if op == "add" and isinstance(one.get("layer"), dict):
            layer = dict(one["layer"])
            if layer.get("type") == "text" and _words(layer.get("text")) - known:
                refused.append(f"add text '{str(layer.get('text'))[:40]}': words that are not in the plan. Never invent facts or labels")
                continue
            if layer.get("type") in ("audio", "camera", "adjustment"):
                refused.append(f"add {layer['type']}: that belongs to the whole film")
                continue
            layer["start"] = max(a - EDGE / 2, omni.number(layer.get("start"), a, 0, 36000))
            layer["end"] = min(b + EDGE / 2, omni.number(layer.get("end"), b, 0, 36000))
            if layer["end"] <= layer["start"]:
                layer["start"], layer["end"] = a, b
            mine.add(str(layer.get("id") or ""))
            good.append({**one, "layer": layer})
        elif op in ("set", "key", "fx", "unfx", "order", "remove"):
            ref = str(one.get("id") or "")
            if names.get(ref, ref) not in mine:
                refused.append(f"{op} {ref}: not a layer of your shot")
            elif op == "set" and isinstance(one.get("set"), dict) and ({"src", "locked"} & set(one["set"])):
                refused.append(f"set {ref}: its file stays")
            elif op == "order":
                refused.append(f"order {ref}: the stacking is shared; add new layers with an index instead")
            elif op == "remove" and place.get(names.get(ref, ref), {}).get("type") in ("video", "model"):
                refused.append(f"remove {ref}: the 3D film stays")
            elif op == "set" and isinstance(one.get("set"), dict) and "text" in one["set"] and _words(one["set"]["text"]) - known:
                refused.append(f"set {ref}: words that are not in the plan. Never invent facts or labels")
            elif names.get(ref, ref) in whole and (one.get("prop") in moves if op == "key" else op == "set" and isinstance(one.get("set"), dict) and moves & set(one["set"])):
                refused.append(f"{op} {ref}: this picture fills the frame and has its own camera move; leave its place, size and time")
            elif op == "fx" and names.get(ref, ref) in whole and one.get("type") not in calm:
                refused.append(f"fx {ref} {one.get('type')}: on a whole-frame picture that burns out or dirties the shot")
            elif names.get(ref, ref) in on and (one.get("prop") in ("x", "y") if op == "key" else op == "set" and isinstance(one.get("set"), dict) and {"x", "y"} & set(one["set"])):
                refused.append(f"{op} {ref}: this text rides on the card {on[names.get(ref, ref)]['id']}; move the card and it follows")
            else:
                good.append(one)
                if op == "key" and one.get("prop") in ("x", "y") and isinstance(one.get("keys"), list):
                    for text, card in on.items():   # the words stay where they sit on the card
                        if card["id"] == names.get(ref, ref):
                            off = place[text][one["prop"]] - card[one["prop"]]
                            good.append({"op": "key", "id": text, "prop": one["prop"], "keys": [[k[0], k[1] + off, *k[2:]] for k in one["keys"] if isinstance(k, list) and len(k) > 1 and isinstance(k[1], (int, float))]})
        else:
            refused.append(f"{op}: not for a shot")
    return good, refused


def _tools() -> list[dict]:
    one = lambda name, words, props, need: {"type": "function", "function": {"name": name, "description": words, "parameters": {"type": "object", "properties": props, "required": need}}}
    return [one("act", "Do studio actions on your shot: add, set, key, fx, unfx, remove. The user watches your cursor do each one.", {"actions": {"type": "array", "items": {"type": "object"}}}, ["actions"]),
            one("see", "Read your shot's layers again after changes.", {}, []),
            one("done", "Finish, with one sentence on what you changed and why.", {"report": {"type": "string"}}, ["report"])]


def _short(layer: dict, w: int) -> dict:
    """A layer without everything that still has its usual value."""
    usual = {"z": 0, "rx": 0, "ry": 0, "rz": 0, "scale": 100, "opacity": 100, "visible": True, "locked": False, "three": False, "shadow": False, "blend": "normal",
             "motion": "none", "motionOut": "none", "loop": "none", "anim": "none", "animOut": "none", "stroke": "", "strokeWidth": 0, "keys": {}, "fx": []}
    return {k: v for k, v in layer.items() if not (k in usual and usual[k] == v)}


def work(folder: Path, name: str, shot: dict, window: tuple[float, float], notes: str, eyes: Eyes, stopped) -> str:
    comp = omni.load(folder)
    seen = lambda: json.dumps([_short(x, comp["width"]) for x in shot_layers(omni.load(folder), window)], ensure_ascii=False)
    plan = {k: shot.get(k) for k in ("id", "purpose", "script", "on_screen", "visual", "animation", "lighting") if shot.get(k)}
    learned = craft(shot)
    talk = [{"role": "system", "content": "\n\n".join(filter(None, (taste(comp), learned and "Craft from Orion Alpha, Orion's trained video brain; use what fits your shot:\n" + learned, omni.guide())))},
            {"role": "user", "content": f"Your name is {name}. The film is {comp['width']}x{comp['height']}, {comp['seconds']:g} s. Your shot runs from {window[0]:g} to {window[1]:g} seconds (all times are seconds of the whole film).\n"
                                        f"The plan for it: {json.dumps(plan, ensure_ascii=False)}\nIts layers now (first is on top): {seen()}\n\nYour job: {notes}\nYou have {TURNS} turns: aim for two or three groups of actions, then done."}]
    omni.act(folder, [{"op": "say", "text": f"Taking shot {shot['id']}"}], name)
    for _ in range(TURNS):
        if stopped():
            return "stopped"
        said = chat(talk, _tools(), eyes, stopped)
        calls = said.get("tool_calls") or []
        talk.append({"role": "assistant", "content": said.get("content") or "", **({"tool_calls": calls} if calls else {})})
        if not calls:
            return " ".join(str(said.get("content") or "").split())[:300] or "nothing to change"
        for call in calls:
            what = call["function"]["name"]
            try:
                args = json.loads(call["function"].get("arguments") or "{}")
            except ValueError:
                args = None
            if what == "done":
                return " ".join(str((args or {}).get("report") or "done").split())[:300]
            if args is None:
                answer = "That was not valid JSON. Send fewer actions at a time."
            elif what == "see":
                answer = seen()
            else:
                actions = args.get("actions")
                if isinstance(actions, str):
                    try:
                        actions = json.loads(actions)
                    except ValueError:
                        actions = []
                good, refused = allowed(actions, omni.load(folder), window, plan)
                result = omni.act(folder, good, name) if good else {"done": 0, "problems": []}
                answer = json.dumps({"done": result["done"], "problems": result["problems"] + refused, **({"ignored": result["ignored"]} if result.get("ignored") else {})}, ensure_ascii=False)
            talk.append({"role": "tool", "tool_call_id": call.get("id") or what, "content": answer})
    return "ran out of turns"


# ---------- judging ----------
JUDGE = """These are frames of a {shape} video, in order, each marked with its time. Judge like a strict art director of the brand it is for.
The film's plan, as data: {film}
For every shot give a score from 0 to 10 (10 = could run as a paid campaign by a top studio; 6 = fine; 3 = amateur) and the ONE thing to fix first, concrete (what, where, which direction).
Look for: words readable and not over busy areas, nothing cut off or overlapping, one clear focus, real depth and light, only the colours and the look the plan names, variety between shots.
Shots: {shots}
Answer with JSON only: {{"shots":[{{"id":"s1","score":7,"fix":"..."}}]}}"""


def _question(folder: Path, begins: dict) -> str:
    """What the art director is asked: about this film's own frame, look and brand, not any other's."""
    board, comp = omni._read(folder / "video" / "storyboard.json", {}), omni.load(folder)
    film = {k: str(board[k])[:400] for k in ("title", "concept", "audience", "style") if isinstance(board, dict) and board.get(k)}
    shape = "vertical" if comp["height"] > comp["width"] else "square" if comp["height"] == comp["width"] else "wide"
    return JUDGE.format(shape=shape, film=json.dumps(film, ensure_ascii=False), shots=", ".join(f"{k} = {a:g} to {b:g} s" for k, (a, b) in begins.items()))


def judge(folder: Path, begins: dict, eyes: Eyes) -> dict:
    """{shot: {score, fix}} from the contact sheet, plus the studio's measured faults."""
    import omni_tools

    words, sheet = omni_tools.look(folder, "Checker", 40)
    faults = [x[2:] for x in words.split("Measured faults", 1)[-1].splitlines()[1:] if x.startswith("- ")] if "Measured faults" in words else []
    out = {"faults": faults, "shots": {}}
    if not sheet:
        out["why"] = "the studio is not open, so there was no picture to judge"
        return out
    if not eyes.start():
        out["why"] = eyes.why
        return out
    picture = "data:image/jpeg;base64," + base64.b64encode(sheet.read_bytes()).decode()
    said = eyes.chat([{"role": "user", "content": [{"type": "image_url", "image_url": {"url": picture}}, {"type": "text", "text": _question(folder, begins)}]}])
    found = re.search(r"\{.*\}", said.get("content") or "", re.S)
    try:
        for s in json.loads(found[0])["shots"] if found else []:
            if s.get("id") in begins:
                out["shots"][s["id"]] = {"score": omni.number(s.get("score"), 5, 0, 10), "fix": str(s.get("fix") or "")[:300]}
    except (ValueError, KeyError, TypeError):
        out["why"] = "the local model's answer could not be read"
    return out


# ---------- the crew ----------
def run(folder: Path, args: dict, agent: str = "Orion", cancelled=None):
    """Start the crew in the background. Returns the job; studio_look with wait=true waits for it."""
    board = omni._read(folder / "video" / "storyboard.json", {})
    if not isinstance(board, dict) or not board.get("shots"):
        raise ValueError("write the storyboard first (studio_story): each shot becomes one worker's job")
    begins = omni_make._begins(board)
    asked = {str(j.get("shot")): str(j.get("job") or "")[:1500] for j in args.get("jobs") or [] if isinstance(j, dict) and j.get("shot") in begins}
    goal = str(args.get("goal") or "Make this shot look and move like the work of a top studio.")[:1500]
    todo = [s for s in board["shots"] if not asked or s["id"] in asked]
    rounds, size = int(omni.number(args.get("rounds"), 2, 1, 4)), int(omni.number(args.get("crew"), CREW, 1, len(NAMES)))
    halt = threading.Event()
    stopped = lambda: halt.is_set() or bool(cancelled and cancelled())

    def job_(job):
        eyes = Eyes()
        try:
            before = judge(folder, begins, eyes)
            first, log = before, []
            for turn in range(rounds):
                if stopped():
                    break
                old = omni.load(folder)
                busy = [s for s in todo if turn == 0 or before["shots"].get(s["id"], {}).get("score", 10) < 8.5 or any(f.startswith(s["id"]) for f in before["faults"])]
                if not busy:
                    break
                job.total = job.done + len(busy)

                def one(pair):
                    i, shot = pair
                    seen = before["shots"].get(shot["id"], {})
                    faults = [f for f in before["faults"] if any(x["id"] in f or x["name"] in f for x in shot_layers(old, begins[shot["id"]]))][:6]
                    notes = " ".join(filter(None, [goal, asked.get(shot["id"]), f"The art director gave it {seen['score']:g} of 10 and says: {seen['fix']}" if seen else "", f"Measured faults to fix: {'; '.join(faults)}" if faults else ""]))
                    try:
                        said = work(folder, NAMES[i % len(NAMES)], shot, begins[shot["id"]], notes, eyes, stopped)
                    except Exception as exc:  # noqa: BLE001 - one worker down must not stop the crew
                        said = f"could not work: {exc}"
                    job.done += 1
                    job.note = f"{NAMES[i % len(NAMES)]} on {shot['id']}: {said}"[:300]
                    log.append(f"{shot['id']} ({NAMES[i % len(NAMES)]}): {said}")

                with ThreadPoolExecutor(size) as crew:
                    list(crew.map(one, enumerate(busy)))
                after = judge(folder, begins, eyes)
                worse = [s["id"] for s in busy if after["shots"].get(s["id"], {}).get("score", 0) < before["shots"].get(s["id"], {}).get("score", 0) or (not after["shots"] and len(after["faults"]) > len(before["faults"]))]
                for ref in worse:
                    put_back(folder, old, begins[ref])
                    log.append(f"{ref}: worse than before, put back")
                    after["shots"][ref] = before["shots"].get(ref, {"score": 0, "fix": ""})
                before = after
            line = lambda j: ", ".join(f"{k} {v['score']:g}" for k, v in j["shots"].items()) or j.get("why", "no scores")
            job.note = (f"Scores by the local art director before: {line(first)}. After: {line(before)}. Measured faults: {len(first['faults'])} before, {len(before['faults'])} after. " + " | ".join(log))[:3000]
            omni.act(folder, [{"op": "say", "text": f"The crew is done: {len(before['faults'])} measured faults left"}], agent)
        finally:
            eyes.close()

    job = omni_make.start(folder, "Swarm", len(todo), job_)
    job.halt = halt
    return job


def stop(folder: Path) -> bool:
    """Ask the crew to stop after what each worker is doing now."""
    job = omni_make._jobs.get((str(folder.resolve()), "Swarm"))
    if not job or job.over.is_set():
        return False
    job.halt.set()
    return True


def put_back(folder: Path, old: dict, window: tuple[float, float]) -> None:
    """The shot's layers as they were, in the same places; the other shots keep their new work."""
    now = omni.load(folder)
    was = shot_layers(old, window)
    own = {x["id"] for x in [*was, *shot_layers(now, window)]}
    kept = [x["id"] for x in now["layers"] if x["id"] not in own]
    where = {x["id"]: i for i, x in enumerate(old["layers"])}
    steps = [{"op": "remove", "id": x["id"]} for x in now["layers"] if x["id"] in own]
    for layer in was:
        at = next((i for i, ref in enumerate(kept) if where.get(ref, -1) > where[layer["id"]]), len(kept))
        kept.insert(at, layer["id"])
        steps.append({"op": "add", "index": at, "layer": layer})
    if steps:
        omni.act(folder, [{"op": "say", "text": "Putting the better version back"}, *steps], "Checker")


GUIDE = """studio_swarm {"task":"ideas","goal":"the whole brief","seconds":20,"crew":6}: writers from different angles, judged, one finished script back, before the storyboard.
studio_swarm: many designers at once, one per shot, each with its own cursor, on free and local models (no paid tokens). {"goal":"what to improve","jobs":[{"shot":"s2","job":"..."}] (leave out for every shot),"rounds":1-4,"crew":1-12}.
A local model that can see scores every shot before and after; a shot that got worse is put back. Runs in the background: go on with something else, then studio_look with wait=true. Needs a storyboard; the more exact each shot's visual and animation text is, the better the crew works."""
