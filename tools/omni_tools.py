"""What an agent can do in Omni Studio. Used by both chat engines; everything lands in the chat's project folder."""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import omni
import omni_make

LOOKS = ("studio_look", "studio_brain", "coder_brain")
CHANGES = ("studio_act", "studio_model", "studio_get_asset", "studio_story", "studio_pictures", "studio_blender", "studio_sound", "studio_swarm", "studio_learn", "coder_learn")
NAMES = LOOKS + CHANGES
MAX_ASSET = 60_000_000
# what the first bytes must look like: the web page's own label for a file is not proof
_KINDS = ((b"\x89PNG\r\n\x1a\n", ".png"), (b"\xff\xd8\xff", ".jpg"), (b"GIF8", ".gif"), (b"glTF", ".glb"), (b"ID3", ".mp3"),
          (b"\xff\xfb", ".mp3"), (b"OggS", ".ogg"), (b"fLaC", ".flac"), (b"\x1aE\xdf\xa3", ".webm"))


def _extension(head: bytes) -> str:
    for start, ext in _KINDS:
        if head.startswith(start):
            return ext
    if head[:4] == b"RIFF":
        return {b"WEBP": ".webp", b"WAVE": ".wav"}.get(head[8:12], "")
    if head[4:8] == b"ftyp":
        return ".m4a" if head[8:11] == b"M4A" else ".mp4"
    return ""


def get_asset(folder: Path, url: str, name: str, credit: str, agent: str, guard) -> str:
    """Download one picture, sound, clip or glb into omni/assets and note where it came from."""
    class Checked(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            refuse(newurl)
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    def refuse(address: str) -> None:
        if not address.startswith(("http://", "https://")):
            raise ValueError("only http(s) addresses")
        why = guard(address)
        if why:
            raise ValueError(why)

    refuse(url)
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    try:
        with urllib.request.build_opener(Checked).open(request, timeout=30) as reply:
            data = reply.read(MAX_ASSET + 1)
    except (urllib.error.URLError, OSError) as exc:
        raise ValueError(f"download failed: {exc}") from exc
    if len(data) > MAX_ASSET:
        raise ValueError("that file is larger than 60 MB")
    ext = _extension(data[:16])
    if not ext:
        raise ValueError("that address is not a picture, sound, video or glb file")
    stem = re.sub(r"[^\w-]+", "-", name or Path(urllib.parse.urlsplit(url).path).stem)[:50].strip("-") or "asset"
    assets = folder / "omni" / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    path = next(p for i in range(1000) if not (p := assets / f"{stem}{f'-{i}' if i else ''}{ext}").exists())
    path.write_bytes(data)
    with omni.locked(folder):
        sources = omni._read(assets / "sources.json", [])
        omni._write(assets / "sources.json", [*sources, {"file": path.name, "url": url, "credit": str(credit or "")[:300]}])
    src = path.relative_to(folder).as_posix()
    omni.act(folder, [{"op": "say", "text": f"Found {path.name}"}], agent)
    return src


def _checked(comp: dict) -> list[str]:
    """What the strict checker says about the layers; works with the studio closed. A broken checker never hides the composition."""
    try:
        import motion_check

        found = motion_check.check_comp(comp)
    except Exception:  # noqa: BLE001
        return []
    found.sort(key=lambda p: (p["level"] != "reject", p["at"]))
    return ["Checker (REJECT must be fixed before the video is shown as done):",
            *(f"- {p['level'].upper()} {p['at']:g}s {p.get('layer') or ''}: {p['text']}"[:300] for p in found[:15])] if found else []


def look(folder: Path, agent: str = "Orion", wait: float = 20) -> tuple[str, Path | None]:
    """The composition in short, and a fresh contact sheet if the studio is open to draw one."""
    comp = omni.load(folder)
    work = omni_make.lines(folder)
    sheet, notes = folder / "omni" / "preview.jpg", folder / "omni" / "preview.json"
    began = time.time()
    if comp["layers"] and wait:
        omni.act(folder, [{"op": "look"}], agent)
        while time.time() - began < wait and not (sheet.is_file() and sheet.stat().st_mtime >= began - .5):
            time.sleep(.3)
    fresh = sheet.is_file() and sheet.stat().st_mtime >= began - .5
    lines = [f"{comp['width']}x{comp['height']}, {comp['seconds']}s at {comp['fps']} fps, {len(comp['layers'])} layers (first is on top):"]
    for layer in comp["layers"]:
        extra = [f"keys on {', '.join(layer['keys'])}"] if layer["keys"] else []
        extra += [f["type"] for f in layer["fx"]] + (["3D"] if layer["three"] else []) + ([] if layer["visible"] else ["hidden"])
        lines.append(f"- {layer['id']} | {layer['type']} | {layer['name']} | {layer['start']:g}-{layer['end']:g}s | x {layer['x']:g} y {layer['y']:g}"
                     + (f" | {', '.join(extra)}" if extra else ""))
    if fresh:
        lines.append("omni/preview.jpg shows the middle of every shot, with its time. Look at it before you say it is good.")
        problems = omni._read(notes, {}) if notes.is_file() else {}
        missing, notes = problems.pop("missing", []), problems.pop("notes", [])
        lines += ["Measured faults, fix each unless it is on purpose:", *(f"- {str(x)[:300]}" for x in notes)] if notes else []
        lines += [f"Effect '{k}' cannot be drawn: {str(v)[:300]}" for k, v in problems.items()] + [f"File not found for {m}" for m in missing]
    elif comp["layers"]:
        lines.append("No picture: Omni Studio is not open, so nothing could draw a preview.")
    if comp["layers"]:
        lines += _checked(comp)
    answers = [f"- “{i['text']}” → {i['status']}: {i['answer']}" for i in omni.ideas(folder)[-6:] if i["status"] != "open" and i["by"] != "You"]
    lines += ["Longer work:", *(f"- {x}" for x in work)] if work else []
    return "\n".join(lines + (["The user's answers:", *answers] if answers else [])), sheet if fresh else None


def _checked_args(name: str, args: dict) -> dict:
    """The arguments as the schemas want them; ValueError says what is wrong. Nulls, lists sent as JSON text and a scene without its wrapper are put right first."""
    import unified_brain_router as router

    args = {k: v for k, v in args.items() if v is not None} if isinstance(args, dict) else args
    spec = next((s["function"]["parameters"]["properties"] for s in schemas() if s["function"]["name"] == name), None)
    if spec and isinstance(args, dict):
        if name == "studio_blender" and "scene" not in args:   # what omni/requests sends
            args = {"scene": {k: v for k, v in args.items() if k != "agent"}, **({"agent": args["agent"]} if "agent" in args else {})}
        args = {k: json.loads(v) if isinstance(v, str) and spec.get(k, {}).get("type") in ("array", "object") else v for k, v in args.items()}
        if name == "studio_story" and isinstance(args.get("research"), list):
            args["research"] = [r if isinstance(r, dict) else {"note": str(r)} for r in args["research"]]
    if errors := router.validate_call(name, args):
        raise ValueError("; ".join(errors[:5]))
    return args


def run(name: str, args: dict, folder: Path, guard, cancelled=None) -> str:
    try:
        args = _checked_args(name, args)
        agent = str(args.get("agent") or "Orion")
        if name == "studio_look":
            if args.get("guide"):
                import omni_model
                import omni_sound
                import omni_swarm

                return "\n\n".join((omni.guide(), omni_make.GUIDE, omni_model.SCENES, omni_sound.GUIDE, omni_swarm.GUIDE))
            if args.get("wait"):
                omni_make.wait(folder, cancelled=cancelled)
            return look(folder, agent)[0]
        if name in ("studio_brain", "studio_learn"):
            import motion_brain

            if name == "studio_learn":
                return motion_brain.learn(args.get("brief"), str(args.get("style") or ""), **{k: args[k] for k in ("kind", "job", "recipe", "palette", "pace", "depth", "sound") if args.get(k)})
            if args.get("find"):
                return motion_brain.find(str(args["find"]))
            return motion_brain.advise(str(args.get("brief") or "")) or "The motion brain has nothing for that; go by the brief."
        if name in ("coder_brain", "coder_learn"):
            import coder_brain

            if name == "coder_learn":
                return coder_brain.learn(str(args.get("job") or "fix_bug"), str(args.get("brief") or ""), **{k: args[k] for k in ("kind", "stack", "pattern", "risk", "verify", "tool") if args.get(k)})
            if args.get("find"):
                return coder_brain.find(str(args["find"]))
            return coder_brain.advise(str(args.get("brief") or "")) or "Orion Coder has nothing for that; proceed by reading the codebase."
        if name == "studio_act":
            actions = args.get("actions")
            return json.dumps(omni.act(folder, json.loads(actions) if isinstance(actions, str) else actions, agent), ensure_ascii=False)
        if name == "studio_get_asset":
            src = get_asset(folder, str(args.get("url") or ""), str(args.get("name") or ""), str(args.get("credit") or ""), agent, guard)
            return f"Saved {src}. Add it with studio_act and src '{src}'."
        if name == "studio_story":
            return json.dumps(omni_make.story(folder, args, agent), ensure_ascii=False)
        if name == "studio_pictures":
            job = omni_make.pictures(folder, args, agent, cancelled)
            return (f"The Gemini app is drawing {job.total} pictures in the background; each lands in omni/story and the studio as soon as it is saved. "
                    "Go on building. studio_look with wait=true waits for them.")
        if name == "studio_blender":
            job = omni_make.scene(folder, args, agent, cancelled)
            return ("Blender is building the scene in the background; the user sees each object and frame in its layer. Go on building. "
                    "studio_look with wait=true waits for it and tells you if it failed.") if not job.over.is_set() else job.line()
        if name == "studio_sound":
            import omni_sound

            return json.dumps(omni_sound.place(folder, args, agent), ensure_ascii=False)
        if name == "studio_swarm":
            import omni_swarm

            job = omni_swarm.run(folder, args, agent, cancelled)
            return (f"{job.total} designers are starting, one per shot, each with its own cursor and on free models. Go on with another part; "
                    "studio_look with wait=true waits for them and gives you the scores.")
        import omni_model

        source = (folder / str(args.get("src") or "")).resolve()
        if not source.is_relative_to(folder.resolve()):
            raise ValueError("src must be a file in the project folder")
        made = omni_model.build(folder, source, str(args.get("mode") or "extrude"), args.get("depth") or .14)
        done = omni.act(folder, [{"op": "add", "layer": {"type": "model", "src": made["src"], "name": source.stem}}], agent)
        return json.dumps({**made, "layer": done["layers"], "problems": done["problems"]})
    except (ValueError, OSError, TypeError) as exc:
        return f"{name} failed: {exc}"


class Desk:
    """For an agent that can only touch the project folder: it leaves requests as files, Orion does them and writes the answer beside them."""

    def __init__(self, folder: Path, decide=None, cancelled=None):
        self.decide, self.cancelled = decide or (lambda name, args: ""), cancelled   # decide returns why not, or nothing
        self.folder, self.box, self.over, self.tried = folder, folder / "omni" / "requests", threading.Event(), {}

    def __enter__(self):
        self.box.mkdir(parents=True, exist_ok=True)
        (self.box / "guide.md").write_text(run("studio_look", {"guide": True}, self.folder, None), encoding="utf-8")
        self.pool = ThreadPoolExecutor(4)
        self.thread = threading.Thread(target=self._watch, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.over.set()
        self.thread.join()
        self.pool.shutdown(wait=False)

    def _watch(self):
        while not self.over.wait(.3):
            self.sweep()
        self.sweep()

    def sweep(self):
        for path in sorted(self.box.glob("*.json"), key=lambda p: p.stat().st_mtime if p.exists() else 0):
            mine = path.with_suffix(".working")
            try:
                if path.is_symlink() or path.stat().st_size > 2_000_000:
                    raise ValueError("the request must be a plain file under 2 MB")
                try:
                    ask = json.loads(path.read_text(encoding="utf-8-sig"))
                except ValueError as exc:   # perhaps still being written
                    first = self.tried.setdefault(path.name, time.time())
                    if time.time() - first < 2:
                        continue
                    raise ValueError(f"not valid JSON: {exc}") from exc
                os.replace(path, mine)   # only one of two runs gets it
                self._answer(path, "Working on it. Wait a few seconds, then read this file again.")
            except OSError:
                continue
            except ValueError as exc:
                self._answer(path, str(exc))
                path.unlink(missing_ok=True)
                self.tried.pop(path.name, None)
                continue
            self.tried.pop(path.name, None)
            self.pool.submit(self._do, path, mine, ask)

    def _answer(self, path: Path, words: str):
        path.with_suffix(".txt").write_text(words, encoding="utf-8")

    def _do(self, path: Path, mine: Path, ask):
        try:
            ask = ask if isinstance(ask, dict) else {"actions": ask}
            who = {"agent": ask.get("agent")}
            inner = lambda key: {**ask[key], **who} if isinstance(ask[key], dict) else who
            if ask.get("model"):
                name, args = "studio_model", {**who, "src": ask["model"], "mode": ask.get("mode"), "depth": ask.get("depth")}
            elif ask.get("look"):
                name, args = "studio_look", {**who, "wait": ask.get("wait") is True}
            elif "story" in ask:
                name, args = "studio_story", inner("story")
            elif "pictures" in ask:
                name, args = "studio_pictures", inner("pictures")
            elif "blender" in ask:
                name, args = "studio_blender", inner("blender")
            elif "sound" in ask:
                name, args = "studio_sound", inner("sound")
            elif "swarm" in ask:
                name, args = "studio_swarm", inner("swarm")
            else:
                name, args = "studio_act", {**who, "actions": ask.get("actions")}
            why = self.decide(name, args)
            said = f"{name} was not allowed: {why}" if why else run(name, args, self.folder, None, self.cancelled)
        except Exception as exc:  # noqa: BLE001 - the agent is waiting for an answer, whatever went wrong
            said = f"failed: {exc}"
        self._answer(path, said)
        mine.unlink(missing_ok=True)


def with_desk(events, folder: Path, decide=None, cancelled=None):
    """Keep the desk open for as long as the agent's run lasts."""
    with Desk(folder, decide, cancelled):
        yield from events


def _known(what: str) -> dict:
    import motion_brain_schema

    return {"type": "string", "enum": list(getattr(motion_brain_schema, what))}


def _known_coder(what: str) -> dict:
    import coder_brain_schema

    return {"type": "string", "enum": list(getattr(coder_brain_schema, what))}


def schemas() -> list[dict]:
    text = {"type": "string"}
    who = {"type": "string", "description": "Your name on the cursor the user watches, e.g. 'Layout'. In a swarm each agent uses its own."}

    def one(name, description, properties, required):
        return {"type": "function", "function": {"name": name, "description": description,
                "parameters": {"type": "object", "properties": properties, "required": required}}}

    return [
        one("studio_look", "See the Omni Studio composition: its layers, and a fresh contact sheet at omni/preview.jpg. "
            "Call once with guide=true to learn the layer fields, actions, effects, presets and Blender scenes. wait=true first waits (up to 100 s) "
            "for pictures and Blender.", {"guide": {"type": "boolean"}, "wait": {"type": "boolean"}, "agent": who}, []),
        one("studio_brain", "Ask Orion Alpha, Orion's trained video brain. brief: a small trained model tells the job and the kind of video (ad, wedding, podcast clip, data film...), what it needs, and picks style, "
            "type animation, colour, pace, depth and sound, with ready studio_act fields. "
            "find: look up any craft question (editing, montage, colour grading, light, effects, keyframes and graphs, 3D, filmmaking, sound), a kind of video, style, type animation, 3D idea, film shot, transition or sound craft.", {"brief": text, "find": text}, []),
        one("studio_learn", "Teach the motion brain what the user really wanted for a brief: the style, the kind of video or the job. Only after the user picked or corrected it, never from your own opinion.",
            {"brief": {"type": "string", "description": "The user's request in their words"}, "style": _known("STYLES"), "kind": _known("KINDS"), "job": _known("JOBS"),
             "recipe": _known("RECIPES"), "palette": _known("PALETTES"), "pace": _known("PACES"), "depth": _known("DEPTHS"), "sound": _known("SOUNDS")}, ["brief"]),
        one("coder_brain", "Ask Orion Coder, Orion's trained software engineering brain. brief: classifies job, task kind, stack, engineering pattern, risk, verification mode, and tool chain with a Dependency-Node Protocol. find: look up coding/debugging/architecture craft topics.", {"brief": text, "find": text}, []),
        one("coder_learn", "Teach Orion Coder a user-confirmed correction for a coding brief (job, kind, stack, pattern, risk, verify, tool). Only call after user confirmation.",
            {"brief": {"type": "string", "description": "The user's coding request"}, "job": _known_coder("JOBS"), "kind": _known_coder("KINDS"), "stack": _known_coder("STACKS"),
             "pattern": _known_coder("PATTERNS"), "risk": _known_coder("RISKS"), "verify": _known_coder("VERIFIES"), "tool": _known_coder("TOOLS")}, ["brief", "job"]),
        one("studio_story", "Write the storyboard the user watches: research notes, concept, script and shots. Send a few shots at a time; a shot with a "
            "known id is updated. It answers with each shot's time, a plan score, and what is weak or missing.",
            {"title": text, "concept": text, "audience": text, "format": {"type": "string", "enum": ["reel", "ad", "feed", "promo", "explainer", "cartoon"]},
             "style": {"type": "string", "description": "The look every picture shares: palette, light, lens, material, mood."},
             "research": {"type": "array", "items": {"type": "object"}, "description": "[{note, source}] facts you found, each with its file or web address"},
             "shots": {"type": "array", "items": {"type": "object"}, "description": "[{id, seconds, purpose: hook|problem|value|proof|transition|cta, script, "
                       "on_screen, visual, animation, lighting, sound, prompt: what the picture shows}]"},
             "remove": {"type": "array", "items": text}, "agent": who}, []),
        one("studio_pictures", "Draw the storyboard's missing pictures with the Gemini desktop app (Nano Banana) in the background. Gemini is put back on the "
            "model and chat it was on. Each picture appears in the studio when it is ready. extra makes other pictures, such as one object on a plain background to cut out.",
            {"shots": {"type": "array", "items": text, "description": "Shot ids to draw again; leave out for every shot without a picture"},
             "extra": {"type": "array", "items": {"type": "object"}, "description": "[{name, prompt, cutout: true to get it with a transparent background}]"}, "style": text,
             "refs": {"type": "array", "items": text, "description": "Up to 4 project pictures (logo, brand sheet) whose colours and objects to keep"},
             "place": {"type": "boolean", "description": "false: do not add the pictures as layers"}, "agent": who}, []),
        one("studio_blender", "Build and render a real 3D scene in Blender: text, logos, DNA, particles, glass, metal, lights, camera moves, keyframes. "
            "Runs in the background and is shown object by object. See the guide for the scene format.", {"scene": {"type": "object"}, "agent": who}, ["scene"]),
        one("studio_sound", "Score the whole video from its own animation: a sound on every cut, reveal, card and part that locks, music whose lift lands on the big moment, "
            "mixed to -14 LUFS. list shows what sounds or music the user owns.",
            {"music": {"type": "string", "description": "Part of a song's file name in the user's folders, or a project file"}, "drop": {"type": "number", "description": "Second of the big reveal"},
             "bpm": {"type": "number"}, "key": text, "sounds": {"type": "array", "items": {"type": "object"}, "description": "[{at, kind, gain, long, src}] instead of the automatic ones"},
             "add": {"type": "array", "items": {"type": "object"}}, "list": text, "agent": who}, []),
        one("studio_swarm", "Put many designers on the video at once, one per shot, each with its own cursor, on free and local models. A local model that can see scores every "
            "shot before and after and worse work is put back. Use it for every new video once the storyboard and main layers stand.",
            {"goal": text, "jobs": {"type": "array", "items": {"type": "object"}, "description": "[{shot, job}]; leave out for every shot"},
             "rounds": {"type": "number"}, "crew": {"type": "number"}, "agent": who}, ["goal"]),
        one("studio_act", "Build in Omni Studio: add, set, key, fx, order, remove, comp, say, ask, effect. The user watches your cursor do each "
            "action, so send small groups in the order a designer would work, and give layers ids and clear names.",
            {"actions": {"type": "array", "items": {"type": "object"}}, "agent": who}, ["actions"]),
        one("studio_model", "Turn a picture into a real 3D layer with Blender ('extrude' follows its outline, 'relief' raises light areas), "
            "or bring in a glb, gltf, obj, stl or fbx file.", {"src": text, "mode": {"type": "string", "enum": ["extrude", "relief"]},
                                                                "depth": {"type": "number"}, "agent": who}, ["src"]),
        one("studio_get_asset", "Download one picture, sound, clip or glb into omni/assets. Only use files whose licence allows it, and say "
            "the author and licence in credit.", {"url": text, "name": text, "credit": text, "agent": who}, ["url", "credit"]),
    ]


BRIEF = """## Omni Studio (layers, like After Effects, with Blender and Gemini pictures inside)
You are part of this studio and control all of it. The user watches every step live beside this chat, so do the work here with the studio_ tools (or omni/requests, below). A video made any other way counts as not done: no After Effects tools or scenes, no Python, FFmpeg or HTML render scripts, even if a skill, a project file or an earlier plan says so, unless the user asks for that program by name. An existing storyboard, script or picture in the project is material to bring in here. Do not write omni/comp.json or video/storyboard.json yourself. Prefer this over video/timeline.json unless the user is in the cut editor.
Work in this order, and do not skip a step for a new video:
1. Learn: studio_look with guide=true once, then studio_look. Read the project's brand files, copy, logo and colours.
2. Research: list what the request leaves open (audience, message, facts, offer, tone, length, platform, references, sound). Find each answer in the project first, then with web_search or ask_gemini. Never invent facts, prices or claims about the brand: use what a file or page says and keep the source. If the web is not allowed, say so in one line and work from the files. Ask the user only what nobody else can answer.
3. Story: studio_story with the research notes, concept, one shared style line, and every shot with script, on_screen words, visual, animation, lighting, sound and a picture prompt (subject, setting, light, lens, colours, no lettering). Fix what it calls weak or missing.
4. Pictures: studio_pictures, with refs for the logo or brand sheet. They arrive while you go on. Use studio_get_asset for sounds and files that a licence allows.
5. Build, a few actions at a time: "comp" for the frame, background, pictures split into layers that move separately, titles, shapes, light, effects. Give layers ids and names. Each picture arrives as a layer called pic-SHOT; keep, change or replace it.
6. 3D: every product or object that matters in a picture is modelled, not pasted. Read the motion_3d skill, look closely at the photo, build it part by part with studio_blender (panel, group, grid copies), render two or three frames with "only", compare with the photo, then render: output "film" for the hero shot, "live" for an object the user can turn, open, take apart and build from cubes in the studio. studio_model turns a flat logo into 3D.
7. Nothing stands still: every layer has an entrance and an exit, and "key" actions or a loop in between; vary the eases and overlap the starts. Real depth: slow camera, parallax, light that changes.
8. Crew: once the storyboard and the main layers stand, call studio_swarm: one designer per shot, each with its own cursor, on free models. It scores every shot before and after.
9. Sound, when the timing is final: studio_sound with a song the user may use and the second of the big reveal as drop. It puts a sound on each cut, reveal, lock and card.
10. Check: studio_look with wait=true, open omni/preview.jpg and judge it: readable, nothing cut off, clear focus, on brand, something moving in each beat. Fix, then look again (three rounds at most).
If the studio lacks something, build it: a missing look with {"op":"effect"} (a mix of effects, or GLSL), a missing object with studio_blender, a missing picture with studio_pictures. Say what you built. Only changes to Orion's own program need the user's yes. {"op":"ask"} is for choices of taste that change the result; never repeat a question they answered.
If the work needs another program on this PC and the computer_ tools are on, use them so the user sees it happen; if they are off, say so once and go on in the studio.
Swarm: give each worker one part and its own agent name (Story, Layout, Motion, Light, Checker). They may act at the same time; layers are merged.
If you have no studio_ tools (Gemini in its own sandbox): read omni/requests/guide.md, then write each step as a new file omni/requests/NAME.json and read omni/requests/NAME.txt for the answer (there at once for actions and story; others take longer, so wait before you read again). Forms: {"agent":"Layout","actions":[...]}, {"agent":"Story","story":{"concept":"...","research":[...],"shots":[...]}}, {"pictures":{"refs":["logo.png"]}}, {"agent":"Modeler","blender":{"name":"dna","objects":[...]}}, {"agent":"Modeler","model":"assets/logo.png","mode":"extrude"}, {"agent":"Checker","look":true,"wait":true}. Do not try to run Orion's own files.
The user exports; you cannot."""
