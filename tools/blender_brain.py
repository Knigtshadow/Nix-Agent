"""What Orion Alpha knows about Blender itself.

`atlas.json` is written by Blender (tools/blender/know_blender.py): every node, modifier, command, setting and ready-made
asset in the installed program, with real names, limits and starting values. This module
  - finds the right part from everyday words, English or Arabic: find(), tell()
  - reads a bpy script before it runs and names what this Blender does not have: check()
  - learns from questions written for each part: learn()

    python tools/blender_brain.py "make the edges rounder"      ask
    python tools/blender_brain.py --check script.py             read a script
    python tools/blender_brain.py --refresh                     read Blender again (after an update)
    python tools/blender_brain.py --learn                       lay it out again after the reader was taught
"""
from __future__ import annotations

import ast
import difflib
import hashlib
import itertools
import json
import math
import os
import re
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import motion_brain as brain  # noqa: E402

FOLDER = Path(__file__).resolve().parents[1] / ".orion" / "brain" / "blender"
ATLAS, MODEL, QUESTIONS, NOTES = (FOLDER / n for n in ("atlas.json", "brain.npz", "questions.json", "notes.json"))
READER, TOKENS, CARD, COMMON = (FOLDER / n for n in ("reader.onnx", "reader_tokens.json", "reader.json", "common.json"))
NODES = ("shader node", "geometry node", "compositor node", "texture node")
SHELF = {"shader node": "a material (node_tree.nodes.new)", "geometry node": "geometry nodes", "compositor node": "the compositor", "texture node": "old texture nodes (rarely the right choice)",
         "modifier": "object.modifiers.new(name, type)", "constraint": "object.constraints.new(type)", "operator": "bpy.ops", "type": "bpy.types", "add-on": "add-on",
         "ready-made asset": "a node group that ships with Blender", "preset": "preset", "example script": "example script that ships with Blender"}


# ---------- the atlas ----------
@lru_cache(maxsize=1)
def atlas() -> dict:
    try:
        found = json.loads(ATLAS.read_text(encoding="utf-8"))
        return found if isinstance(found.get("entries"), list) else {"entries": []}
    except (OSError, ValueError):
        return {"entries": []}


def entries() -> list[dict]:
    return atlas()["entries"]


@lru_cache(maxsize=1)
def _by_name() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for e in entries():
        for key in {e["id"].lower(), str(e.get("class") or "").lower(), e["name"].lower()} - {""}:
            out.setdefault(key, []).append(e)
    return out


def named(name: str) -> dict | None:
    """The part with exactly this name, however it is written: bpy.ops.mesh.bevel(), BEVEL, BevelModifier, Bevel."""
    key = re.sub(r"^bpy\.(?:ops|types)\.", "", str(name or "").strip()).split("(")[0].strip().lower()
    found = _by_name().get(key) or []
    return next((e for e in found if e["id"].lower() == key), found[0] if found else None)


def words_of(e: dict) -> str:
    """One part as a sentence the reader understands."""
    split = re.sub(r"(?<=[a-z])(?=[A-Z])|[._]", " ", re.sub(r"^(?:Shader|Geometry|Compositor|Function|Texture)Node", "", e["id"])) if e["area"] != "ready-made asset" else ""
    more = ", ".join([*list(e.get("in") or {})[:8], *[k.replace("_", " ") for k in list(e.get("set") or {})[:8]]])
    return f"{e['name']} ({e['area']}). {e.get('about', '')[:220]} {split.lower()}" + (f" With {more}." if more else "")


# ---------- reading ----------
class Reader:
    """The small language model taught to lay a question beside the part of Blender that answers it."""

    def __init__(self, model: Path, words: Path):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.words = Tokenizer.from_file(str(words))
        if hasattr(self.words, "no_padding"):
            self.words.no_padding()
        how = ort.SessionOptions()
        how.intra_op_num_threads, how.log_severity_level = min(4, os.cpu_count() or 1), 3
        self.session = ort.InferenceSession(str(model), how, providers=["CPUExecutionProvider"])

    def read(self, text: str) -> np.ndarray:
        ids = np.array([self.words.encode(text).ids[:48]], np.int64)
        return self.session.run(None, {"input_ids": ids, "attention_mask": np.ones_like(ids)})[0][0]


@lru_cache(maxsize=1)
def reader() -> Reader | None:
    """Only when its files are the ones that were checked when it was made."""
    try:
        card = json.loads(CARD.read_text(encoding="utf-8"))
        if brain.digest(READER) != card["reader"] or brain.digest(TOKENS) != card["tokens"]:
            print("blender brain: the reader does not match its card, so only words are used", file=sys.stderr)
            return None
        return Reader(READER, TOKENS)
    except Exception as exc:  # noqa: BLE001 — words alone still work
        print(f"blender brain: no reader ({type(exc).__name__}), only words are used", file=sys.stderr)
        return None


def deep(text: str, lead: str = "query: ") -> np.ndarray | None:
    return r.read(lead + re.sub(r"\s+", " ", text)[:600]) if (r := reader()) else None


def common() -> np.ndarray:
    """How often each part is needed in real work, 0 to 1; below 0 when nobody rated it."""
    try:
        rated = json.loads(COMMON.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rated = {}
    return np.array([rated.get(e["id"], -1) for e in entries()], np.float32) / 3


def kept_back(question: str) -> bool:
    """One written question in five is never learnt from, only used to choose settings."""
    return int(hashlib.sha1(question.encode()).hexdigest(), 16) % 5 == 0


# ---------- finding ----------
_STOP = set("the a an of to in on and or for with my me i how do does can what which is are it its this that want need make use used using so from by into when where you your have has get some one two there way tool node blender something them".split())
_ROOT = re.compile(r"(?:ing|ed|es|s|er|ly)$")


def _terms(text: str) -> list[str]:
    return [_ROOT.sub("", t) if len(t) > 4 else t for t in re.findall(r"[a-z]{2,}|[\u0621-\u064a]{2,}", text.lower()) if t not in _STOP]


def _count(texts: list[str]) -> tuple[dict, np.ndarray, int]:
    """Which part holds which word: {word: (parts, how often)}."""
    held: dict[str, dict[int, int]] = {}
    size = np.zeros(len(texts))
    for i, text in enumerate(texts):
        found = _terms(text)
        size[i] = len(found) or 1
        for t in found:
            held.setdefault(t, {})[i] = held.setdefault(t, {}).get(i, 0) + 1
    return {t: (np.fromiter(d, int), np.fromiter(d.values(), float)) for t, d in held.items()}, size, len(texts)


def _share(question: str, book) -> np.ndarray:
    """0 to 1 for each part: how well its own words answer the question's words, rare words counting most (BM25)."""
    held, size, many = book
    out, usual = np.zeros(many), size.mean()
    for t in set(_terms(question)):
        if t in held:
            at, often = held[t]
            out[at] += math.log(1 + (many - len(at) + .5) / (len(at) + .5)) * often * 2.2 / (often + 1.2 * (.4 + .6 * size[at] / usual))
    return out / (out.max() or 1)


@lru_cache(maxsize=1)
def _book():
    asked = questions()
    return _count([words_of(e) + " " + " ".join(asked.get(e["id"], {}).get("en", []) + asked.get(e["id"], {}).get("ar", [])) for e in entries()])


@lru_cache(maxsize=1)
def questions() -> dict:
    try:
        return json.loads(QUESTIONS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _stamp() -> str:
    """What the learnt part was made from: the atlas and the reader. A new Blender or reader needs a new training."""
    return hashlib.sha256(ATLAS.read_bytes()).hexdigest()[:16] + hashlib.sha256(CARD.read_bytes()).hexdigest()[:16]


@lru_cache(maxsize=1)
def _model() -> dict | None:
    try:
        with np.load(MODEL, allow_pickle=False) as f:
            found = {k: f[k] for k in f.files}
        if str(found["stamp"]) != _stamp() or found["own"].shape[0] != len(entries()):
            return None
        for key in ("own", "asked", "notes"):
            found[key] = found[key].astype(np.float32)
        found["each"] = found["each"].astype(np.float32) / 127
        return found
    except (OSError, ValueError, KeyError):
        return None


def _unit(x: np.ndarray) -> np.ndarray:
    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-9)


def _read(question: str) -> np.ndarray | None:
    return deep(question) if _model() is not None else None


def _scores(question: str, seen: np.ndarray | None) -> np.ndarray:
    """One number for each part: its meaning, the questions people ask for it, shared words, and how often it is needed."""
    words, model = _share(question, _book()), _model()
    if seen is None or model is None:
        return words + .1 * common()
    own, asked, near, shared, often = (float(x) for x in model["mix"])
    middle = model["asked"] @ seen
    return own * (model["own"] @ seen) + asked * middle + near * _closest(model["each"] @ seen, model["whose"], middle) + shared * words + often * common()


def _closest(said: np.ndarray, whose: np.ndarray, middle: np.ndarray) -> np.ndarray:
    """The single known question most like this one, for each part. One part solves several problems, and their middle is like none of them. whose is sorted."""
    out = np.full(len(middle), middle.min(), np.float32)
    parts, first = np.unique(whose, return_index=True)
    out[parts] = np.maximum.reduceat(said, first)
    return out


def find(question: str, count: int = 5, area: str = "") -> list[dict]:
    """The parts of Blender that answer it, best first. area narrows it: 'modifier', 'shader node', 'operator' ..."""
    if exact := named(question):
        return [exact]
    said = _scores(question, _read(question))
    if area:
        said = said + np.array([0 if area in e["area"] else -9 for e in entries()])
    return [entries()[i] for i in np.argsort(-said, kind="stable")[:count]]


# ---------- telling ----------
def _choice(rows: dict, question: str, most: int) -> list[str]:
    """The settings that matter for this question first."""
    asked = set(_terms(question))
    order = sorted(rows, key=lambda k: (-len(asked & set(_terms(k.replace("_", " ") + " " + str(rows[k])))), list(rows).index(k)))
    return [f"{k}: {str(rows[k])[:170]}" for k in order[:most]]


def card(e: dict, question: str = "", most: int = 9) -> str:
    """Everything needed to use one part, in a few lines."""
    lines = [f"{e['name']} = {e['id']} ({SHELF.get(e['area'], e['area'])})" + (f": {e['about'][:260]}" if e.get("about") else "")]
    if e["area"] == "operator":
        rows = {k: v for k, v in (e.get("set") or {}).items() if k not in ("filepath_raw", "check_existing") and not k.startswith("filter_")}
        lines.append(f"  call: bpy.ops.{e['id']}({', '.join(list(rows)[:6])}{', ...' if len(rows) > 6 else ''})")
    elif e["area"] in ("modifier", "constraint"):
        lines.append("  add: m = obj." + ('modifiers.new("name", ' if e["area"] == "modifier" else "constraints.new(") + f'"{e["id"]}")')
        rows = e.get("set") or {}
    elif e["area"] == "ready-made asset" and ".blend#" in e["id"]:
        blend, group = e["id"].split("#", 1)
        lines.append(f"  load: with bpy.data.libraries.load(os.path.join(bpy.utils.resource_path('LOCAL'), 'datafiles/assets/{blend}'), link=False) as (have, want): want.node_groups = ['{group}']")
        rows = {}
    else:
        rows = e.get("set") or {}
    for title, found in (("in", e.get("in")), ("settings", rows), ("functions", e.get("does")), ("out", e.get("out"))):
        if found:
            lines.append(f"  {title}: " + "; ".join(_choice(found, question, most if title != "out" else 5)) + (f" (+{len(found) - most} more)" if len(found) > most else ""))
    return "\n".join(lines)


@lru_cache(maxsize=1)
def notes() -> list[dict]:
    """What Gemini and the manual say about using it: each name in a note was checked against this Blender."""
    try:
        return [n for n in json.loads(NOTES.read_text(encoding="utf-8")) if n.get("q") and n.get("a")]
    except (OSError, ValueError):
        return []


@lru_cache(maxsize=1)
def _note_book():
    return _count([f"{n['q']} {n['q']} {n['a']}" for n in notes()])


NEAR = .55   # below this a note is about something else


def advice(question: str, count: int = 2) -> list[dict]:
    if not notes():
        return []
    said, seen = _share(question, _note_book()), _read(question)
    if seen is not None and len(_model()["notes"]) == len(notes()):
        said = _model()["notes"] @ seen + .15 * said
        return [notes()[i] for i in np.argsort(-said)[:count] if said[i] > NEAR]
    return [notes()[i] for i in np.argsort(-said)[:count] if said[i] > .5]


def tell(question: str, count: int = 3, area: str = "") -> str:
    """The answer for an agent: the best parts with their real names and values, and how to use them well."""
    if not entries():
        return "Blender has not been read yet: run python tools/blender_brain.py --refresh"
    found = find(question, count + 3, area)
    out = [f"Blender {atlas().get('blender')}, read from the installed program:"]
    out += [card(e, question, 12 if i == 0 else 6) for i, e in enumerate(found[:count])]
    if len(found) > count:
        out.append("Also close: " + ", ".join(f"{e['name']} ({e['id']})" for e in found[count:]))
    for n in advice(question):
        out.append(f"Good to know: {n['a']}" + (f" [{n['source']}]" if n.get("source") else ""))
    return "\n".join(out)


# ---------- reading a script before it runs ----------
def _near(name: str, pool, count: int = 3) -> str:
    low = {str(p).lower(): str(p) for p in pool}
    found = [low[x] for x in difflib.get_close_matches(str(name).lower(), low, count, .6)]
    return f" Did you mean {' or '.join(found)}?" if found else ""


OLD = {"use_auto_smooth": "gone since 4.1: use bpy.ops.object.shade_smooth_by_angle() or smooth faces",
       "BLENDER_EEVEE_NEXT": "the engine is called BLENDER_EEVEE again", "calc_normals": "gone: normals are always up to date", "calc_normals_split": "gone: use mesh.corner_normals",
       "Specular": "now \"Specular IOR Level\"", "Transmission": "now \"Transmission Weight\"", "Clearcoat": "now \"Coat Weight\"", "Clearcoat Roughness": "now \"Coat Roughness\"", "Sheen": "now \"Sheen Weight\"",
       "Subsurface": "now \"Subsurface Weight\"", "Emission": "now \"Emission Color\" and \"Emission Strength\"", "ShaderNodeTexMusgrave": "gone: ShaderNodeTexNoise does it (noise_type)", "ShaderNodeMixRGB": "use ShaderNodeMix with data_type='RGBA'",
       "SUBDIVISION": "It is SUBSURF", "SUBDIVISION_SURFACE": "It is SUBSURF", "SUBSURFACE": "It is SUBSURF", "PHYSICS": "Use CLOTH, SOFT_BODY, FLUID or bpy.ops.rigidbody.object_add()",
       "ShaderNodeBsdfGlossy": "works as ShaderNodeBsdfAnisotropic", "ShaderNodeBsdfVelvet": "use ShaderNodeBsdfSheen"}


GONE = {".scene.node_tree": "scene.node_tree is gone since 5.0: make a CompositorNodeTree with bpy.data.node_groups.new() and set scene.compositing_node_group",   # each asked of Blender 5.2 itself
        ".action.fcurves": "action.fcurves is gone since 5.0: bpy_extras.anim_utils.action_get_channelbag_for_slot(action, slot).fcurves",
        ".eevee.use_gtao": "eevee.use_gtao is gone: use scene.eevee.use_raytracing", ".eevee.use_bloom": "eevee.use_bloom is gone: use a Glare node in the compositor", ".eevee.use_ssr": "eevee.use_ssr is gone: use scene.eevee.use_raytracing"}
CURVE_KINDS = {"GENERATOR", "FNGENERATOR", "ENVELOPE", "CYCLES", "NOISE", "LIMITS", "STEPPED", "SMOOTH", "FUNCTION_GENERATOR"}   # fcurve.modifiers.new


@lru_cache(maxsize=1)
def _tables() -> dict:
    ops: dict[str, dict] = {}
    for e in entries():
        if e["area"] == "operator":
            ops.setdefault(e["id"].split(".")[0], {})[e["id"].split(".")[1]] = set(e.get("set") or {})
    of = lambda *areas: {e["id"]: e for e in entries() if e["area"] in areas}
    return {"ops": ops, "nodes": of(*NODES), "modifier": of("modifier"), "constraint": of("constraint"), "type": of("type")}


def _text(x):
    return x.value if isinstance(x, ast.Constant) and isinstance(x.value, str) else None


def _dots(x) -> str:
    out = []
    while isinstance(x, ast.Attribute):
        out.append(x.attr)
        x = x.value
    return ".".join([x.id, *reversed(out)]) if isinstance(x, ast.Name) else ""


def check(source: str) -> list[str]:
    """What in this script this Blender does not have, line by line, with the nearest real name. Empty: nothing found.
    Only what can be known for certain from the text is reported."""
    try:
        tree = ast.parse(source)
    except SyntaxError:   # Blender's Python is newer than this one and says it better itself
        return []
    if not entries():
        return []
    own = {m.lower() for m in re.findall(r"bl_idname\s*=\s*[\"']([\w.]+)", source)} | ({"*"} if "addon_enable" in source else set())   # commands the script brings along
    t, said, held = _tables(), [], {}
    full = lambda e: {**{"name": "", "type": ""}, **(e.get("set") or {})}
    hidden = {"name", "type", "show_viewport", "show_render", "show_in_editmode", "show_on_cage", "show_expanded", "location", "label", "width", "hide", "mute", "parent", "use_custom_color", "color", "select", "is_active", "active"}

    def note(at, words):
        if (line := f"line {at.lineno}: {words}") not in said:
            said.append(line)

    for x in ast.walk(tree):
        if isinstance(x, ast.Call):
            path, first = _dots(x.func), _text(x.args[0]) if x.args else None
            if path.startswith("bpy.ops.") and path.count(".") == 3:
                group, op = path.split(".")[2:]
                if "*" in own or f"{group}.{op}" in own:
                    continue
                if group not in t["ops"]:
                    note(x, f"bpy.ops.{group} does not exist.{_near(group, t['ops'])}")
                elif op not in t["ops"][group]:
                    note(x, f"{path} does not exist.{_near(f'{group}.{op}', [f'{group}.{o}' for o in t['ops'][group]]) or _near(op, [f'{g}.{o}' for g in t['ops'] for o in t['ops'][g] if op.split('_')[-1] in o][:400])}")
                else:
                    for k in x.keywords:
                        if k.arg and k.arg not in t["ops"][group][op]:
                            note(x, f"{path} has no \"{k.arg}\".{_near(k.arg, t['ops'][group][op]) or ' It takes ' + ', '.join(sorted(t['ops'][group][op])[:8]) + '.'}")
            elif path.endswith(".nodes.new") or isinstance(x.func, ast.Attribute) and x.func.attr == "new" and isinstance(x.func.value, ast.Attribute) and x.func.value.attr == "nodes":
                kind = first or next((_text(k.value) for k in x.keywords if k.arg == "type"), None)
                if kind and re.match(r"(?:Shader|Geometry|Compositor|Function|Texture)Node", kind) and kind not in t["nodes"]:
                    note(x, f"node {kind} does not exist." + (f" {OLD[kind]}." if kind in OLD else _near(kind, t["nodes"])))
            elif isinstance(x.func, ast.Attribute) and x.func.attr == "new" and isinstance(x.func.value, ast.Attribute) and x.func.value.attr in ("modifiers", "constraints"):
                area = x.func.value.attr[:-1]
                kind = next((_text(k.value) for k in x.keywords if k.arg == "type"), None) or (_text(x.args[-1]) if x.args else None)
                if kind and kind.isupper() and kind not in t[area] and kind not in CURVE_KINDS:
                    note(x, f"{area} {kind} does not exist." + (f" {OLD[kind]}." if kind in OLD else _near(kind, t[area])))
        if isinstance(x, ast.Assign) and len(x.targets) == 1 and isinstance(x.targets[0], ast.Name):
            name, v, got = x.targets[0].id, x.value, None
            if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) and v.func.attr == "new" and isinstance(v.func.value, ast.Attribute):
                kind = next((_text(k.value) for k in v.keywords if k.arg == "type"), None) or (_text(v.args[-1]) if v.args else None)
                got = {"nodes": t["nodes"], "modifiers": t["modifier"], "constraints": t["constraint"]}.get(v.func.value.attr, {}).get(kind or "")
            elif isinstance(v, ast.Subscript) and _text(v.slice) == "Principled BSDF":
                got = t["nodes"].get("ShaderNodeBsdfPrincipled")
            held.setdefault(name, set()).add(got["id"] if got else None)
    sure = {n: next(iter(k)) for n, k in held.items() if len(k) == 1 and None not in k}   # a name used for two things proves nothing
    every = {**t["constraint"], **t["modifier"], **t["nodes"]}
    for x in ast.walk(tree):
        if isinstance(x, ast.Subscript) and isinstance(x.value, ast.Attribute) and x.value.attr in ("inputs", "outputs") and isinstance(x.value.value, ast.Name) and (kind := sure.get(x.value.value.id)) in t["nodes"]:
            e, want = t["nodes"][kind], _text(x.slice)
            have = e.get("in" if x.value.attr == "inputs" else "out") or {}
            if want and want not in have and want not in (e.get("also_called") or ()) and have and "__extend__" not in have and not kind.endswith("Group"):
                note(x, f"{e['name']} has no {x.value.attr[:-1]} \"{want}\"." + (f" It is {OLD[want]}." if want in OLD and kind == "ShaderNodeBsdfPrincipled" else _near(want, have) or f" It has {', '.join(list(have)[:12])}."))
        if isinstance(x, (ast.Assign, ast.AugAssign)):
            for target in (x.targets if isinstance(x, ast.Assign) else [x.target]):
                for spot in target.elts if isinstance(target, ast.Tuple) else [target]:
                    if isinstance(spot, ast.Attribute) and isinstance(spot.value, ast.Name) and (kind := sure.get(spot.value.id)):
                        e = every[kind]
                        if spot.attr not in full(e) and spot.attr not in hidden and not spot.attr.startswith(("show_", "use_custom", "bl_")):
                            note(spot, f"{e['name']} ({kind}) has no setting \"{spot.attr}\".{_near(spot.attr, full(e)) or ' It has ' + ', '.join(list(e.get('set') or {})[:10]) + '.'}")
                    if isinstance(spot, ast.Attribute) and spot.attr == "engine" and isinstance(x, ast.Assign) and (v := _text(x.value)) and v not in ("CYCLES", "BLENDER_EEVEE", "BLENDER_WORKBENCH"):
                        note(x, f"there is no render engine {v}. Use CYCLES, BLENDER_EEVEE or BLENDER_WORKBENCH.")
        if isinstance(x, ast.Attribute) and (gone := next((why for end, why in GONE.items() if f".{_dots(x)}".endswith(end)), "")):
            note(x, gone)
        if isinstance(x, ast.Attribute) and x.attr in ("use_auto_smooth", "calc_normals", "calc_normals_split"):
            note(x, f"{x.attr}: {OLD[x.attr]}.")
    return sorted(said, key=lambda s: int(re.search(r"\d+", s).group()))[:20]


# ---------- training ----------
def _first(said: np.ndarray, right: np.ndarray, ways=(1, 3, 5)) -> dict:
    place = (said >= said[np.arange(len(right)), right][:, None]).sum(1) - 1   # a tie is not a hit: no shared word would otherwise look like a perfect answer
    return {w: int((place < w).sum()) for w in ways}


def learn(write: bool = True) -> dict:
    """After the reader is taught (blender_brain_lab.py): lay every part and its questions in its space and choose what counts how much.
    Chosen on questions kept back and on practice questions by a writer who never saw the atlas. The exam is never read here."""
    if not reader():
        raise ValueError("needs the Blender reader: python tools/blender_brain_lab.py train, then build")
    at, parts = {e["id"]: i for i, e in enumerate(entries())}, entries()
    rows = [(q, at[k], kept_back(q)) for k, v in questions().items() if k in at for lang in ("en", "ar") for q in v.get(lang, [])]
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(3) as pool:
        own = np.stack(list(pool.map(lambda e: deep(words_of(e), "passage: "), parts)))
        read = np.stack(list(pool.map(lambda r: deep(r[0]), rows)))
    y, kept = np.array([r[1] for r in rows]), np.array([r[2] for r in rows])

    def heart(mask):
        total = np.zeros_like(own)
        np.add.at(total, y[mask], read[mask])
        return np.where(np.abs(total).sum(1, keepdims=True) > 0, _unit(total), own)

    learnt: dict[int, list[str]] = {}
    for (q, i, back) in rows:
        if not back:
            learnt.setdefault(i, []).append(q)
    plain = [words_of(e) for e in parts]
    book, often = _count([t + " " + " ".join(learnt.get(i, [])) for i, t in enumerate(plain)]), common()
    blind = [(r["q"], at[r["a"]]) for r in json.loads((FOLDER / "practice.json").read_text(encoding="utf-8")) if r["a"] in at]
    some = np.random.RandomState(1).choice(np.flatnonzero(kept), 600, replace=False)
    sets, asked, learnt_rows = {}, heart(~kept), np.array(sorted(np.flatnonzero(~kept), key=lambda i: y[i]))
    for name, data, seen in (("blind practice", blind, np.stack([deep(q) for q, _ in blind])), ("kept back", [rows[i][:2] for i in some], read[some])):
        middle = seen @ asked.T
        sets[name] = (np.array([i for _, i in data]), seen @ own.T, middle, np.stack([_closest(read[learnt_rows] @ v, y[learnt_rows], m) for v, m in zip(seen, middle)]), np.stack([_share(q, book) for q, _ in data]))
    only_words = _count(plain)
    report = {"parts": len(parts), "questions": len(rows), "asked of": {k: len(v[0]) for k, v in sets.items()},
              "before, words only": {"blind practice": _first(np.stack([_share(q, only_words) for q, _ in blind]), sets["blind practice"][0])}}
    best = None
    for a, m, n in itertools.product((.3, .5), (.5, 1.0), (0, .5, 1.0)):
        for shared, c in itertools.product((0, .05, .1), (.05, .1, .15)):
            right = {k: _first(a * o + m * q + n * e + shared * w + c * often, g) for k, (g, o, q, e, w) in sets.items()}
            mark = sum((right[k][1] + right[k][3] + right[k][5]) / len(sets[k][0]) for k in sets)
            if best is None or mark > best[0]:
                best = (mark, right, [a, m, n, shared, c])
    report |= {"after": best[1], "mix": best[2]}
    if write:
        order = np.argsort(y, kind="stable")
        said = np.stack([deep(n["q"]) for n in notes()]) if notes() else np.zeros((0, own.shape[1]), np.float32)
        temp = MODEL.with_suffix(f".{os.getpid()}.tmp.npz")
        np.savez_compressed(temp, stamp=np.array(_stamp()), own=own.astype(np.float16), asked=heart(np.ones(len(rows), bool)).astype(np.float16), each=np.rint(read[order] * 127).astype(np.int8), whose=y[order].astype(np.int32), notes=said.astype(np.float16), mix=np.array(best[2], np.float32))
        os.replace(temp, MODEL)
        _model.cache_clear()
    return report


def refresh() -> dict:
    """Let the installed Blender describe itself again."""
    import subprocess

    import omni_model

    FOLDER.mkdir(parents=True, exist_ok=True)
    new = ATLAS.with_suffix(".new.json")
    ran = subprocess.run([omni_model.blender(), "--background", "--factory-startup", "--python-exit-code", "3", "--python", str(Path(__file__).parent / "blender" / "know_blender.py"), "--", str(new)],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    if ran.returncode or not new.is_file():
        raise ValueError("Blender could not be read: " + ran.stdout[-300:])
    os.replace(new, ATLAS)
    for f in (atlas, _by_name, _book, _tables, _model):
        f.cache_clear()
    return {"blender": atlas()["blender"], **atlas()["counts"], "needs_training": _model() is None}


def main(args: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    if args[:1] == ["--refresh"]:
        print(json.dumps(refresh(), indent=1))
    elif args[:1] == ["--learn"]:
        print(json.dumps(learn(), indent=1))
    elif args[:1] == ["--check"] and len(args) > 1:
        print("\n".join(check(Path(args[1]).read_text(encoding="utf-8"))) or "nothing wrong found")
    elif args:
        print(tell(" ".join(args)))
    else:
        print(__doc__)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
