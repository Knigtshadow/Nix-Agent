"""Orion Alpha's eye for surfaces: which material, light and render suit a brief, and how a picture becomes real 3D.

    python tools/alpha_look.py learn            teach it again from .orion/brain/motion/looks_*.json, and show how it does on briefs it never saw
    python tools/alpha_look.py "the brief"      the lines it adds to the plan

It reads a brief with Orion Alpha's own deep reader, so nothing new is loaded. What it learned (looks.npz) belongs to one reader:
after the reader changes, it stays quiet about its guesses until `learn` has run again. A material the user names always wins.
"""
from __future__ import annotations

import json
import os
import re
import sys
import zlib
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import motion_brain as brain  # noqa: E402

MODEL = "looks.npz"
SURE = .45          # below this it offers two ways instead of one
# family: (hero, beside it, under it, what it says)
MATERIALS = {
    "gold": ("satin_gold", "lacquer", "obsidian", "worth, ceremony, heritage"),
    "chrome": ("steel", "gunmetal", "concrete", "precision, engineering, strength"),
    "liquid": ("liquid_metal", "iridescent", "wet_floor", "the future, flow, music"),
    "glass": ("crystal", "ceramic", "smoked_glass", "clarity, intelligence, freshness"),
    "dark": ("obsidian", "gunmetal", "wet_floor", "mystery, power, focus"),
    "paint": ("car_paint", "enamel", "rubber", "speed, energy, bold offers"),
    "pearl": ("pearl", "ceramic", "silicone", "purity, care, romance"),
    "soft": ("silicone", "clay", "clay", "play, friendliness, ease"),
    "cloth": ("leather", "velvet", "wood", "craft, comfort, touch"),
    "natural": ("marble", "wood", "concrete", "honesty, calm, origin"),
    "warm": ("wax", "ceramic", "wood", "warmth, taste, rest"),
}
# light: (lens, blur_background, extra scene settings, what it does)
LIGHTS = {
    "softbox": (70, 4, {}, "large soft boxes and one long strip: every edge reads"),
    "rim": (85, 2.8, {"haze": .25}, "almost dark, two strips from behind draw the outline; lift them over the shot"),
    "hero": (55, 2.8, {}, "warm key, the brand's two colours from behind"),
    "gallery": (60, 4, {}, "one high lamp in a quiet room"),
    "golden_hour": (50, 2.8, {"haze": .15}, "a low sun from the side, cool shadows"),
    "neon": (40, 2.8, {"haze": .2, "bloom": .4}, "coloured light only, from both sides"),
    "soft": (60, 5.6, {}, "an even bright room, short shadows"),
}
NAMED = {   # a word the user says: the exact material of studio_blender
    "chrome": r"\bchrome|كروم", "steel": r"\bsteel\b|brushed metal|ستانلس|فولاذ|حديد", "titanium": r"\btitanium|تيتانيوم", "rose_gold": r"rose gold|روز جولد", "satin_gold": r"\bgold(?:en)?\b(?! hour)|دهب|ذهب",
    "copper": r"\bcopper|نحاس", "bronze": r"\bbronze|برونز", "anodized": r"\banodi[sz]ed", "hammered": r"\bhammered", "liquid_metal": r"liquid metal|molten metal|معدن سايل|معدن سائل",
    "crystal": r"\bcrystal|\bglass\b(?!morph)|كريستال|ازاز|زجاج", "ice": r"\bice cubes?\b|\bicy\b|\bfrozen|تلج|ثلج", "smoked_glass": r"smoked glass|ازاز فاميه|زجاج مدخن", "obsidian": r"\bobsidian|black glass", "car_paint": r"car paint|metallic paint|دهان عربي",
    "lacquer": r"\blacquer|piano black|لاكيه", "enamel": r"\benamel|مينا", "pearl": r"\bpearl|لؤلؤ|لولي", "iridescent": r"\biridescent|\bholograph|هولوجرام", "ceramic": r"\bceramic|\bporcelain|سيراميك|بورسلين|خزف",
    "clay": r"\bclay\b|plasticine|صلصال", "wax": r"\bwax\b|شمع", "jade": r"\bjade\b|يشم", "silicone": r"\bsilicone|سيليكون", "rubber": r"\brubber|كاوتش|مطاط", "velvet": r"\bvelvet|قطيفة|مخمل", "fabric": r"\bfabric|\bcotton|\blinen|قماش|قطن",
    "leather": r"\bleather|(?<!\w)جلد(?! البشرة)", "carbon": r"carbon fib|كاربون فايبر|الياف كربون", "marble": r"\bmarble|رخام", "concrete": r"\bconcrete|خرسان", "wood": r"\bwood(?:en)?\b|\boak\b|\bwalnut\b|(?<!\w)خشب",
}
LIGHT_SAID = {"neon": r"\bneon|نيون", "golden_hour": r"golden hour|\bsunset|\bsunrise|غروب|شروق", "rim": r"rim light|silhouette|سيلويت", "softbox": r"soft ?box|studio light"}
FLAT = re.compile(r"\b(?:flat (?:design|illustration|style|look|2d)|2d|hand[- ]drawn|pixel art|line art|no 3d|not 3d|without 3d)\b|ثنائي الابعاد|(?:من غير|بدون|مش) ?(?:3d|ثري ?دي|ثلاثي)|رسم يدوي|تو ?دي", re.I)
STOP = re.compile(r"(?:\bno|\bnot|\bwithout|\bavoid|من غير|بدون|بلاش|مش)\s+(?:\w+\s+)?$", re.I)
RULE = ("Pictures to 3D, always: a generated or given picture is never the finished shot. Take it apart (studio_layers), put the \"object\" of each layer into a studio_blender scene, give each one a material of its own, "
        "and move them one by one; the background goes far behind or is rebuilt. The real logo file goes the same way and is never redrawn. Words are real text.")
_kept: tuple | None = None


def _plain(text: str) -> str:
    return re.sub("[إأآ]", "ا", re.sub("[\u064b-\u0652\u0640]", "", brain.tidy(text)))


def rows() -> list[dict]:
    found = []
    for path in sorted(brain.schema.FOLDER.glob("looks_*.json")):
        for r in json.loads(path.read_text(encoding="utf-8")).get("looks", []):
            if isinstance(r.get("text"), str) and r.get("material") in MATERIALS and r.get("light") in LIGHTS:
                found.append(r)
    return found


def watched(r: dict) -> bool:
    """One in five is never learned from: that is where the score comes from."""
    return zlib.crc32(r["text"].encode()) % 5 == 0


def _reader() -> str:
    return str(brain.manifest().get(brain.READER.name) or "")


def _fit(X: np.ndarray, y: np.ndarray, classes: int, pull: float) -> tuple[np.ndarray, np.ndarray]:
    """Plain multi-class logistic regression by gradient steps with momentum: the answer is the same every time."""
    middle, want = X.mean(0), np.eye(classes)[y]
    each = 1 / (np.bincount(y, minlength=classes)[y] * classes)   # every class counts the same
    A, w, b = X - middle, np.zeros((X.shape[1], classes)), np.zeros(classes)
    pace, vw, vb = 1 / (.5 * np.linalg.norm(A * np.sqrt(each)[:, None], 2) ** 2 + pull), 0 * w, 0 * b
    for _ in range(1500):
        said = A @ w + b
        p = np.exp(said - said.max(1, keepdims=True))
        err = (p / p.sum(1, keepdims=True) - want) * each[:, None]
        vw, vb = .95 * vw - pace * (A.T @ err + pull * w), .95 * vb - pace * err.sum(0)
        w, b = w + vw, b + vb
    return w, b - middle @ w


def learn() -> dict:
    """Write looks.npz, and say how often it is right on briefs it did not learn from."""
    data = rows()
    if len(data) < 60 or not brain.reader():
        raise ValueError("needs the deep reader and at least 60 looks")
    X = np.stack([brain.deep(r["text"])[0] for r in data]).astype(np.float64)
    hold = np.array([watched(r) for r in data])
    save, report = {}, {"learned_from": int((~hold).sum()), "checked_on": int(hold.sum())}
    for head, names in (("material", list(MATERIALS)), ("light", list(LIGHTS))):
        y = np.array([names.index(r[head]) for r in data])
        best = (-1.0, 1e-3)
        fold = np.array([zlib.crc32(r["text"][::-1].encode()) % 5 for r in data])
        for pull in (1e-4, 3e-4, 1e-3, 3e-3):   # chosen inside the learning part only
            right = 0
            for f in range(5):
                a, b_ = ~hold & (fold != f), ~hold & (fold == f)
                w, b = _fit(X[a], y[a], len(names), pull)
                right += int(((X[b_] @ w + b).argmax(1) == y[b_]).sum())
            best = max(best, (right / (~hold).sum(), pull))
        w, b = _fit(X[~hold], y[~hold], len(names), best[1])
        said = X[hold] @ w + b
        order = (-said).argsort(1)
        arabic = np.array([r["lang"] == "ar" for r, h in zip(data, hold) if h])
        hit = order[:, 0] == y[hold]
        usual = np.bincount(y[~hold]).argmax()
        report[head] = {"first_choice": f"{hit.sum()} of {len(hit)}", "in_first_two": f"{(order[:, :2] == y[hold][:, None]).any(1).sum()} of {len(hit)}", "arabic": f"{hit[arabic].sum()} of {arabic.sum()}",
                        "always_the_usual_one": f"{(y[hold] == usual).sum()} of {len(hit)}", "pull": best[1]}
        save[f"{head}_w"], save[f"{head}_b"] = w.astype(np.float32), b.astype(np.float32)
    path = brain.schema.FOLDER / MODEL
    temp = path.with_suffix(f".{os.getpid()}.tmp.npz")
    np.savez_compressed(temp, reader=np.array(_reader()), materials=np.array(list(MATERIALS)), lights=np.array(list(LIGHTS)), **save)
    os.replace(temp, path)
    return report


def _learned() -> dict | None:
    global _kept
    path = brain.schema.FOLDER / MODEL
    try:
        stamp = (str(path), path.stat().st_mtime, _reader())
        if _kept is None or _kept[0] != stamp:
            with np.load(path, allow_pickle=False) as data:
                fits = str(data["reader"]) == stamp[2] and list(data["materials"]) == list(MATERIALS) and list(data["lights"]) == list(LIGHTS)
                held = {k: data[k] for k in ("material_w", "material_b", "light_w", "light_b")}
            fits = fits and all(np.isfinite(v).all() for v in held.values()) and held["material_w"].shape[1] == len(MATERIALS) and held["light_w"].shape[1] == len(LIGHTS)
            _kept = (stamp, held if fits else None)
        return _kept[1]
    except Exception:  # noqa: BLE001   no file, or a broken one: no guess
        return None


def choose(text: str) -> dict[str, list[tuple[str, float]]]:
    """{"material": [(family, chance), ...], "light": [...]}, the likeliest first. Empty when it cannot tell."""
    held = _learned()
    read = brain.deep(text) if held else None
    if not read:
        return {}
    out = {}
    for head, names in (("material", MATERIALS), ("light", LIGHTS)):
        said = read[0] @ held[f"{head}_w"] + held[f"{head}_b"]
        p = np.exp(said - said.max())
        out[head] = sorted(zip(names, (p / p.sum()).tolist()), key=lambda x: -x[1])
    return out


def said_by_user(text: str, table: dict[str, str]) -> list[str]:
    """What the user names, in the order it is said; "no gold" does not count."""
    plain, found = _plain(text), []
    for name, words in table.items():
        for m in re.finditer(_plain(words) if re.search("[إأآ]", words) else words, plain, re.I):
            if not STOP.search(plain[:m.start()]):
                found.append((m.start(), name))
                break
    return [n for _, n in sorted(found)]


def look_lines(text: str, style: str = "", kind: str = "") -> list[str]:
    """The lines on material, light and render for one brief. motion_brain.advise puts them into the plan."""
    threed = bool(brain._SAYS_3D.search(text))
    if kind in brain_stills() and not threed and (style in brain.NOT_3D or FLAT.search(_plain(text))):
        return []   # a printed or posted layout has no lights to set
    if FLAT.search(_plain(text)) and not threed:
        return ["Surface: flat, because the user wants it flat. Keep pictures in separate layers and move those; no 3D."]
    said, lit, guess = said_by_user(text, NAMED), said_by_user(text, LIGHT_SAID), choose(text)
    families = guess.get("material") or []
    out = []
    if said:
        family = next((f for f, m in MATERIALS.items() if said[0] in m[:2]), families[0][0] if families else "dark")
        beside = said[1] if len(said) > 1 else next(x for x in MATERIALS[family][:3][::-1] if x != said[0])
        out.append(f"Material: the user says {' and '.join(said[:2])}: {said[0]} for the hero, {beside} beside it, and nothing else shiny.")
    elif families:
        first, sure = families[0]
        hero, beside, under, why = MATERIALS[first]
        out.append(f"Material: {hero} for the hero, {beside} beside it, {under} under it ({why})" + (f"; confidence {sure:.0%}." if sure >= SURE else f". NOT SURE: also good is {MATERIALS[families[1][0]][0]} ({MATERIALS[families[1][0]][3]}); take the one closer to the brand."))
    else:
        out.append("Material: one hero material, one quiet one beside it, one dark one under it.")
    light = (lit or [guess["light"][0][0] if guess.get("light") else "hero"])[0]
    lens, blur, more, does = LIGHTS[light]
    extra = "".join(f', "{k}":{v}' for k, v in more.items())
    out.append(f'Light: "lights":"{light}" ({does}), "camera":{{"lens":{lens},"blur_background":{blur}}}{extra}. Brand colours go on the surfaces or the rim lights, not on both.')
    out.append('Render: judge with "quality":"good" and "only":[seconds]; finish with "quality":"studio"' + ("" if kind in brain_stills() else ', "motion_blur":true, and "full_size":true for 4K once the user has approved the look') + ". Every surface needs an edge that catches light, a reflection that moves, and a shadow that touches the ground.")
    return [*out, RULE]


def brain_stills() -> tuple[str, ...]:
    import alpha_design

    return tuple(alpha_design.STILLS)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:] == ["learn"]:
        print(json.dumps(learn(), indent=1))
    else:
        print("\n".join(look_lines(" ".join(sys.argv[1:]))))
