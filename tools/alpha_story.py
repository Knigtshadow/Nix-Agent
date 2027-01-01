"""Orion Alpha's writer: what happens in the film, in whose words, and which tool makes each shot.

The story comes from the brief, never from the style: the user's own events, in their order, are the shots. Three parts:
  read(text)      what the brief really holds: brand, events, facts
  faults(board)   what a script editor would send back, measured from the storyboard and the brief
  tool(shot)      the one tool that fits what happens in a shot, its settings, and why
  room(brief)     several free writers at once, each from another angle; measured, judged, and the best one corrected once
No network and no model, except in room(), which only uses free ones.
"""
from __future__ import annotations

import json
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor

import unified_brain_router as router

AR = r"\u0621-\u064a"


def _rx(english: str, arabic: str = "") -> re.Pattern:
    """Whole words in English; Arabic with the usual joined beginnings and endings. Used on plain() text."""
    return re.compile(rf"(?<![a-z0-9])(?:{english})(?![a-z0-9])" + (rf"|(?<![{AR}])[وف]?[بلك]?(?:ال|ل)?(?:{arabic})[{AR}]{{0,3}}(?![{AR}])" if arabic else ""))


plain = router._plain

# ---------- which tool makes the shot ----------
# (name, what the words say, tool and settings, why). The first that matches wins, so the special cases come first.
FLUID = _rx(r"(?:water|milk|cream|oil|juice|honey|syrup|sauce|lava|liquids?|paint|espresso|wine|(?:coffee|chocolate|ink)(?! (?:bean|shop|cup|mug|bag|brand|roast|bar|box|pack|maker|machine)\w*))(?: \w+){0,4} (?:pours?|pouring|splash\w*|flows?|flowing|drips?|dripping|spills?|swirls?|swirling|streams?|runs?|fills?)|(?:pours?|pouring|splash\w*|drips?|swirls?|stir\w*|spills?|streams?) (?:\w+ ){0,3}(?:water|milk|cream|oil|juice|honey|syrup|sauce|coffee|espresso|chocolate|paint|liquids?|wine|ink)(?! (?:bean|cup|mug|bag|chip|bar|pack)\w*)|splash(?:es)?|waves? crash\w*|ocean waves?|waterfalls?|raindrops?|droplets?",
            r"(?:لبن|ميه|مياه|ماء|زيت|عسل|عصير|صوص|شوكولاته سايحه) (?:\S+ )?(?:بيتصب|يتصب|بيسيل|يسيل|بينزل|ينسكب)|[يبت]?صب (?:ال)?(?:لبن|ميه|ماء|زيت|عسل|عصير)|موج|شلال|رذاذ|قطرات")
TOOLS = [
    ("own_footage", _rx(r"(?:my|our|the client'?s?|existing|supplied|uploaded|real) (?:\w+ )?(?:footage|clips?|videos?|recordings?)|trim|jump cuts?|b[- ]?roll|talking head|interview|voxpop|vlog|cut (?:out|together|the)", r"لقطاتي|فيديوهاتي|الفيديو بتاعي|قص|مقابله"),
     "timeline editor (video/timeline.json)", "the user's own footage is cut, graded and captioned, not rebuilt"),
    ("liquid", FLUID, 'studio_blender {"type":"liquid","liquid":"milk","into":the cup,"from":0.2,"to":3,"fill":0.9} pours it in and fills the cup. Only for a splash into liquid that stands there from the start: "full":0.6,"pour":false, with "physics":"fall" on what drops in',
     "pouring, filling and splashes are simulated; the sea, rivers and two liquids mixing are not, so those need a licensed clip"),
    ("sound", _rx(r"(?:add|score|mix|compose|make) (?:\w+ ){0,3}(?:music|soundtrack|sound effects?|sfx|score)|soundtrack|voice ?over|sound design|beat drop", r"موسيقي|مؤثرات صوتيه|تعليق صوتي|صوت خلفيه"),
     "studio_sound", "it reads the cuts and moves from the film and puts a sound on each"),
    ("cloth", _rx(r"flags?|curtains?|drapes?|draped|draping|cloth|fabric|silk|velvet|satin sheet|scarf|scarves|sheet (?:falls|slides|lifts)|veil|banner (?:waves|flies|flutters)|unveil\w*", r"علم|ستاره|ستاير|قماش|حرير|شال|مفرش"),
     'studio_blender "physics":{"type":"cloth","pin":...}, "wind" for movement', "folds come from weight and wind; keys cannot fake them"),
    ("chart", _rx(r"charts?|graphs?|bars? (?:grow|rise|climb)\w*|pie|percent\w*|statistics?|stats|data points?|counters?|count(?:s|ing)? (?:up|down)|countdown|numbers? (?:rise|climb|tick|roll|count)\w*|timeline of|progress bar|infographics?", r"رسم بياني|احصائ|نسبه|عداد|ارقام|انفوجراف"),
     "studio_act (shape and text layers with keys)", "figures must be exact and readable; layers are sharp, editable and instant"),
    ("screen", _rx(r"(?:app|phone|laptop|website|web ?site|dashboard|software|mobile) (?:\w+ )?(?:screens?|ui|interface|pages?|mockups?)|user interface|ui|screenshots?|screen recording|cursor|taps? (?:a|the) (?:\w+ )?button|notifications?|chat bubbles?|scrolls? (?:through|down)", r"شاشه|تطبيق|واجهه|موقع|اشعار"),
     'studio_act for the interface; for a real device, studio_blender panel with a "screen" picture', "interface text must stay sharp and true"),
    ("vapour", _rx(r"steam\w*|smoke|smoky|fog|mist\w*|vapou?r|haze|breath in the cold", r"بخار|دخان|ضباب|شبوره"),
     'studio_blender {"type":"steam"} over the hot thing, lit from behind', "a real volume catches the light; a white picture on top does not"),
    ("impact", _rx(r"falls?|falling|fell|drops? (?:in|into|onto|on|down|from|to)|dropping|drop|pours?|pouring|poured|tumbl\w+|collid\w+|collisions?|crash\w*|hits?|smash\w*|knock\w*|topples?|toppling|piles?(?: up)?|piling|heaps?|stack(?:s|ed)? (?:falls?|collapse\w*)|collaps\w+|bounc\w+|rolls?|rolling|spill\w*|scatter(?:s|ed)? (?:on|across|over)|dominoe?s?|lands? (?:on|in|with)|rains? down|avalanche|throws?|thrown|toss\w*", r"[يبت]{0,2}(?:وقع|سقط|خبط|صطدم|تكوم|تدحرج|تنطط|نزل)\w*|[يبت]{0,2}تكوم|كومه|دومينو|تصادم|تساقط|بيقع|بتقع|يقع|تقع"),
     'studio_blender "physics":"fall" or {"type":"pour"}, with the thing that catches it "solid"', "weight, contact and piling are simulated, and no two pieces pass through each other"),
    ("logo", _rx(r"logos?|wordmark|brand ?mark|emblem|monogram|the mark", r"لوجو|شعار|علامه تجاريه"),
     "the real logo file: studio_layers, then studio_blender forms (or a plain studio_act layer when flat)", "the mark is never redrawn or generated"),
    ("parts", _rx(r"exploded? view|comes? apart|take(?:s|n)? apart|disassembl\w+|assembl\w+|(?:parts?|pieces|components) (?:fly|flies|come|snap|lock|slide|float|join|separate)\w*|opens? up|lid (?:opens|lifts)|inside the (?:product|device|machine|watch|phone)|cutaway|cross[- ]section|builds? itself", r"يتفكك|بيتفكك|يتجمع|بيتجمع|اجزاء|من جوه"),
     'studio_blender with "explode" on each part, or output "live" with opens/explode/build', "each part must be its own object to move alone"),
    ("words", _rx(r"(?:words?|text|titles?|headlines?|slogans?|tagline|captions?|letters?|lettering|typograph\w*|quote|price|phone number|cta|call to action|lower thirds?|subtitles?|type) ?(?:\w+ ){0,4}(?:appears?|pops?|slides?|types?|writes?|reveals?|animat\w+|flash\w*|reads?|says?|on screen|on black|on white|fades?|enters?|lands?|slams?)|kinetic typography|kinetic type|words? only|text only|typing effect|end card|title card", r"كلام|كلمات|عنوان|نص|سعر|كابشن|رقم التليفون|الحروف"),
     "studio_act text layers (by word or letter)", "type stays sharp, editable and correctly spelled; Arabic stays joined"),
    ("specks", _rx(r"particles?|sparks?|sparkles?|embers?|dust|confetti|snow(?:flakes?|ing)?|stars?|fireflies|bubbles?|petals?(?: drift\w*)?|glitter|pollen", r"شرار|ذرات|نجوم|تلج|ثلج|فقاقيع|غبار|ورد بيطير"),
     'studio_blender {"type":"scatter"}', "hundreds of light pieces with depth, in one object"),
    ("living", _rx(r"(?:people|person|man|woman|girl|boy|child|children|kids?|family|customers?|couple|crowd|hands?|face|faces|barista|chef|doctor|athlete|dancers?|runner|cat|dog|horse|bird|lion|eagle)", r"ناس|شخص|راجل|ست|بنت|ولد|اطفال|عيله|ايد|وش|زباين|دكتور|شيف|قطه|كلب|حصان"),
     "the user's or a licensed clip; otherwise one studio_pictures frame split with studio_layers and moved gently", "modelled people look false: show real ones, hands, or what they leave behind"),
    ("place", _rx(r"city|cities|skyline|streets?|landscapes?|mountains?|deserts?|forests?|beach|sea|sky|sunrise|sunset|room|kitchen|cafe|shop interior|office|factory|warehouse|space|planet|building|skyscraper", r"مدينه|شارع|جبال|صحرا|غابه|بحر|سما|شروق|غروب|اوضه|مطبخ|كافيه|محل|مكتب|مصنع|فضاء|عماره"),
     "studio_pictures for the far background, studio_layers to split it, real 3D objects in front", "a picture carries the distance; what moves near the camera is modelled"),
    ("product", _rx(r"products?|bottles?|cans?|box(?:es)?|package\w*|packaging|jars?|bags?|cups?|mugs?|bowls?|watch(?:es)?|shoes?|sneakers?|perfume|phone|headphones?|cars?|ring|jewel\w*|burger|pizza|cake|furniture|chair|lamp|machine|tool|device|objects?|cubes?|spheres?|glass|3d|render|camera (?:orbits|circles|travels|pushes|moves)|turntable|rotat\w+|spins?", r"منتج|زجاجه|ازازه|علبه|كوبايه|كوب|طبق|ساعه|جزمه|عربيه|خاتم|برجر|بيتزا|كيكه|كرسي|جهاز|مكنه|بيلف|يدور"),
     "studio_blender, modelled part by part (bowl, cup, vase, lathe, panel, form), one camera move", "a modelled object can turn, catch the light and be reused in every shot"),
    ("graphic", _rx(r"icons?|shapes?|lines?|circles?|squares?|grid|arrows?|maps?|routes?|patterns?|gradients?|flat|2d|illustrat\w+|transition|wipe|background", r"ايقونه|ايقونات|اشكال|خطوط|دايره|مربع|خريطه|اسهم|خلفيه|فلات"),
     "studio_act (shape layers with keys)", "flat graphics are quickest and sharpest as layers"),
]
NO_PICTURE = {"impact", "cloth", "vapour", "specks", "parts", "chart", "screen", "words", "graphic", "logo", "sound"}   # built straight away: drawing a guide picture first only costs time
FLAT = _rx(r"flat|2d|no 3d|without 3d|words only|text only", r"فلات|مسطح|ثنائي الابعاد|من غير 3d|بدون 3d")
_KIND = {name: (rx, how, why) for name, rx, how, why in TOOLS}


KINDS = [name for name, *_ in TOOLS]
_PIECES = re.compile(r"\b(?:beans?|coins?|balls?|cubes?|blocks?|pebbles?|stones?|nuts?|almonds?|seeds?|grains?|marbles?|sweets|candies|pills?|beads?|petals?|boxes|apples?|oranges?|bricks?)\b|حبوب|حبات|بن(?= )|عملات|كور|مكعبات|حصي|خرز|لوز|بذور|صناديق|تفاح")
_WET = re.compile(r"\b(?:milk|water|oil|honey|syrup|juice|sauce|cream|caramel|paint|ink|wine|beer|espresso|brew|liquid|drops?|melts?|molten|splash\w*)\b|لبن|حليب|ميه|مية|ماء|زيت|عسل|عصير|صوص|كريم|كراميل|سايل|سائل|نقط|رشه")
MODEL = "tools.npz"   # what Alpha learned from .orion/brain/motion/shots_*.json: `python tools/alpha_story.py learn`
SURE = .4          # measured: below it about one in four is right, above .6 nine in ten
_kept: tuple | None = None


def _sign(text: str, clue: float):
    """A shot as Alpha sees it: its meaning, from Alpha's own reader, and which kinds its words name. None without the reader."""
    import motion_brain as brain
    import numpy as np

    read = brain.deep(text)
    if not read:
        return None
    said = plain(text)
    return np.concatenate([read[0], [clue * bool(rx.search(said)) for _, rx, _, _ in TOOLS]])


def _learned() -> dict | None:
    global _kept
    try:
        import motion_brain as brain
        import numpy as np

        path, reader = brain.schema.FOLDER / MODEL, str(brain.manifest().get(brain.READER.name) or "")
        stamp = (str(path), path.stat().st_mtime, reader)
        if _kept is None or _kept[0] != stamp:
            with np.load(path, allow_pickle=False) as data:
                held = {"w": data["w"], "b": data["b"], "clue": float(data["clue"])}
                fits = str(data["reader"]) == reader and list(data["kinds"]) == KINDS and held["w"].shape[1] == len(KINDS) == len(held["b"]) and np.isfinite(held["w"]).all() and np.isfinite(held["b"]).all()
            _kept = (stamp, held if fits else None)
        return _kept[1]
    except Exception:  # noqa: BLE001   no file, another reader, or a broken one: the plain words decide
        return None


def chances(text: str) -> list[tuple[str, float]]:
    """Every kind of shot with its chance, the likeliest first; [] when Alpha has not learned it here."""
    held = _learned()
    sign = _sign(text, held["clue"]) if held else None
    if sign is None:
        return []
    import numpy as np

    said = sign @ held["w"] + held["b"]
    p = np.exp(said - said.max())
    return sorted(zip(KINDS, (p / p.sum()).tolist()), key=lambda x: -x[1])


def tool(text: str, flat: bool = False) -> dict:
    """{kind, tool, why, picture, also} for what happens in one shot."""
    text = str(text or "")[:1200]
    said, also = plain(text), ""
    if flat or FLAT.search(said):
        name = next((n for n in ("own_footage", "sound", "chart", "screen", "words", "logo") if _KIND[n][0].search(said)), "graphic")
    else:
        name = next((n for n, rx, _, _ in TOOLS if rx.search(said)), "")
        if len(said.split()) > 3 and name != "sound" and (ranked := chances(text)) and ranked[0][1] >= SURE:   # two or three words say too little to judge by meaning
            name, also = ranked[0][0], ranked[1][0] if ranked[0][1] < .6 or ranked[1][1] >= .25 else ""
    if "liquid" in (name, also) and _PIECES.search(said) and not _WET.search(said):   # "a stream of beans" is many solid things
        name, also = "impact" if name == "liquid" else name, ""
    if not name:
        return {"kind": "", "tool": "studio_blender for a thing, studio_act for words and shapes", "why": "say more exactly what is seen and what moves", "picture": True, "also": ""}
    _, how, why = _KIND[name]
    return {"kind": name, "tool": how + (f"; also {also}: {_KIND[also][1]}" if also and also != name else ""), "why": why, "picture": name not in NO_PICTURE and not flat, "also": also}


def shots_known() -> list[dict]:
    """The labelled shots Alpha learns from: [{kind, lang, text}]."""
    import motion_brain as brain

    found = [r for path in sorted(brain.schema.FOLDER.glob("shots_*.json")) for r in json.loads(path.read_text(encoding="utf-8"))["shots"]]
    return list({plain(r["text"]): r for r in found if r.get("kind") in KINDS and r.get("text")}.values())


def learn(write: bool = True) -> dict:
    """Teach the choice of tool from the labelled shots. How strongly words count is chosen by checking inside them."""
    import os
    import zlib

    import alpha_look
    import motion_brain as brain
    import numpy as np

    data = shots_known()
    if len(data) < 150 or not brain.reader():
        raise ValueError("needs Alpha's reader and at least 150 labelled shots")
    y = np.array([KINDS.index(r["kind"]) for r in data])
    base = np.stack([_sign(r["text"], 1.0) for r in data]).astype(np.float64)
    wide, fold = base.shape[1] - len(KINDS), np.array([zlib.crc32(r["text"][::-1].encode()) % 4 for r in data])
    best = (-1, 0.0, 0.0)
    for clue in (0.0, .15, .3, .6):
        X = base * np.concatenate([np.ones(wide), np.full(len(KINDS), clue)])
        for pull in (1e-4, 1e-3):
            right = 0
            for f in range(4):
                w, b = alpha_look._fit(X[fold != f], y[fold != f], len(KINDS), pull)
                right += int(((X[fold == f] @ w + b).argmax(1) == y[fold == f]).sum())
            best = max(best, (right, clue, pull))
    X = base * np.concatenate([np.ones(wide), np.full(len(KINDS), best[1])])
    w, b = alpha_look._fit(X, y, len(KINDS), best[2])
    if write:
        path = brain.schema.FOLDER / MODEL
        temp = path.with_suffix(f".{os.getpid()}.tmp.npz")
        np.savez_compressed(temp, reader=np.array(str(brain.manifest().get(brain.READER.name) or "")), kinds=np.array(KINDS), w=w.astype(np.float32), b=b.astype(np.float32), clue=np.array(best[1]))
        os.replace(temp, path)
    return {"learned_from": len(data), "right_when_checked_inside": f"{best[0]} of {len(data)}", "clue": best[1], "pull": best[2]}


# ---------- what the brief holds ----------
_WORD = r"(?:[A-Z][\w'’-]*|[A-Z0-9]{2,})"
_CALLED = re.compile(rf"\b(?:called|named|brand(?: name)?(?: is)?)\s*[\"“']?({_WORD}(?:\s*(?:&|and|of|the|-)?\s*{_WORD}){{0,4}})|(?:اسمه|اسمها|اسمهم|إسمه|إسمها)\s+[\"“]?([\u0621-\u064aA-Za-z&]+(?:\s+(?:و|&)\s*[\u0621-\u064aA-Za-z]+)?)")
_FOR = re.compile(rf"\b(?:for|by)\s+[\"“']?({_WORD}(?:\s*(?:&|and|of|the|-)?\s*{_WORD}){{0,4}})|(?:براند|شركه|شركة|مطعم|كافيه|محل)\s+[\"“]?([\u0621-\u064aA-Za-z&]+)")
_NOT_NAMES = {"instagram", "tiktok", "youtube", "facebook", "reels", "ramadan", "christmas", "eid", "summer", "winter", "blender", "gemini", "orion", "english", "arabic", "the", "a", "our", "my", "i"}
_ACTIONS = (r"falls?|drops?|pours?|tumbles?|collides?|crash(?:es)?|hits?|pile(?:s)?|lands?|bounces?|rolls?|spills?|rises?|floats?|flies|fly|drifts?|opens?|closes?|unfolds?|folds?|spins?|turns?|rotates?|"
            r"grows?|shrinks?|melts?|freezes?|burns?|glows?|lights? up|ignites?|explodes?|shatters?|breaks?|assembles?|builds?|forms?|becomes?|transforms?|morphs?|turns into|appears?|disappears?|vanish(?:es)?|"
            r"reveals?|emerges?|enters?|leaves?|walks?|runs?|jumps?|dances?|looks?|smiles?|picks?|grabs?|holds?|puts?|places?|presses?|taps?|clicks?|types?|writes?|draws?|cuts?|slices?|stirs?|mixes?|fills?|"
            r"covers?|drapes?|waves?|flutters?|slides?|swings?|snaps?|locks?|connects?|splits?|zooms?|orbits?|circles?|races?|arrives?|settles?|stops?|starts?|wakes?|sleeps?|blooms?|sprouts?|sparkles?|flash(?:es)?|drives?|pulls?|pushes|lifts?|blows?|bursts?|cracks?|drips?|flows?|swirls?|climbs?|moves?|comes?|goes|passes|peels?|unwraps?|stacks?|topples?|shines?|dims?|fades?")
_ACTION = re.compile(rf"(?<![a-z])(?:{_ACTIONS})(?![a-z])")
_ACTION_AR = re.compile(rf"(?<![{AR}])[و]?(?:بي|بت|ي|ت|ب)(?:قع|نزل|طلع|صب|تكوم|خبط|فتح|قفل|لف|دور|كبر|صغر|دوب|ولع|نور|نفجر|تكسر|تجمع|تبني|تحول|ظهر|ختفي|دخل|خرج|مشي|جري|نط|رقص|بص|ضحك|مسك|حط|ضغط|كتب|رسم|قطع|غطي|طير|زحلق|وصل|بدا|خلص|سقط|تصاعد|رتفع|تدحرج|نكسر|تفتح)[{AR}]{{0,3}}(?![{AR}])")
_LEAD = re.compile(r"^.{0,260}?(?::|—| - |\bwhere\b|\bin which\b|\bshowing\b|\bshows?\b|\bwith this story\b|(?:فيه|حيث|بحيث)\s)", re.S)
_ASK = re.compile(r"^\W*(?:please |can you |could you |i (?:want|need|would like)(?: you)?(?: to)? )?(?:make|create|build|design|produce|generate|animate|do|give|write|render|edit|use|add|keep|export|save|deliver|send|don'?t|do not|no)\b|^\W*(?:اعمل|عايز|عاوز|محتاج|صمم|ابني|اكتب|ضيف|استخدم|خلي|احفظ|ممكن)", re.I)
_SPLIT = re.compile(r"\s*(?:,?\s*\b(?:and then|then|after that|afterwards|next|finally|until|before)\b\s*,?|[;.!?\n]+(?:\s|$)|→|->|,(?!\d)|،|\b(?:and)\b(?=\s+(?:the|a|an)?\s*\w+\s+(?:" + _ACTIONS + r")\b)|(?:^|\s)(?:وبعدين|وبعد كده|بعدين|بعد كده|وبعدها|بعدها|ثم|وفي الاخر|في الاخر|وفي النهايه|لحد ما)(?=\s))\s*", re.I)


def brand(text: str) -> str:
    """The name the user gives the brand, in their spelling; '' when they give none."""
    for m in (*_CALLED.finditer(text or ""), *_FOR.finditer(text or "")):
        name = (m.group(1) or m.group(2) or "").strip(" .,:;'\"“”")
        if name and name.lower() not in _NOT_NAMES and name.split()[0].lower() not in _NOT_NAMES:
            return name
    return ""


def events(text: str) -> list[str]:
    """What the user says happens, in their order and words. Empty when they only ask for 'a promo'."""
    text = re.sub(r"[“”]", '"', str(text or ""))[:4000]
    lead = _LEAD.match(text)
    body = text[lead.end():] if lead and len(text) - lead.end() > 12 else text
    found, who = [], ""
    for part in _SPLIT.split(body):
        part = (part or "").strip(" ,.;:-\n\t\"'")
        low = plain(part)
        hit = _ACTION.search(low) or _ACTION_AR.search(low)
        if not hit or _ASK.match(part) or len(part.split()) > 26 or len(part.split()) < 2 and not who:
            continue
        rest = _ACTION.search(low, hit.end())   # "steam rises", "the drop falls": the first word is the thing, not the deed
        if not low[:hit.start()].strip(" and") and rest and rest.start() - hit.end() < 2 and low[hit.end():rest.start()] == " ":
            hit = rest
        before = low[:hit.start()].strip()
        before = re.sub(r"^(?:and|then|so|as|while|when|it|they|و)\b\s*", "", before).strip()
        if before:
            who = part[:max(1, hit.start())].strip() if len(before.split()) <= 6 else ""
        elif who and not re.match(r"(?i)(?:the|a|an|it|they)\b", part):   # "collide and pile up": still the beans
            part = who + " " + re.sub(r"^(?:and|then|و)\s*", "", part)
        found.append(part[:200])
    return found[:12] if len(found) > 1 or lead and found else []


_FACT = re.compile(r"(?:[$€£]|egp|usd|aed|sar|le)\s?\d[\d,.]*|\d[\d,.]*\s?(?:%|percent|egp|usd|aed|sar|le|جنيه|ريال|درهم|دولار)|\d[\d,.]*\+?\s?(?:years?|customers?|clients?|stores?|branches|countries|awards?|stars?|reviews?|hours?|days?|سنه|سنين|عميل|فرع|دوله)|(?:#|no\.? ?|number )1\b|\d{2,}[\d,.]*\+?", re.I)
_BOAST = _rx(r"award[- ]winning|world'?s (?:best|first|finest|leading)|number one|best in (?:the )?\w+|clinically proven|scientifically proven|guaranteed|most trusted|voted|certified|100% \w+|official partner", r"الافضل في|رقم واحد|حاصل علي جايزه|معتمد من|مضمون|الاول في")
_WORN = _rx(r"unleash\w*|elevate your|game[- ]chang\w+|next level|in a world where|seamless(?:ly)?|revolutioni[sz]\w+|cutting[- ]edge|unlock (?:your|the)|redefin\w+|like never before|take your \w+ to|say goodbye to|look no further|the future of|experience the|where \w+ meets \w+|more than just|reimagin\w+|journey begins|it'?s not just", r"نقله نوعيه|الحل الامثل|تجربه لا تنسي|مش مجرد|ليس مجرد|عالم من|ارتقي|اطلق العنان")
_VAGUE = {"beautiful", "stunning", "amazing", "dynamic", "cinematic", "epic", "professional", "modern", "premium", "elegant", "cool", "nice", "great", "visual", "visuals", "animation", "scene", "shot", "video", "shows", "show", "with", "and", "the", "a", "of", "in", "on", "is"}


def _keys(text: str) -> set[str]:
    words = re.findall(rf"[a-z0-9]{{3,}}|[{AR}]{{3,}}", plain(text))
    return {re.sub(rf"(?:ing|ed|es|s)$", "", w) if re.match("[a-z]", w) else re.sub(r"^(?:وال|بال|لل|ال|و|ب)", "", w) for w in words} - {"the", "and", "then", "with", "into", "from", "that", "this", "over", "down", "for", "are", "they", "their", "its"}


def _same(a: str, b: str) -> bool:
    return a == b or min(len(a), len(b)) > 3 and (a.startswith(b) or b.startswith(a))


def _numbers(text: str) -> set[str]:
    return {re.sub(r"\D", "", m.group(0)) for m in _FACT.finditer(plain(text))} - {""}


def faults(board: dict, brief: str = "") -> list[str]:
    """What a script editor would send back, worst first. Measured from the words, so the same script always gets the same answer."""
    shots = board.get("shots") or []
    if not shots:
        return []
    import video_gates

    silent = bool(video_gates._SILENT.search(brief or ""))
    out, known = [], " ".join([brief, *(str(r.get("note") or "") for r in board.get("research") or [] if isinstance(r, dict))])
    seen = [" ".join(str(s.get(k) or "") for k in ("visual", "animation", "on_screen", "script")) for s in shots]
    said = [f"{s.get('on_screen') or ''} {s.get('script') or ''}" for s in shots]
    everything = _keys(" ".join(seen))
    for event in events(brief):
        need = _keys(event)
        if need and sum(any(_same(n, h) for h in everything) for n in need) < .5 * len(need):
            out.append(f"The user asked for this and no shot shows it: “{event[:110]}”.")
    allowed = _numbers(known)
    for s, words in zip(shots, said):
        new = [m.group(0).strip() for m in _FACT.finditer(plain(words)) if (n := re.sub(r"\D", "", m.group(0))) and n not in allowed]
        boast = _BOAST.search(plain(words))
        if new or boast and not _BOAST.search(plain(known)):
            out.append(f"{s.get('id')}: “{(new or [boast.group(0)])[0]}” is in neither the brief nor the research. Show where it comes from, or take it out.")
    name = brand(brief)
    if name and not any(_same(a, b) for a in _keys(name) for b in _keys(" ".join([*said[-2:], seen[-1]]))):
        out.append(f"The film ends without the name {name}: the viewer will not know who it was for.")
    first = shots[0]
    if len(str(first.get("on_screen") or "").split()) > 7 or float(first.get("seconds") or 0) > 3.2:
        out.append(f"{first.get('id')}: the opening must land in 3 seconds with 7 words or fewer on screen.")
    if re.match(r"\W*(?:logo|the logo|brand logo|لوجو|شعار)", plain(str(first.get("visual") or ""))) and len(shots) > 2:
        out.append(f"{first.get('id')}: it opens on the logo. Open on the event itself; the logo is what the film earns at the end.")
    for s in shots:
        seconds, script = max(.3, float(s.get("seconds") or 2.5)), str(s.get("script") or "")
        spoken = len(re.sub(r"[\[(].*?[\])]", "", script).split())
        if spoken / seconds > 3 and not silent:
            out.append(f"{s.get('id')}: {spoken} spoken words in {seconds:g}s. A clear voice says about {int(seconds * 2.4)}.")
        if worn := _WORN.search(plain(f"{s.get('on_screen') or ''} {script}")):
            out.append(f"{s.get('id')}: “{worn.group(0)}” could sell anything. Say what only this brand can say.")
        if seconds > 5.5 and len(shots) > 1 and sum(float(x.get("seconds") or 0) for x in shots) <= 45:
            out.append(f"{s.get('id')}: {seconds:g}s is long for one shot in a short film. Split it at the moment something changes, or give the time to the others.")
        picture = [w for w in re.findall(rf"[a-z0-9]+|[{AR}]+", plain(str(s.get("visual") or "")))]
        if picture and len([w for w in picture if w not in _VAGUE]) < 5:
            out.append(f"{s.get('id')}: “{str(s.get('visual'))[:70]}” is a mood, not a picture. Name the thing, where it stands, what it does and the light.")
    for a, b in zip(range(len(shots)), range(1, len(shots))):
        x, y = _keys(str(shots[a].get("visual") or "")), _keys(str(shots[b].get("visual") or ""))
        if len(x) > 4 and len(y) > 4 and len(x & y) / len(x | y) > .72:
            out.append(f"{shots[a].get('id')} and {shots[b].get('id')} show the same picture: change the distance, the angle or the event.")
    if silent and any(str(s.get("script") or "").strip() for s in shots) and not any(str(s.get("on_screen") or "").strip() for s in shots):
        out.append("The film is silent and no shot has words on screen: nobody will hear the script. Put the few words that matter in \"on_screen\".")
    concept = str(board.get("concept") or "")
    if concept and len(concept.split()) > 60:
        out.append("The concept is a list, not an idea: one sentence, one thing that changes.")
    return out


def score(board: dict, brief: str = "") -> int:
    """0 to 100: how little a script editor would send back."""
    found = faults(board, brief)
    heavy = sum("no shot shows it" in f or "neither the brief" in f or "without the name" in f for f in found)
    return max(0, 100 - 18 * heavy - 7 * (len(found) - heavy))


# ---------- the shape of the story ----------
SHAPES = [
    ("chain", "Chain of events", "the user already says what happens", "each event causes the next; the last one leaves the brand standing in what is left"),
    ("one_object", "One object, one journey", "a single product, ingredient or mark", "follow one small thing from where it starts to where it belongs; the camera never leaves it, the last stop is the brand"),
    ("turn", "Before, break, after", "a problem, a service, a repair, a renovation", "show the trouble without words; one action breaks it; the same frame again, changed"),
    ("question", "A question held open", "education, an app, something people doubt", "ask in the first 2 seconds, show two wrong answers, let the picture answer before the words do"),
    ("assembly", "Pieces find each other", "a product with parts, a team, a logo, technology", "pieces that seem unrelated move to one rhythm; the moment they lock is the loudest; only then is it named"),
    ("scale", "From tiny to whole", "craft, food, architecture, science", "start so close that nobody knows what it is; each shot doubles the distance; the last one shows the whole and the name"),
    ("rule_of_three", "Twice the same, then not", "offers, humour, several benefits", "set a pattern, repeat it, break it on the third; the break is the message"),
    ("day", "One day, one place", "a shop, a restaurant, a hotel, a city", "the same place from first light to night; people's traces change, the thing sold stays at the centre"),
]
_SHAPE_WORDS = {"turn": _rx(r"before and after|problem|fix\w*|repair\w*|clean\w*|renovat\w+|transform\w*|relief|pain|solution|restor\w+", r"قبل وبعد|مشكله|تصليح|تنضيف|تجديد|حل|علاج"),
                "question": _rx(r"explain\w*|how (?:it|does|to)|why|learn|teach|course|tutorial|did you know|facts?|myth", r"شرح|ازاي|ليه|تعليم|كورس|هل تعلم|معلومه"),
                "assembly": _rx(r"logo|brand identity|watch|engine|technolog\w*|software|app|platform|robot|device|machine|team|startup|ai", r"لوجو|شعار|هويه|تطبيق|تكنولوجيا|جهاز|فريق|منصه"),
                "scale": _rx(r"craft\w*|handmade|food|bakery|chocolate|coffee|tea|spice\w*|architect\w*|build(?:ing)?|scien\w+|lab|jewel\w*|fabric|perfume", r"يدوي|اكل|مخبز|شوكولاته|قهوه|بهارات|عماره|معمار|علم|مجوهرات|عطر"),
                "rule_of_three": _rx(r"offer|sale|discount|funny|humou?r|deal|free|three|benefits?|features?", r"عرض|خصم|تخفيض|مجانا|كوميدي|مضحك|مميزات"),
                "day": _rx(r"restaurant|cafe|hotel|resort|shop|store|city|travel|tour\w*|gym|salon|clinic|farm", r"مطعم|كافيه|فندق|محل|مدينه|سفر|رحله|جيم|صالون|عياده|مزرعه"),
                "one_object": _rx(r"product|bottle|shoe\w*|sneaker\w*|car|phone|burger|single|one", r"منتج|زجاجه|جزمه|عربيه|موبايل|برجر")}


def shape(text: str) -> tuple:
    """The story shape for a brief: the user's own events first, else what the subject asks for."""
    if len(events(text)) >= 2:
        return SHAPES[0]
    said, name = plain(text), plain(brand(text))
    said = said.replace(name, " ") if name else said
    hits = {key: len({m.group(0) for m in rx.finditer(said)}) for key, rx in _SHAPE_WORDS.items()}
    best = max(hits, key=hits.get)
    return next(s for s in SHAPES if s[0] == (best if hits[best] else "one_object"))


def plan(text: str, seconds: float = 0) -> list[tuple[str, float]]:
    """The user's events as shots with their share of the time; the last place is the brand's."""
    found = events(text)
    if len(found) < 2:
        return []
    seconds = seconds or max(8, min(30, 3.2 * (len(found) + 1)))
    weight = [.8, *[1.0 + .15 * (i == len(found) - 2) for i in range(1, len(found))], 1.1]   # the opening is short, the last event and the ending breathe
    first = min(3.0, seconds * weight[0] / sum(weight))   # a hook that takes longer is skipped
    rest = (seconds - first) / sum(weight[1:])
    return [(e, round(first if i == 0 else rest * w, 1)) for i, (e, w) in enumerate(zip([*found, f"{brand(text) or 'the brand'} stands in what is left: name, one line, one thing to do"], weight))]


def direct(text: str, seconds: float = 0) -> list[str]:
    """Alpha's story direction for a new film, a few lines for the agent's brief."""
    key, name, when, how = shape(text)
    found, flat = plan(text, seconds), bool(FLAT.search(plain(text)))
    out = [f"Story shape: {name} ({when}): {how}.",
           "Concept test, before any shot: one sentence, “[this thing] wants or does X, but Y, so Z”. If a competitor could use it unchanged, it is not an idea yet: put in something only this brand has. Each shot must happen BECAUSE of the one before; if “and then” fits between two shots, cut one."]
    if found:
        out.append("Shots, from the user's own words and in their order; add light, lens and sound, never swap them for a template: " + " | ".join(
            f"s{i} {s:g}s: {e[:130]}" + (f" → {t['tool'].split(',')[0].split(' over ')[0]}" if i <= len(found) - 1 and (t := tool(e, flat))["kind"] else "") for i, (e, s) in enumerate(found, 1)) + ".")
    total = seconds or sum(s for _, s in found) or 15
    out.append(f"Script: at most {int(total * 2.2)} spoken words in {total:g}s and 7 on screen in one shot; the words say what the picture cannot. No number, prize or claim that is not in the brief or a source. "
               + ("" if found else "For a new film call studio_swarm with \"task\":\"ideas\" first: six free writers in seconds, judged, and the best one comes back as a full script."))
    return out


def tools_line(text: str) -> str:
    """Which tool for what in this brief, for the agent's first step."""
    flat, seen = bool(FLAT.search(plain(text))), {}
    for part in events(text) or re.split(r"[.,;\n،]", text):
        t = tool(part, flat)
        if t["kind"] and t["kind"] not in seen and t["kind"] != "sound":
            seen[t["kind"]] = t
    if not seen:
        return ""
    return "Tools for this film: " + " | ".join(f"{k}: {t['tool']} ({t['why']})" for k, t in list(seen.items())[:5]) + "."


# ---------- the writers' room ----------
ANGLES = [("the object", "Follow one small physical thing. It never leaves the frame. Everything is told by what happens to it."),
          ("the tension", "Something is wrong or missing in the first two seconds, and the viewer feels it before any word explains it."),
          ("the physics", "Weight, heat, impact, light: one real physical event carries the whole film and its last state becomes the brand's picture."),
          ("the contrast", "Two things that do not belong together in one frame. The film is how they come to fit."),
          ("the trace", "Never show people. Show what they leave, touch, open or finish, and let the viewer imagine them."),
          ("the turn", "The viewer is sure what they are looking at. At two thirds of the film they find out they were wrong."),
          ("the rhythm", "One action repeats on a beat, each time bigger or closer, until it breaks."),
          ("the truth", "Say the one plain, slightly uncomfortable truth about this product that competitors avoid, and prove it in one picture.")]
_WRITER = """You write short films for brands. Write ONE film for the brief, only from this angle: {angle}
Rules: one idea that no competitor could use unchanged. Every event the user names must be in it, in their order. Each shot happens because of the one before. First shot: 3 seconds or less, the event itself, never a logo. At most 7 words on screen in a shot and {words} spoken words in all. Never invent a number, price, prize or claim. No worn phrases (elevate, unleash, next level, where X meets Y). Write on-screen words and script in the language of the brief. Everything must be buildable with 3D objects, real physics (falling, pouring, piling, cloth, steam), light, text and the real logo; no actors, no liquid splashes.
Answer with JSON only: {{"title":"","concept":"one sentence: X wants or does ..., but ..., so ...","shots":[{{"id":"s1","seconds":2.5,"purpose":"hook|problem|value|proof|transition|cta","visual":"the thing, where it stands, what it does, lens and light","animation":"what moves, from where to where","on_screen":"","script":"","sound":""}}]}}
Use {count} shots, {seconds:g} seconds in all."""
_JUDGE = """You are a creative director choosing ONE film for the brief. Look for: (1) only this brand could make it, (2) a stranger understands it with the sound off, (3) something really happens and surprises, (4) it does what the brief asks. Length and polish do not count.
Answer with JSON only: {"order":["best id", "second", ...all ids],"why":"one sentence on the winner","fix":"the one thing that would make the winner better"}"""


def _json(text: str) -> dict:
    text = re.sub(r"<think>.*?</think>", "", str(text or ""), flags=re.S)
    start, end = text.find("{"), text.rfind("}")
    if not 0 <= start < end:
        return {}
    text = text[start:end + 1]
    try:
        return json.loads(text)
    except ValueError:   # quotes left open inside a sentence, a comma too many: small models do this often
        out, inside = [], False
        for i, c in enumerate(text):
            if c == '"' and text[i - 1:i] != "\\":
                before, after = text[:i].rstrip()[-1:], text[i + 1:].lstrip()[:1]
                if inside and after not in (",", "}", "]", ":") or not inside and before not in ("{", "[", ",", ":"):
                    out.append("'")
                    continue
                inside = not inside
            out.append(" " if inside and c in "\r\n\t" else c)
        return json.loads(re.sub(r",\s*([}\]])", r"\1", "".join(out)))


def _ask(system: str, user: str, warm: float, wait: float = 75) -> dict:
    """One free answer as JSON; tried twice, then {}."""
    import omni_swarm

    for _ in range(2):
        name = omni_swarm.free_model()
        if not name:
            return {}
        try:
            said = omni_swarm._post(omni_swarm.PROXY, {"model": name, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}], "max_tokens": 6000, "temperature": warm}, wait)
            if found := _json(said.get("content")):
                return found
        except Exception:  # noqa: BLE001 - one writer less; the room goes on
            time.sleep(1)
    return {}


def _board(found: dict) -> dict:
    """A writer's answer as a storyboard that can be measured; {} when it is not one."""
    shots = [s for s in found.get("shots") or [] if isinstance(s, dict) and s.get("visual")]
    for i, s in enumerate(shots, 1):
        s["id"] = f"s{i}"
        try:
            s["seconds"] = min(15.0, max(.5, float(s.get("seconds") or 2.5)))
        except (TypeError, ValueError):
            s["seconds"] = 2.5
    return {"title": str(found.get("title") or "")[:120], "concept": str(found.get("concept") or "")[:600], "shots": shots} if len(shots) > 1 and found.get("concept") else {}


def room(brief: str, seconds: float = 0, crew: int = 6, ask=_ask, cancelled=None) -> dict:
    """{"best": board, "others": [...], "why", "fix", "scores", "seconds"}: several free writers at once, three judges, one correction."""
    began, crew = time.time(), int(min(len(ANGLES), max(2, crew)))
    found = plan(brief, seconds)
    seconds = seconds or round(sum(s for _, s in found)) or 15
    count = max(3, min(9, len(found) or round(seconds / 2.8)))
    job = {"words": int(seconds * 2.2), "count": count, "seconds": seconds}
    asked = f"The brief:\n{brief[:3000]}" + ("\n\nThe user's events, in order: " + "; ".join(e for e, _ in found[:-1]) if found else "")
    with ThreadPoolExecutor(crew) as pool:
        written = list(pool.map(lambda a: _board(ask(_WRITER.format(angle=f"{a[0]}. {a[1]}", **job), asked, .9)), ANGLES[:crew]))
    boards = {f"film-{i + 1}": {**b, "angle": ANGLES[i][0], "score": score(b, brief)} for i, b in enumerate(written) if b}
    if not boards:
        return {"best": {}, "others": [], "why": "no free writer answered", "fix": "", "scores": {}, "seconds": round(time.time() - began, 1)}
    short = sorted(boards, key=lambda k: -boards[k]["score"])[:5]
    votes, why, fix = {k: 0.0 for k in short}, "", ""
    if len(short) > 1 and not (cancelled and cancelled()):
        def judge(seed: int) -> dict:
            mixed = random.Random(seed).sample(short, len(short))   # every judge reads them in another order: the first one read has an advantage
            films = "\n\n".join(f"{k}: {boards[k]['concept']}\n" + "\n".join(f"  {s['seconds']:g}s {str(s.get('visual'))[:220]} | on screen: {s.get('on_screen') or '-'}" for s in boards[k]["shots"]) for k in mixed)
            return ask(_JUDGE, f"{asked}\n\nThe films:\n{films}", .3)
        with ThreadPoolExecutor(3) as pool:
            said = list(pool.map(judge, range(3)))
        for s in said:
            order = [k for k in dict.fromkeys(map(str, s.get("order") or [])) if k in votes]
            for place, k in enumerate(order):
                votes[k] += len(short) - place
    total = {k: votes[k] * 10 / max(1, 3 * len(short)) + boards[k]["score"] / 20 for k in short}   # judges up to 10, measured faults up to 5
    best = max(total, key=total.get)
    if len(short) > 1:
        mine = [s for s in said if (s.get("order") or [None])[0] == best]
        why, fix = (str(mine[0].get(k) or "")[:300] for k in ("why", "fix")) if mine else ("", "")
    film = boards[best]
    wrong = faults(film, brief)
    if (wrong or fix) and not (cancelled and cancelled()):   # the writer corrects it once; kept only when it measures no worse
        again = _board(ask(_WRITER.format(angle=f"{film['angle']}. Keep this film and its idea; only correct what the editor sends back.", **job),
                           f"{asked}\n\nYour film:\n{json.dumps({k: film[k] for k in ('title', 'concept', 'shots')}, ensure_ascii=False)}\n\nThe editor sends back:\n- " + "\n- ".join([*wrong[:6], *([fix] if fix else [])]), .5))
        if again and score(again, brief) >= film["score"]:
            film = {**again, "angle": film["angle"], "score": score(again, brief)}
    for s in film["shots"]:
        s["make_with"] = tool(" ".join(str(s.get(k) or "") for k in ("visual", "animation")))["tool"]
    return {"best": film, "others": [{k: boards[b][k] for k in ("angle", "title", "concept")} for b in sorted(short, key=lambda k: -total[k]) if b != best][:2],
            "why": why, "fix": fix, "scores": {k: round(v, 1) for k, v in total.items()}, "left": faults(film, brief), "writers": len(boards), "seconds": round(time.time() - began, 1)}


def told(found: dict) -> str:
    """The room's answer for the agent."""
    film = found["best"]
    if not film:
        return ("No free writer answered just now. Write it yourself: take three of these angles, one sentence each, keep the one only this brand could make.\n"
                + "\n".join(f"- {a}: {how}" for a, how in ANGLES[:6]))
    return "\n".join([f"{found['writers']} writers, 3 judges, {found['seconds']:g}s, no paid tokens. Chosen ({film['angle']}): {film['title']}", f"Concept: {film['concept']}",
                      *([f"Why: {found['why']}"] if found["why"] else []),
                      "Shots, ready for studio_story (add lighting and your research notes; correct anything that does not fit the brand files):",
                      json.dumps(film["shots"], ensure_ascii=False),
                      *(["Still to fix: " + " ".join(found["left"][:4])] if found.get("left") else []),
                      *([f"Also good ({o['angle']}): {o['title']}: {o['concept']}" for o in found["others"]]),
                      "If the user wants to choose, show them the three concepts in one line each before building."])


if __name__ == "__main__":
    import sys

    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:] == ["learn"]:
        print(json.dumps(learn(), indent=1))
    elif sys.argv[1:2] == ["room"]:
        print(told(room(" ".join(sys.argv[2:]))))
    else:
        said = " ".join(sys.argv[1:])
        print("\n".join([*direct(said), tools_line(said)]))
