"""Orion Alpha, Orion's video brain: a small model that reads a message (Arabic or English), tells what job and what kind of video it is,
chooses the style, type animation, palette, pace, depth and sound, then hands the agent the matching knowledge from .orion/brain/motion/.

Two readers vote. The light one (model.npz, NumPy) learns the user's corrections in seconds. The deep one (reader.onnx) is a small
multilingual language model taught by tools/motion_brain_lab.py and made smaller by quantizing; without onnxruntime, or if its file
was changed by anyone, the light one works alone.

    python tools/motion_brain.py advise "a 15 second promo for our new coffee"
    python tools/motion_brain.py find "cloth reveal"            look something up
    python tools/motion_brain.py train                          train again from the briefs and the saved corrections
    python tools/motion_brain.py test                           score it on briefs it has never seen
    python tools/motion_brain.py learn STYLE "the brief"        remember that this brief should get this style

Training the light reader needs PyTorch. Nothing here uses the network. It chooses and explains; it does not draw.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
import zipfile
import zlib
from pathlib import Path

import numpy as np

try:
    import motion_brain_schema as schema
except ImportError:  # imported as tools.motion_brain
    from tools import motion_brain_schema as schema

MODEL = schema.FOLDER / "model.npz"
LEARNED = Path(os.environ.get("ORION_MOTION_LEARNED") or schema.ROOT / "data" / "motion_brain" / "learned.jsonl")
READER, READER_TOKENS, MANIFEST = (schema.FOLDER / n for n in ("reader.onnx", "reader_tokens.json", "manifest.json"))
TRAINING = ("briefs_a", "briefs_b", "briefs_c", "briefs_d", "briefs_e", "briefs_f", "briefs_g")
TESTS = ("briefs_test", "briefs_test2")
MEANINGS = LEARNED.with_name("meanings.npz")
WIDE, HIDDEN, SEEDS = 1 << 15, 96, 3
LONGEST = 4000      # characters of a message that are read
PROMPT = "query: "  # how the base language model was taught to be asked
HEADS = {"style": tuple(schema.STYLES), "recipe": tuple(schema.RECIPES), "palette": schema.PALETTES, "pace": schema.PACES,
         "depth": schema.DEPTHS, "sound": schema.SOUNDS, "kind": tuple(schema.KINDS), "job": tuple(schema.JOBS),
         "area": tuple(schema.AREAS)}
SURE = .45          # below this the agent is told to offer choices instead of deciding
RETRAIN_AFTER = 5   # corrections
_ARABIC = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ئ": "ي", "ؤ": "و", "ة": "ه", "ـ": None})
_TOKEN = re.compile(r"[a-z0-9\u0621-\u064a]+")
_PREFIX = re.compile(r"^(?:وال|بال|كال|فال|لل|ال)(?=.{3})")
_lock, _reader_lock = threading.Lock(), threading.Lock()
_loaded: tuple[float, dict] | None = None


# ---------- reading a brief ----------
def tidy(text: str) -> str:
    """One line of plain text, cut to a safe length, without control or hidden direction signs."""
    text = "".join(c if unicodedata.category(c) not in ("Cc", "Cf") else " " for c in str(text)[:LONGEST])
    return re.sub(r"\s+", " ", text).strip()


def tokens(text: str) -> list[str]:
    text = "".join(c for c in unicodedata.normalize("NFKD", str(text).lower().translate(_ARABIC)) if not unicodedata.combining(c))
    return [_PREFIX.sub("", w) for w in _TOKEN.findall(text.translate(_ARABIC))]


_ideas: tuple[Path, dict[str, list[str]]] | None = None


def _concepts() -> dict[str, list[str]]:
    """{idea: [word starts]} in both languages, spelled the way tokens() spells them."""
    global _ideas
    if _ideas is None or _ideas[0] != schema.FOLDER:
        try:
            found = schema.load("concepts")["concepts"]
            _ideas = (schema.FOLDER, {k: [w for x in v["en"] + v["ar"] for w in tokens(x)] for k, v in found.items()})
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            _ideas = (schema.FOLDER, {})
    return _ideas[1]


def ideas(words: list[str]) -> set[str]:
    """So a perfume and an عطر are the same idea. Short words must match whole, longer ones may have endings."""
    return {name for name, starts in _concepts().items() if any(w == s or len(s) >= 4 and w.startswith(s) for w in words for s in starts)}


def features(text: str) -> dict[int, float]:
    """Hashed words, word pairs and word parts; the parts let it read typos, endings and words it has not met."""
    words, found = tokens(text), {}

    def add(kind: str, piece: str, weight: float):
        at = zlib.crc32(f"{kind}:{piece}".encode()) % WIDE
        found[at] = found.get(at, 0) + weight

    for a, b in zip(words, words[1:]):
        add("2", f"{a} {b}", .7)
    for idea in ideas(words):
        add("i", idea, 15)
    for word in words:
        add("1", word, 1)
        edged = f"<{word}>"
        for n in (3, 4, 5):
            for i in range(len(edged) - n + 1):
                add("c", edged[i:i + n], .1)
    return found


def vector(text: str, rare: np.ndarray) -> np.ndarray:
    out = np.zeros(WIDE, np.float32)
    for at, count in features(text).items():
        out[at] = np.sqrt(count) * rare[at]
    size = float(np.linalg.norm(out))
    return out / size if size else out


# ---------- using it ----------
def _model() -> dict | None:
    global _loaded
    try:
        stamp = MODEL.stat().st_mtime
    except OSError:
        return None
    with _lock:
        if _loaded is None or _loaded[0] != stamp:
            try:
                if (want := manifest().get(MODEL.name)) and want != digest(MODEL):
                    print("motion brain: the light reader does not match its manifest, so it is not used", file=sys.stderr)
                    return None
                with np.load(MODEL, allow_pickle=False) as data:
                    found = {k: data[k].astype(np.float32) for k in data.files}
            except (OSError, ValueError, EOFError, zipfile.BadZipFile):
                return None
            if not fits(found):   # made for other labels, or damaged
                return None
            _loaded = (stamp, found)
        return _loaded[1]


def fits(model: dict) -> bool:
    try:
        return model["rare"].shape == (WIDE,) and all(
            model[f"{h}{s}"].shape == (HIDDEN, len(labels)) and np.isfinite(model[f"{h}{s}"]).all()
            for h, labels in HEADS.items() for s in range(int(model["seeds"])))
    except (KeyError, ValueError, TypeError):
        return False


# ---------- the deep reader ----------
_reader: tuple | None = None      # (session, tokenizer, manifest), or () when it may not be used


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def manifest() -> dict:
    try:
        found = json.loads(MANIFEST.read_text(encoding="utf-8"))
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def write_manifest(more: dict) -> None:
    temp = MANIFEST.with_suffix(".tmp")
    temp.write_text(json.dumps(manifest() | more, indent=1), encoding="utf-8")
    os.replace(temp, MANIFEST)


def reader() -> tuple:
    """The deep reader, once its files match the checksums written when it was made."""
    global _reader
    if _reader is None:
        with _reader_lock:
            if _reader is None:
                _reader = _open_reader()
    return _reader


def _open_reader() -> tuple:
    if os.environ.get("ORION_MOTION_READER") == "0" or not READER.is_file():
        return ()
    try:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        card = manifest()
        if card.get("heads") != {h: len(x) for h, x in HEADS.items()} or any(digest(p) != card.get(p.name) for p in (READER, READER_TOKENS)):
            print("motion brain: the deep reader does not match its manifest, so it is not used", file=sys.stderr)
            return ()
        words = Tokenizer.from_file(str(READER_TOKENS))
        if hasattr(words, "no_padding"):
            words.no_padding()
        words.enable_truncation(128)
        how = ort.SessionOptions()
        how.intra_op_num_threads = min(4, os.cpu_count() or 1)
        how.log_severity_level = 3
        return ort.InferenceSession(str(READER), how, providers=["CPUExecutionProvider"]), words, card
    except Exception as exc:  # noqa: BLE001 - the light reader is enough to go on
        print(f"motion brain: the deep reader cannot start: {exc}", file=sys.stderr)
        return ()


def deep(text: str) -> tuple[np.ndarray, dict[str, np.ndarray]] | None:
    """(meaning of the text as 384 numbers, {head: chances}), or None without the deep reader."""
    ready, text = reader(), tidy(text)
    if not ready or not text:
        return None
    session, words, card = ready
    ids = np.array([words.encode(PROMPT + text).ids], np.int64)
    meaning, said = session.run(None, {"input_ids": ids, "attention_mask": np.ones_like(ids)})
    if not np.isfinite(said).all():
        return None
    out, at = {}, 0
    for head, labels in HEADS.items():
        out[head] = _soft(said[0, at:at + len(labels)] * float(card.get("heat", 1)))
        at += len(labels)
    return meaning[0], out


def _soft(x: np.ndarray) -> np.ndarray:
    e = np.exp(x - x.max())
    return e / e.sum()


def light(text: str, model: dict | None = None) -> dict[str, np.ndarray]:
    model = model or _model()
    x = vector(tidy(text), model["rare"]) if model else np.zeros(1)
    if not x.any():
        return {}
    used = np.flatnonzero(x)   # a message touches a few hundred of the 32768 inputs
    hidden = [np.maximum(x[used] @ model[f"in{s}"][used] + model[f"inb{s}"], 0) for s in range(int(model["seeds"]))]
    return {head: np.mean([_soft((h @ model[f"{head}{s}"] + model[f"{head}b{s}"]) * model["heat"]) for s, h in enumerate(hidden)], axis=0) for head in HEADS}


_remembered: tuple | None = None


def _memory() -> tuple[np.ndarray, list[dict]]:
    """What the user corrected, by meaning. Each correction counts from the next message on, before any training."""
    global _remembered
    try:
        stamp = LEARNED.stat().st_mtime_ns
    except OSError:
        return np.zeros((0, 1)), []
    if _remembered is None or _remembered[0] != (LEARNED, stamp):
        items = learned()[-500:]
        found = [(d[0], i) for i in items if (d := deep(i["text"]))]
        _remembered = ((LEARNED, stamp), np.stack([m for m, _ in found]) if found else np.zeros((0, 1)), [i for _, i in found])
    return _remembered[1], _remembered[2]


def mix(a: dict[str, np.ndarray], b: dict[str, np.ndarray], share: float) -> dict[str, np.ndarray]:
    """Both readers' opinions as one; share is how much the second counts."""
    if not a or not b:
        return a or b
    out = {h: np.exp((1 - share) * np.log(a[h] + 1e-6) + share * np.log(b[h] + 1e-6)) for h in HEADS}
    return {h: x / x.sum() for h, x in out.items()}


def predict(text: str, model: dict | None = None) -> dict[str, list[tuple[str, float]]]:
    """{head: [(label, chance), ...] best first}; empty when there is no model or nothing to read. Given a model, only that light one is asked."""
    chance = light(text, model)
    if model is None and (read := deep(text)):
        meaning, said = read
        card = manifest()
        chance = mix(chance, said, float(card.get("share", .7)))
        known, items = _memory()
        if items:
            near = known @ meaning
            at, low, high = int(near.argmax()), float(card.get("near", .8)), float(card.get("same", .97))
            trust = .95 * min(1.0, max(0.0, (float(near[at]) - low) / (high - low)))
            for head, labels in HEADS.items():
                if trust and items[at].get(head) in labels:
                    chance[head] = chance[head] * (1 - trust)
                    chance[head][labels.index(items[at][head])] += trust
    return {head: [(HEADS[head][i], float(x[i])) for i in np.argsort(-x)] for head, x in chance.items()}


def _part(name: str, key: str) -> list[dict]:
    try:
        return [x for x in schema.load(name).get(key) or [] if isinstance(x, dict)]
    except (OSError, ValueError, AttributeError):
        return []


def styles() -> dict[str, dict]:
    return {s["id"]: s for n in ("styles_a", "styles_b", "styles_c") for s in _part(n, "styles") if s.get("id")}


def kinds() -> dict[str, dict]:
    return {k["id"]: k for n in ("kinds_a", "kinds_b") for k in _part(n, "kinds") if k.get("id")}


def recipes() -> dict[str, dict]:
    return {r["id"]: r for r in _part("typography", "recipes") if r.get("id")}


def craft() -> list[dict]:
    return [{**c, "part": part} for part in ("three_d", "film", "transitions", "sound") for c in _part("craft", part)]


def topics() -> list[dict]:
    """The editor's and director's craft, basic to pro."""
    seen, out = set(), []
    for t in (t for n in schema.KNOW for t in _part(n, "topics")):
        if t.get("id") and t["id"] not in seen and t.get("area") in schema.AREAS:
            seen.add(t["id"])
            out.append({**t, "part": "topic"})
    return out


def _words_of(item: dict) -> str:
    return " ".join([str(item.get(k) or "") for k in ("id", "name", "name_ar", "summary", "when", "feel", "goal", "area", "level")] + [str(x) for k in ("how", "numbers") for x in (item.get(k) or [])[:2]]
                    + [str(x) for k in ("use_for", "best_for") for x in item.get(k) or []]).replace("_", " ")[:1500]


_meanings: dict[str, np.ndarray] = {}
_meanings_from = ""


def _load_meanings() -> None:
    """The knowledge's meanings as this reader sees them, kept on disk so only the first use ever has to work them out."""
    global _meanings_from
    made_by = str(manifest().get(READER.name) or "")
    if made_by == _meanings_from:
        return
    _meanings.clear()
    _meanings_from = made_by
    try:
        with np.load(MEANINGS, allow_pickle=False) as data:
            keys, table = data["keys"], data["table"]
            if str(data["reader"]) == made_by and table.ndim == 2 and len(keys) == len(table) and np.isfinite(table).all():
                _meanings.update(zip(map(str, keys), table.astype(np.float32)))
    except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile):
        pass


def _save_meanings() -> None:
    temp = MEANINGS.with_suffix(f".{os.getpid()}-{threading.get_ident()}.tmp.npz")
    try:
        MEANINGS.parent.mkdir(parents=True, exist_ok=True)
        np.savez(temp, reader=np.array(_meanings_from), keys=np.array(list(_meanings)), table=np.stack(list(_meanings.values())))
        os.replace(temp, MEANINGS)
    except OSError:
        temp.unlink(missing_ok=True)   # only slower without it


def _area_words(words: list[str]) -> set[str]:
    try:
        found = schema.load("area_words")["areas"]
    except (OSError, ValueError, KeyError, TypeError):
        return set()
    text = " " + " ".join(words) + " "
    return {a for a, terms in found.items() if a in schema.AREAS and any(" " + " ".join(tokens(t)) in text for t in terms)}


def _shared(query: str, items: list[dict]) -> list[float]:
    """0 to 1 for each item: how much of the question's own words its name and use hold, rare words counting most."""
    asked = {t for t in tokens(query) if len(t) > 2}
    have = [set(tokens(" ".join(str(x.get(k) or "") for k in ("id", "name", "name_ar", "when")).replace("_", " "))) for x in items]
    near = lambda a, b: a == b or min(len(a), len(b)) > 3 and (a.startswith(b) or b.startswith(a))   # pan stutters, a pan that stutters
    hits = {a: {i for i, words in enumerate(have) if any(near(a, w) for w in words)} for a in asked}
    weight = {a: np.log(len(items) / len(h)) for a, h in hits.items() if h}
    total = sum(weight.values()) or 1.0
    return [sum(w for a, w in weight.items() if i in hits[a]) / total for i in range(len(items))]


def nearest(query: str, items: list[dict], count: int, words: float = 0.0) -> list[dict]:
    """The items closest in meaning: by the deep reader when there is one, else by shared words. words: how much the question's exact words add."""
    asked = deep(query)
    if asked:
        _load_meanings()
        before = len(_meanings)

        def meaning(x: dict) -> np.ndarray | None:
            key = hashlib.sha256(_words_of(x).encode()).hexdigest()
            if key not in _meanings and (d := deep(_words_of(x))):
                _meanings[key] = d[0]
            return _meanings.get(key)
        area = dict(predict(query).get("area") or [])   # the trained area head, helped by an Arabic glossary: the topics are in English
        named = _area_words(tokens(query))
        if named and any(x.get("area") in named for x in items):   # the user named the field: stay inside it
            items = [x for x in items if x.get("area") in named or not x.get("area")]
        also = _shared(query, items) if words else [0.0] * len(items)
        ranked = sorted(((float(asked[0] @ m) + .2 * area.get(x.get("area"), 0) + words * also[i], i) for i, x in enumerate(items) if (m := meaning(x)) is not None),
                        key=lambda p: (-p[0], p[1]))
        if len(_meanings) > before:
            _save_meanings()
        return [items[i] for _, i in ranked[:count]]
    model = _model()
    rare = model["rare"] if model else np.ones(WIDE, np.float32)
    q = vector(query, rare)
    ranked = sorted(((float(q @ vector(_words_of(x), rare)), i) for i, x in enumerate(items)), key=lambda p: (-p[0], p[1]))
    return [items[i] for score, i in ranked[:count] if score > .02]


def _short(value, limit: int = 220) -> str:
    text = "; ".join(map(str, value)) if isinstance(value, list) else str(value or "")
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _recipe_line(r: dict) -> str:
    def tight(value) -> str:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    o = r.get("omni") or {}
    line = f"- {r['id']} ({r.get('feel', '')}): layer fields {tight({k: v for k, v in o.items() if k not in ('keys', 'fx')})}"
    if o.get("keys"):
        line += f"; key {tight(o['keys'])} (counted from the layer's start: add its start to each time)"
    if o.get("fx"):
        line += f"; fx {tight(o['fx'])}"
    return f"{line}. {_short(r.get('how'), 260)}" + ("" if r.get("arabic") == "no" else f" Arabic: by {r.get('arabic')}.")


JOB_HOW = {
    "create": "Make a new video. Settle the look and the shots before building.",
    "edit_footage": "Work on the user's own clips: look at all of them first, choose the best parts, cut on action or on the beat, clean the sound, then captions and colour. Keep the originals. Add graphics only if asked.",
    "animate_asset": "Keep the user's picture, logo or drawing exactly as it is and make it move: split it into layers, give depth or life to one main thing, hold the finished state at the end.",
    "restyle_copy": "Study the reference first: length, shots, timing, type and sound. Rebuild its structure as editable layers with the user's own words, pictures and music; do not reuse someone else's footage, logo or song.",
    "fix_change": "Change only what was asked. Look at the video as it is now, change the named thing, compare before and after, and leave style, timing and everything else alone.",
    "export_convert": "No new design. Ask for or read the target platform, then set frame size, rate, length and loudness; reframe the main subject when the shape changes, and check the file plays.",
    "ask_question": "Answer the question first, in plain words, with one recommendation. Build nothing until the user says so.",
}
LOOKS_NEEDED = ("create", "animate_asset", "restyle_copy")


def _kind_lines(k: dict) -> list[str]:
    plan = " | ".join(f"{x['beat']} {x['share']:.0%}: {_short(x['what'], 110)}" for x in k["structure"])
    return [f"Kind: {k['id']}, {k['name']}: {_short(k['goal'], 160)} Usual length {k['seconds'][0]:g}-{k['seconds'][1]:g} s, frame {' or '.join(k['frame'])}.",
            f"Structure: {plan}",
            f"Needs from the user: {_short(k['needs'])}. Ask only if it is not already clear, the first one first: {_short(k['ask'], 260)}",
            f"Build with: {'; '.join(r + ' (' + schema.ROUTES[r] + ')' for r in k['routes'][:2])}. {_short(k['route_note'])}",
            f"Captions: {_short(k['captions'], 140)} Sound: {_short(k['sound_note'], 140)} Avoid: {_short(k['pitfalls'], 200)}"]


# Orders about how the agent should work. Wishes about the video itself ("don't change the music") must not match.
_ORDER = re.compile(
    r"\b(?:do not|don'?t|without) (?:\w+ ){0,2}?(?:execut\w*|implement\w*|(?:chang|edit|touch|modify|writ|creat)\w* (?:\w+ )?files?|build\w* (?:anything|it|yet)|start\w* yet|us\w* (?:any )?tools?)"
    r"|\b(?:just|only) (?:tell me|answer|reply)\b|\b(?:tell me|mention|say) (?:what|which|that)? ?orion\b|\bplan only\b|\borion alpha\b"
    r"|\b(?:and )?(?:run|use|using|with|by|in|via|through) (?:\w+ ){0,3}?(?:sub-?agents?|computer use|orion (?:agent|coder))\b"
    r"|(?:متنفذش|ما تنفذش|لا تنفذ|متعملش حاجة|متغيرش (?:أي |اي )?(?:ملف|حاجة)|ما تغيرش (?:أي |اي )?ملف|لا تغير (?:أي |اي )?ملف|من غير تنفيذ|بدون تنفيذ|قولي بس|قول لي بس|بس قولي)",
    re.IGNORECASE)


# In one long sentence the user goes back from the agent to the video itself: "... with orion alpha as the brain, the video will be 4k"
_BACK = re.compile(
    r"\b(?:the|this|my|our) (?:video|reel|film|promo|advert|ad|clip|animation) (?:will|should|must|needs?|has to|have to|is|lasts?)\b"
    r"|(?:^|(?<=[\s،,]))و?(?:الفيديو|الريل|الفيلم|الإعلان|الاعلان|البرومو) (?:يكون|هيكون|سيكون|لازم|مدته|عايزه|بيحكي|يحكي)", re.IGNORECASE)
_TELL = re.compile(r"(?:just|only|tell|mention|say|plan)\b|قول|بس قول", re.IGNORECASE)   # what follows is the question, not the video


def _without_orders(part: str) -> str:
    m = _ORDER.search(part)
    if not m:
        return part.strip()
    back = None if _TELL.match(m.group(0)) else _BACK.search(part, m.end())
    return f"{part[:m.start()].rstrip(' ,،:;-')}{', ' + _without_orders(part[back.start():]) if back else ''}".lstrip(" ,")


def brief_only(text: str) -> str:
    """The message without orders about how the agent should work, each cut to the end of its sentence or to where the user speaks of the video again; all of it when nothing else is there."""
    parts = re.split(r"(?<=[.!?؟])\s+|\n+", str(text)[:LONGEST])
    return " ".join(p for p in map(_without_orders, parts) if p) or str(text)


# What the user says outright is not for the model to guess.
_SAYS_3D = re.compile(r"(?<!no )(?<!not )(?<!without )(?<!non-)(?<![\w.])3[- ]?d(?![\w.])|\bthree[- ]dimensional\b|(?<!بدون )(?<!مش )(?<!غير )(?:ثري ?دي|ثلاثي[ةه]? ال[أا]بعاد|٣ ?دي|3 ?دي)", re.IGNORECASE)
# looks that are drawn, filmed or laid out flat: after the 3D ones when the user asks for 3D, unless the brain is sure of them
NOT_3D = ("kinetic_type", "swiss_editorial", "saas_ui", "glassmorphism", "retro_vhs", "paper_collage", "hand_drawn", "flat_explainer", "data_infographic", "listicle_cards",
          "documentary_news", "gradient_aura", "eye_guide_flow", "anime_cel", "pixel_8bit", "comic_halftone", "watercolor_ink", "mixed_media_live", "ugc_lofi", "clean_corporate",
          "photo_parallax", "op_art_pattern", "cinematic_live_action")
_STORY = re.compile(r"\bstor(?:y|ies|ytell\w*)\b|\b(?:brand|short) films?\b|\bcinematic\b|قص[ةه]|حكاي[ةه]|[يبت]حكي|سينمائي|فيلم", re.IGNORECASE)
# what a story in pictures needs, one each: three topics on the same thing leave the rest to chance
DIRECTING = (("storytelling",), ("filmmaking_camera", "three_d_film"), ("lighting", "three_d_motion"))
_SAYS_4K = re.compile(r"\b4 ?k\b|\buhd\b|\b2160p?\b|\b3840\b|فور ?كي|٤ ?[كk]|4 ?كي", re.IGNORECASE)


_COLOURS = re.compile(
    r"\b(?:black|white|gold(?:en)?|silver|bronze|copper|navy|teal|turquoise|aqua|cyan|blue|indigo|violet|purple|magenta|pink|crimson|maroon|red|orange|amber|yellow|"
    r"cream|ivory|beige|brown|olive|lime|emerald|mint|sage|green|charcoal|graphite|gr[ae]y|burgundy|coral|peach|lavender|champagne|sand|taupe|rust|khaki)\b"
    r"|(?<![\u0621-\u064a])(?:وال|بال|ال|و|ب)?(?:أسود|اسود|أبيض|ابيض|ذهبي|دهبي|فضي|نحاسي|كحلي|تركواز|أزرق|ازرق|بنفسجي|موف|وردي|بمبي|أحمر|احمر|برتقالي|أصفر|اصفر|كريمي|بيج|بني|زيتي|أخضر|اخضر|رمادي|عنابي)(?![\u0621-\u064a])",
    re.IGNORECASE)
_COLOUR_TALK = re.compile(r"\b(?:colou?rs?|palette)\b|ألوان|الوان|لون|باليت", re.IGNORECASE)
_BRAND_FILES = re.compile(r"\b(?:brand|logo|identity|guidelines?)\b|براند|لوجو|شعار|هوية|العلامة", re.IGNORECASE)


def _light(colour: str) -> float:
    """Relative luminance, as WCAG counts it."""
    c = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return sum(w * (x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4) for w, x in zip((.2126, .7152, .0722), c))


def _own_colours(text: str) -> str:
    """The user's colours with the part each can play, or ''. They win over the style's palette, so that one is then not shown at all."""
    given = [c if len(c) == 7 else "#" + "".join(x * 2 for x in c[1:]) for c in re.findall(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})(?![0-9a-zA-Z])", text)]
    given = list(dict.fromkeys(c.upper() for c in given))[:8]
    if given:
        ranked = sorted(given, key=_light)
        dark, pale = ranked[0], ranked[-1]
        ground = f"background {dark}" if _light(dark) < .08 else "background: none of them is dark enough, so a near-black or white tinted with the main one"
        words = f"text {pale}" if _light(pale) > .5 and pale != dark else "text: none of them is light enough, so off-white on dark"
        rest = [c for c in given if not (c == dark and _light(dark) < .08) and not (c == pale and _light(pale) > .5)]
        if _light(dark) < .08 and _light(pale) > .5:
            words += f" ({(_light(pale) + .05) / (_light(dark) + .05):.0f}:1)"
        return (f"Colour: the user's own, and only these: {', '.join(given)}. On a dark look: {ground}; {words}; "
                f"{'accents and coloured light ' + ', '.join(rest) if rest else 'no accent of theirs, so use light and shadow instead of a new colour'}. Tints and shades of them are fine, other hues are not.")
    # "our colours are black and sand", or two colours joined: "gold on black", "ذهبي على أسود"
    for part in re.split(r"(?<=[.!?؟;؛])\s+|\n+", text):
        found = list(_COLOURS.finditer(part))
        joined = any(re.fullmatch(r"\s*(?:on|and|&|\+|/|,|with|على|و|مع|،)?\s*", part[a.end():b.start()], re.IGNORECASE) for a, b in zip(found, found[1:]))
        if found and (joined or _COLOUR_TALK.search(part)):
            words = part[max(0, found[0].start() - 40):found[-1].end() + 40].strip()
            return f'Colour: the user said "{words}". Build only from those colours and take the exact values from the brand files or logo; tints and shades are fine, other hues are not.'
    return ""


_SECONDS = re.compile(r"(?<!first )(?<!last )(?<!every )(?<!أول )(?<!اول )(?<!آخر )(?<!اخر )(?<![\d.])(\d{1,3})[ -]?(?:(s|secs?|seconds?|ثاني[ةه]|ثواني|ثوان)|(m|mins?|minutes?|دقيق[ةه]|دقايق|دقائق))(?![a-z\u0621-\u064a])", re.IGNORECASE)


def _own_length(text: str) -> float:
    """The seconds the user asked for, 0 when not said."""
    return max((float(m[1]) * (60 if m[3] else 1) for m in _SECONDS.finditer(text)), default=0)


_SIZE = re.compile(r"(?<!\d)(\d{3,4})\s*[x×*]\s*(\d{3,4})(?!\d)")
_SHAPES = ((re.compile(r"\b9\s*[:x]\s*16\b|\bvertical\b|\bupright\b|\bportrait (?:video|format|frame)\b|(?<![\u0621-\u064a])(?:رأسي|راسي|طولي|بالطول)", re.IGNORECASE), 1080, 1920),
           (re.compile(r"\b16\s*[:x]\s*9\b|\blandscape (?:video|format|frame)\b|\bhorizontal\b|\bwidescreen\b|(?<![\u0621-\u064a])(?:عرضي|أفقي|افقي|بالعرض)", re.IGNORECASE), 1920, 1080),
           (re.compile(r"\b1\s*:\s*1\b|\bsquare (?:video|format|frame)\b|(?<![\u0621-\u064a])مربع", re.IGNORECASE), 1080, 1080), (re.compile(r"\b4\s*:\s*5\b"), 1080, 1350))


def _own_frame(text: str, still: str = "") -> str:
    """The frame the user asked for, to be set before anything is drawn in the wrong shape."""
    big = 2 if _SAYS_4K.search(text) else 1
    size = _SIZE.search(text)
    wide, high = map(int, size.groups()) if size else next(((w * big, h * big) for words, w, h in _SHAPES if words.search(text)), (0, 0))
    if still:
        return f" The user's size is {wide}x{high}: make it exactly that." if wide else ""
    if not wide:
        return " The user wants 4K: 2160x3840 upright or 3840x2160 wide, and every pixel size here times 2." if big == 2 else ""
    times = min(wide, high) / 1080
    return (f" The user's frame is {wide}x{high}: give it to studio_story as width and height before any picture or 3D is made"
            + (f"; every pixel size here times {times:.3g}." if abs(times - 1) > .05 else "."))




_MADE = re.compile(r"\b(?:promos?|reels?|teasers?)\b|(?<![\u0621-\u064a])و?(?:ال)?(?:برومو|ريلز?|تيزر)(?![\u0621-\u064a])", re.IGNORECASE)


def _plainly_video(text: str) -> bool:
    """A short "برومو 9:16 للبراند" is about a video whatever the readers say, unless it also talks of code."""
    import unified_brain_router as router

    return bool(_MADE.search(text)) and not router.CODE.search(router._plain(text))


# looks that are only movement: after the others for a design that stands still
MOVING_LOOKS = ("logo_reveal", "kinetic_type", "eye_guide_flow", "ugc_lofi", "mixed_media_live", "documentary_news", "stop_motion", "cinematic_trailer", "cinematic_live_action")
MARK_LOOKS = ("swiss_editorial", "luxury_minimal", "flat_explainer", "hand_drawn", "arabic_calligraphic", "product_hero_3d", "soft_clay_3d", "y2k_chrome", "op_art_pattern",
              "gradient_aura", "neon_cyber", "cartoon_character", "pixel_8bit", "low_poly", "glassmorphism", "clean_corporate")   # what a logo or card can be drawn in
STILL_CRAFT = ("type_hierarchy", "type_kerning_tracking", "type_leading_line_length", "type_font_pairing", "type_contrast_legibility", "type_arabic_sizing_pairing")


def _still(text: str) -> str:
    import alpha_design

    return alpha_design.asked(text)


def _look_lines(text: str, style: str, kind: str) -> list[str]:
    """More lines on material, light and render from tools/alpha_look.py. Without that file, or with a broken one, the advice stays as it is."""
    try:
        import alpha_look

        return [str(x) for x in alpha_look.look_lines(text, style, kind)]
    except Exception:  # noqa: BLE001
        return []


CHARACTER_LOOKS = ("soft_clay_3d", "cartoon_character", "stop_motion")
_CHARACTER = re.compile(r"\b(?:characters?|mascots?|cute|clay|cartoons?|kids?|children|toys?|playful|claymation|stop[- ]?motion|handmade|puppets?|funny)\b|شخصي|كرتون|اطفال|أطفال|لعب|لطيف|صلصال|مضحك", re.I)


def _blueprint(still: str, shots: int, sound: str) -> str:
    """The agent's whole path in order, so it knows from the first step how the work ends."""
    if still:
        steps = ("read the user's files, the brand ones first, and write the one thing a viewer must take away",
                 "set the exact size, the words, and one grid; when the brief is open, show two or three directions in a line each",
                 "make the picture or shape that carries it, with no text or logo inside a generated picture; for a 3D look split it into layers and rebuild the main ones as real 3D with PBR materials",
                 "place the real logo file and real, editable text",
                 "look at the result at full size and small, compare it with this plan, correct the weakest thing",
                 "export the size asked for, and keep the editable file")
    else:
        steps = ("read the user's files, the brand ones first, and write the one sentence this film must leave behind",
                 f"settle the frame, the words on screen and about {shots} shots, each with one job; when the brief is open, show that plan first",
                 "make the pictures with no text or logo inside them; each one is a guide only: split it into layers and rebuild the main ones as real 3D with PBR materials (flat layers only when the user wants a flat look)",
                 "animate one clear move in each shot, with the real logo file and titles as real text",
                 f"add the sound ({sound}) and put the cuts on it",
                 "look at a frame of every shot, compare it with this plan, correct the weakest one",
                 "export, then check the file's size, length and loudness")
    return "Blueprint, the whole path in order: " + "; ".join(f"({i}) {s}" for i, s in enumerate(steps, 1)) + "."


def advise(text: str) -> str:
    """The direction for one message, short enough to sit in a prompt. '' when the brain has nothing to say."""
    text = brief_only(text)
    chosen, known = predict(text), styles()
    if not chosen or not known:
        return ""
    (job, job_sure), (kind, kind_sure) = chosen["job"][0], chosen["kind"][0]
    still = _still(text)
    if job == "not_video" and job_sure >= SURE and not still and not _plainly_video(text):
        return ""
    if job_sure < SURE or job not in JOB_HOW:
        job = "create"
    finished = still if job in ("fix_change", "export_convert", "ask_question") else ""   # a change to a finished design is not a new one
    still = "" if finished else still
    job = "create" if still else job
    k = kinds().get(kind) if kind_sure >= SURE and not still else None
    head = ["## Orion Alpha: the starting plan",
            "Orion Alpha, Orion's own trained design brain, thought first: begin from this plan. The user's words, brand files and saved corrections always win over it.",
            f"Job: {job}. " + ("Make a still design. Settle the message, size and look before building." if still else JOB_HOW[job].replace("video", "design") if finished else JOB_HOW[job])]
    about = _kind_lines(k) if k else []
    directing = not still and job in LOOKS_NEEDED and bool(_SAYS_3D.search(text) or _STORY.search(text))
    everything = topics()
    chosen_topics = [t for areas in DIRECTING for t in nearest(text, [x for x in everything if x["area"] in areas], 1)] if directing else nearest(text, everything, 3)
    arabic = bool(re.search(r"[\u0600-\u06ff]", text))
    if still or finished:
        chosen_topics = nearest(text, [x for x in everything if x["id"] in STILL_CRAFT and (arabic or "arabic" not in x["id"])], 2) + ([] if (still or finished) not in ("picture", "poster", "thumbnail", "packaging") else nearest(text, [x for x in everything if x["area"] == "lighting"], 1))
    know = [f"Craft ({t['level']}), {t['name']}: {_short(t['how'], 420 if directing else 260)} Numbers: {_short(t['numbers'], 260 if directing else 160)}" for t in chosen_topics]
    if job not in LOOKS_NEEDED:
        return "\n".join(head + (about if job in ("edit_footage", "ask_question") else []) + know + ["More: studio_brain with find (any editing, colour, light, keyframe, 3D or film question, a kind of video, style, recipe, 3D, film, transition or sound idea)."])
    if still:
        import alpha_design

        frame, way = alpha_design.lines(still)
        about = [f"Design: {still}. Size: {frame} How: {way}"]
    elif not k:
        few = [n for n, _ in chosen["kind"][:3]]
        about = [f"Kind: not clear yet; possibly {', '.join(f'{n} ({schema.KINDS[n]})' for n in few)}."]
    ranked = [(name, chance) for name, chance in chosen["style"] if name in known]
    if _SAYS_3D.search(text):   # the user's word, so the first choice is a real 3D look
        chosen = {**chosen, "depth": [("full_3d", 1.0)]}
        ranked.sort(key=lambda x: x[0] in NOT_3D and x[1] < SURE)
    if not ranked:
        return ""
    if still:
        ranked.sort(key=lambda x: x[0] in MOVING_LOOKS or still in ("logo", "business_card", "brand_identity") and x[0] not in MARK_LOOKS)
    long = 0 if still else _own_length(text)
    import alpha_story

    told = [] if still or job not in ("create", "animate_asset") else alpha_story.events(text)
    if not still and not _CHARACTER.search(text):   # beans that fall are beans: a clay figure only when the user wants one
        ranked.sort(key=lambda x: x[0] in CHARACTER_LOOKS and (len(told) > 1 or x[1] < .7))
    ranked.sort(key=lambda x: -most if long > 2 * (most := known[x[0]]["seconds"][1]) else -10 ** 6)   # a look made for 5 seconds cannot carry 30
    best, sure = ranked[0]
    s, p, t, m = known[best], known[best]["palette"], known[best]["type"], known[best]["motion"]
    top = {head: chosen[head][0][0] for head in HEADS}
    others = ", ".join(f"{n} ({known[n]['summary'].rstrip('.')})" for n, _ in ranked[1:3])
    shots = max(2, round(2 * long / sum(s["shot_seconds"]))) if long else len(s["shots"])
    asked_for = ""
    if job == "create" and not still:
        import brief_questions

        asked_for = brief_questions.lines(text, long, bool(_own_frame(text, "")))
    out = [*head, *about, *([asked_for] if asked_for else []), _blueprint(still, shots, top["sound"]),
           f"Style: {best}, {s['name']}: {s['summary']}" + (f" (confidence {sure:.0%})" if sure >= SURE else ""),
           f"{'Also possible' if sure >= SURE else 'NOT SURE: the brief is open. Show the user these with one line each and let them pick before building: ' + best + ' or'}: {others}",
           f"Frame: {_short(s['layout'])}. Hero type about {t['hero_px']:g} px, support {t['support_px']:g} px on a 1080 wide frame; fill the frame, no small text in empty space."
           + _own_frame(text, still),
           f"Fonts: {_short(t['families'])}; Arabic: {_short(t['arabic_families'])}. {_short(t.get('note'), 140)}",
           _own_colours(text) or f"Colour ({'only if the brand files and logo really give none: read them first' if _BRAND_FILES.search(text) else 'only when the brand has none'}): background {p['background']}, text {p['text']}, accents {_short(p['accents'])}. {_short(p.get('note'), 140)}"
           + (f" The brief leans to {top['palette']}." if top["palette"] != p["mood"] else ""),
           *_look_lines(text.replace(alpha_story.brand(text) or "\0", " "), best, still or kind)]   # material, light and render look; "Ember & Oak" is a name, not wood
    if still:
        return "\n".join([*out, f"Depth: {top['depth']}.", *know, "More: studio_brain with find (type, colour, light, 3D or style questions). When the user corrects or picks another style, call studio_learn."])
    out += [f"Pace: {top['pace']}, shots {s['shot_seconds'][0]:g}-{s['shot_seconds'][1]:g} s, whole video {s['seconds'][0]:g}-{s['seconds'][1]:g} s. Ease: {_short(m['ease'], 140)}. Stagger {m['stagger_frames']:g} frames. Cuts: {_short(m['transitions'])}."
           + (f" The user wants {long:g} s: about {shots} shots, so repeat the middle ones with new content." if long > s["seconds"][1] or long > 1.3 * sum(x["seconds"] for x in s["shots"])
              else f" The user wants {long:g} s." if long else ""),
           f"Depth: {top['depth']}. Sound: {top['sound']}.",
           *(alpha_story.direct(text, long) if job in ("create", "animate_asset") else []),
           *([] if len(told) > 1 else ["The style's rhythm (its timing and kind of move; what is seen comes from the brief): " + " | ".join(f"{x['purpose']} {x['seconds']:g}s: {_short(x['what'], 130)}" for x in s["shots"])]),
           *([line] if (line := alpha_story.tools_line(text)) else [])]
    book = recipes()
    ranked_types = [r for r, _ in chosen["recipe"]]
    sure_type = chosen["recipe"][0][1] >= SURE   # an unsure guess is only used when nothing of the style's own fits

    def usable(names) -> list[str]:
        return [r for r in dict.fromkeys(names) if r in book and not (arabic and book[r].get("arabic") == "no")]

    wanted = (usable([*ranked_types[:1], *s["type_recipes"], *ranked_types[1:4]]) if sure_type else usable(s["type_recipes"]) or usable(ranked_types[:4]))[:3]
    if wanted:
        out += ["Type animation:", *(_recipe_line(book[r]) for r in wanted)]
    pool = [c for c in craft() if c["part"] != "three_d" or top["depth"] == "full_3d"]
    asked = f"{text} {s['name']} {s['summary']} {top['sound']}"
    parts = (("three_d",), ("film", "transitions"), ("sound",)) if directing else (("three_d", "film", "transitions", "sound"),)
    for c in [c for part in parts for c in nearest(asked, [x for x in pool if x["part"] in part], 3 // len(parts))]:
        out.append(f"Craft, {c['name']}: {_short(c['how'], 300)}")
    out += know
    out.append(f"Avoid: {_short(s['pitfalls'], 260)}")
    out.append("More: studio_brain with find (any editing, colour, light, keyframe, 3D or film question, a kind of video, style, recipe, 3D, film, transition or sound idea). When the user corrects or picks another style, call studio_learn.")
    return "\n".join(out)


def tips(text: str, count: int = 2) -> str:
    """The craft closest to one shot, in a line each: for helpers that cannot ask."""
    items = [*(t for t in topics() if t["area"] in ("lighting", "three_d_motion", "three_d_film", "filmmaking_camera", "keyframes_graphs", "typography_text", "effects_compositing")), *craft()]
    return "\n".join(f"- {x['name']}: {_short(x['how'], 300)}" + (f" Numbers: {_short(x['numbers'], 160)}" if x.get("numbers") else "") for x in nearest(text, items, count)) if text.strip() else ""


WORDS = .35   # in a short question the words themselves say much


def find(query: str, count: int = 4) -> str:
    items = [*topics(), *({**k, "part": "kind"} for k in kinds().values()), *({**s, "part": "style"} for s in styles().values()), *({**r, "part": "type"} for r in recipes().values()), *craft()]
    exact = [x for x in items if x["id"] == query.strip().lower().replace(" ", "_")]
    found = exact or nearest(query, items, count, WORDS)
    drop = {"sources"} if len(found) > 1 else set()
    return "\n\n".join(json.dumps({k: v for k, v in x.items() if k not in drop}, ensure_ascii=False) for x in found) or "Nothing in the motion brain matches that."


# ---------- learning ----------
def learned() -> list[dict]:
    try:
        rows = LEARNED.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for row in rows:
        try:
            item = json.loads(row)
        except ValueError:
            continue
        if isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"].strip():
            good = {h: item[h] for h, known in HEADS.items() if item.get(h) in known}   # the file may have been edited by hand
            if good:
                out.append({"text": tidy(item["text"])[:600], **good})
    return out


def holds_secret(text: str) -> bool:
    try:
        from security_fortress import spans
    except ImportError:
        from tools.security_fortress import spans
    return bool(spans(text))


def learn(text: str, style: str = "", **more) -> str:
    """Remember what the user really wanted for a brief: a style, a kind of video or a job. Counts at once; the light reader trains again after a few."""
    text = tidy(text or "")[:600]
    if holds_secret(text):
        raise ValueError("the brief seems to hold a password, key or card number; remember it without that")
    more = {k: v for k, v in more.items() if k in HEADS and v}
    for head, value in more.items():
        if value not in HEADS[head]:
            raise ValueError(f"{head} must be one of: {', '.join(HEADS[head])}")
    if style not in schema.STYLES and (style or not more):
        raise ValueError(f"style must be one of: {', '.join(schema.STYLES)}")
    if len(text) < 4:
        raise ValueError("give the user's brief as text")
    item = {"text": text, **({"style": style} if style else {}), "at": int(time.time()), **more}
    LEARNED.parent.mkdir(parents=True, exist_ok=True)
    with LEARNED.open("a", encoding="utf-8") as f:
        f.write(json.dumps(item, ensure_ascii=False) + "\n")
    count = len(learned())
    if count % RETRAIN_AFTER == 0 and os.environ.get("ORION_MOTION_TRAIN") != "0":
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "train"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         cwd=schema.ROOT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return f"Saved. That makes {count} corrections, so the model is training again in the background."
    return f"Saved, and used from now on. The model trains again after {RETRAIN_AFTER - count % RETRAIN_AFTER} more."


# ---------- training ----------
def examples() -> list[dict]:
    """The written briefs, the knowledge's own descriptions, and the user's corrections (which count three times)."""
    added, other = (schema.load(n).get("labels", {}) if (schema.FOLDER / f"{n}.json").is_file() else {} for n in ("labels", "second"))
    out, seen = [], set()
    exam = [set(tokens(b["text"])) for n in TESTS for b in _part(n, "briefs")]
    for b in (b for n in TRAINING for b in _part(n, "briefs")):
        words = set(tokens(b["text"]))
        if b["text"] not in seen and not any(len(words & e) >= .6 * len(words | e) for e in exam):   # no repeats, and nothing the exam asks
            seen.add(b["text"])
            row = {**{k: v for k, v in added.get(b["text"], {}).items() if v in HEADS.get(k, ())}, **b, "weight": 1.0}
            if view := other.get(b["text"]):   # the other teacher, asked blind: what they do not agree on is not taught
                row = {k: v for k, v in row.items() if k not in ("kind", "job") or view.get(k) == v}
                if view.get("style") in schema.STYLES:
                    row["second"] = view["style"]
            out.append(row)
    known = styles()
    for name, about in schema.STYLES.items():
        s = known.get(name)
        full = {"style": name, "weight": .6}
        if s:
            full |= {"palette": s["palette"]["mood"], "pace": s["pace"], "depth": s["depth"], "sound": s["sound"]}
            out += [{**full, "text": f"{s['name']} {s['summary']}"}, {**full, "text": s["name_ar"]}, *({**full, "text": u} for u in s["use_for"])]
        out.append({**full, "text": f"{name.replace('_', ' ')} {about}"})
    for r in recipes().values():
        out += [{"text": u, "recipe": r["id"], "weight": .4} for u in [r["name"], r["feel"], *r["best_for"]]]
    for t in topics():   # the knowledge itself is taught: what each area is about
        out += [{"text": x, "area": t["area"], "weight": .5} for x in (t["name"], t["when"], *t["pitfalls"][:2]) if isinstance(x, str) and len(x) > 6]
    for name, k in kinds().items():
        out += [{"text": t, "kind": name, "weight": .5} for t in (k["name"], k["name_ar"], k["summary"], f"{name.replace('_', ' ')} {schema.KINDS[name]}")]
    return out + [{**x, "weight": 3.0} for x in learned()]


def _targets(rows: list[dict]) -> dict[str, np.ndarray]:
    out = {}
    for head, labels in HEADS.items():
        y = np.zeros((len(rows), len(labels)), np.float32)   # an empty row means "unknown", and teaches that head nothing
        for i, row in enumerate(rows):
            if row.get(head) in labels:
                y[i, labels.index(row[head])] = 1
                also = [labels.index(a) for a in {*(row.get("also") or []), row.get("second")} if a in labels and a != row[head]] if head == "style" else []
                if also:
                    y[i] *= .7
                    y[i, also] = .3 / len(also)
        out[head] = y
    return out


def fit(rows: list[dict], seeds: int = SEEDS, rounds: int = 14) -> dict[str, np.ndarray]:
    import torch

    torch.set_num_threads(min(4, os.cpu_count() or 1))   # small sums: more threads only wait for each other

    seen = np.zeros(WIDE, np.float32)
    for row in rows:
        seen[list(features(row["text"]))] += 1
    rare = np.where(seen > 0, np.log((1 + len(rows)) / (1 + seen)) + 1, 0).astype(np.float32)
    used = np.flatnonzero(seen)   # inputs no example has teach nothing, so they are left out of the work
    x = torch.from_numpy(np.stack([vector(r["text"], rare)[used] for r in rows]))
    ys = {h: torch.from_numpy(y) for h, y in _targets(rows).items()}
    weight = torch.tensor([r["weight"] for r in rows])
    importance = {"style": 1.0, "recipe": .5, "kind": .6, "job": .6, "area": .5}
    out: dict[str, np.ndarray] = {"rare": rare, "seeds": np.array(seeds), "heat": np.array(1.0)}
    for seed in range(seeds):
        torch.manual_seed(seed)
        first = torch.nn.Linear(len(used), HIDDEN)
        heads = torch.nn.ModuleDict({h: torch.nn.Linear(HIDDEN, len(labels)) for h, labels in HEADS.items()})
        best = torch.optim.AdamW([*first.parameters(), *heads.parameters()], lr=4e-3, weight_decay=.02)
        for _ in range(rounds):
            for batch in torch.randperm(len(rows)).split(48):
                part = x[batch]
                part = part * (torch.rand_like(part) > .25)   # hide a quarter of the clues, so no single word decides
                deep = torch.nn.functional.dropout(torch.relu(first(part)), .3)
                loss = 0
                for h, layer in heads.items():
                    y = ys[h][batch]
                    y = y * .95 + .05 / y.shape[1] * y.sum(1, keepdim=True)
                    each = -(y * torch.log_softmax(layer(deep), 1)).sum(1)
                    loss = loss + importance.get(h, .3) * (each * weight[batch]).mean()
                best.zero_grad()
                loss.backward()
                best.step()
        deep_in = np.zeros((WIDE, HIDDEN), np.float32)
        deep_in[used] = first.weight.detach().numpy().T
        out[f"in{seed}"], out[f"inb{seed}"] = deep_in, first.bias.detach().numpy().copy()
        for h, layer in heads.items():
            out[f"{h}{seed}"], out[f"{h}b{seed}"] = layer.weight.detach().numpy().T.copy(), layer.bias.detach().numpy().copy()
    return out


def score(rows: list[dict], model: dict | None = None) -> dict:
    """With a model, that light reader alone; without, the whole brain as the agent uses it."""
    return tally([predict(r["text"], model) for r in rows], rows)


def tally(said: list[dict], rows: list[dict]) -> dict:
    """best: the first choice is the label. fine: it is the label or one a director would accept. top3: one of three is.
    A head is only counted on the rows that have a label for it."""
    out: dict = {"briefs": len(rows)}

    def share(name: str, hits: list[bool]) -> None:
        if hits:
            out[name] = round(sum(hits) / len(hits), 3)

    styled = [([n for n, _ in p["style"]] if p else [""], {r["style"], *(r.get("also") or [])}, r, p) for p, r in zip(said, rows) if r.get("style")]
    share("style_best", [k[0] == r["style"] for k, _, r, _ in styled])
    share("style_fine", [k[0] in g for k, g, _, _ in styled])
    share("style_top3", [bool(g & set(k[:3])) for k, g, _, _ in styled])
    for lang in ("en", "ar"):
        share(f"style_fine_{lang}", [k[0] in g for k, g, r, _ in styled if r.get("lang") == lang])
    for name, low, high in (("short", 0, 8), ("medium", 9, 22), ("long", 23, 9999)):
        share(f"style_fine_{name}", [k[0] in g for k, g, r, _ in styled if low <= len(r["text"].split()) <= high])
    for h in HEADS:
        if h != "style":
            share(h, [bool(p) and p[h][0][0] == r[h] for p, r in zip(said, rows) if r.get(h)])
    share("kind_top3", [bool(p) and r["kind"] in [n for n, _ in p["kind"][:3]] for p, r in zip(said, rows) if r.get("kind")])
    sure = [k[0] in g for k, g, _, p in styled if p and p["style"][0][1] >= SURE]
    share("sure_share", [bool(p) and p["style"][0][1] >= SURE for _, _, _, p in styled])
    share("fine_when_sure", sure)
    return out


def cross_check(folds: int = 5, **options) -> dict:
    """Train on most of the briefs and test on the rest, in turn. For choosing settings, so the test briefs stay unseen."""
    rows = examples()
    briefs = [i for i, r in enumerate(rows) if r.get("lang")]
    order = np.random.default_rng(7).permutation(briefs)
    parts = []
    for f in range(folds):
        held = set(order[f::folds].tolist())
        parts.append(score([rows[i] for i in sorted(held)], fit([r for i, r in enumerate(rows) if i not in held], seeds=1, **options)))
    return {k: round(float(np.mean([p[k] for p in parts if k in p])), 3) for k in parts[0]}


def watched(row: dict) -> bool:
    """One written brief in twenty is never taught, so a new model can be compared with the old one without touching the exam."""
    return bool(row.get("lang")) and zlib.crc32(row["text"].encode()) % 20 == 0


def train() -> dict:
    """Train and save. A new model that is clearly worse on the watched briefs than the one in use is thrown away."""
    rows = examples()
    if not any(r.get("lang") for r in rows):
        raise ValueError("there are no training briefs in .orion/brain/motion")
    watch, rows = [r for r in rows if watched(r)], [r for r in rows if not watched(r)]
    began, new = time.time(), fit(rows) | {"watched": np.array(1)}
    report = {"examples": len(rows), "corrections": len(learned()), "seconds": round(time.time() - began, 1)}
    if watch:
        report |= score(watch, new)
        old = _model()
        if old and "watched" in old and score(watch, old).get("style_fine", 0) > report.get("style_fine", 0) + .04:   # an older kind had been taught these
            return {**report, "saved": False, "why": "worse on the watched briefs than the model in use"}
    MODEL.parent.mkdir(parents=True, exist_ok=True)
    temp = MODEL.with_suffix(f".{os.getpid()}.tmp.npz")
    np.savez_compressed(temp, **{k: v.astype(np.float16) if v.ndim == 2 else v for k, v in new.items()})
    write_manifest({MODEL.name: digest(temp)})   # first, so a stop in between leaves a model that is refused, never one that is unchecked
    os.replace(temp, MODEL)
    return {**report, "saved": True, "megabytes": round(MODEL.stat().st_size / 1e6, 1)}


def main(args: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    does, rest = (args or [""])[0], args[1:]
    if does == "advise" and rest:
        print(advise(" ".join(rest)) or "The motion brain has no model or no styles yet.")
    elif does == "find" and rest:
        print(find(" ".join(rest)))
    elif does == "learn" and len(rest) >= 2:
        print(learn(" ".join(rest[1:]), rest[0]))
    elif does == "train":
        print(json.dumps(train(), indent=1))
    elif does == "check":
        print(json.dumps(cross_check(), indent=1))
    elif does == "test":
        model = _model()
        for name in TESTS if model else ():
            rows = _part(name, "briefs")
            print(name, json.dumps({"light reader alone": score(rows, model), "whole brain": score(rows)}, indent=1))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
