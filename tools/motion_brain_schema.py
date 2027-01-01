"""The motion brain's vocabulary, file formats and validator. Knowledge lives in .orion/brain/motion/.

    python tools/motion_brain_schema.py            check every file that exists
    python tools/motion_brain_schema.py styles_a   check one file (name without .json)

Files
  styles_a/b/c.json              {"styles": [STYLE, ...]}
  kinds_a.json, kinds_b.json     {"kinds": [KIND, ...]}     what each type of video needs
  know_a ... know_d, know_g.json {"topics": [TOPIC, ...]}   the editor's and director's craft, basic to pro (g by Gemini, h: brand films in 3D, i: materials, light and render)
  typography.json                {"recipes": [RECIPE, ...]}
  craft.json                     {"three_d": [CRAFT, ...], "film": [...], "transitions": [...], "sound": [...]}
  briefs_a ... briefs_g.json     {"briefs": [BRIEF, ...]}   what the model learns from (g was written by Gemini)
  labels.json                    {"labels": {text: {"kind", "job"}}}   added later to the first briefs
  briefs_test.json, briefs_test2.json   {"briefs": [BRIEF, ...]}   written separately, never trained on

STYLE   id (STYLES), name, name_ar, summary, use_for [str], avoid_for [str], seconds [lo, hi], shot_seconds [lo, hi],
        palette {"mood": PALETTES, "background": hex, "text": hex, "accents": [hex, 1-3], "note": str},
        type {"families": [1-2 fonts], "arabic_families": [1-2 fonts], "hero_px": n, "support_px": n, "note": str}   sizes on a 1080 px wide frame
        type_recipes [1-4 of RECIPES], layout [str], motion {"ease": str, "stagger_frames": n, "transitions": [str], "note": str},
        depth (DEPTHS), pace (PACES), sound (SOUNDS), shots [{"purpose": str, "seconds": n, "what": str}, 3-8],
        pitfalls [str], sources [{"title", "url"}, at least 1]
RECIPE  id (RECIPES), name, feel, best_for [str], arabic "word" | "line" | "no" (how it may move Arabic: never letter by letter),
        omni {"anim", "animOut", "by", "animTime", "stagger", optional "loop", "keys" {prop: [[seconds from layer start, value], ...]}, "fx" [{"type", "v"}]},
        hold_seconds [lo, hi], how str, pitfalls [str], sources
CRAFT   id (lower_snake), name, when str, how [steps], light str, camera str, seconds [lo, hi], sound str, pitfalls [str], sources
KIND    id (KINDS), name, name_ar, summary, goal, seconds [lo, hi], frame [1-3 of "9:16" "16:9" "1:1" "4:5"],
        structure [{"beat", "share": part of the length 0-1, "what"}, 3-8, shares add up to 1], needs [what the user must supply],
        ask [1-3 questions worth asking before building], styles [2-5 STYLES, best first], recipes [1-4 RECIPES],
        routes [1-4 ROUTES, best first], route_note, captions str, sound_note str, pitfalls [str], sources
TOPIC   id (lower_snake), area (AREAS), level "basic" | "advanced" | "pro", name, when str, how [2-10 steps],
        numbers [concrete values: frames, seconds, degrees, mm, LUFS, curves...], tools [how in Omni, Blender, After Effects, Resolve, ffmpeg...],
        pitfalls [str], sources (a web page, or "teacher:NAME" for knowledge a teacher model gave)
BRIEF   text, lang "en" | "ar", job (JOBS), kind (KINDS) when it is about a video, and for a new or restyled video:
        style (STYLES), also [other acceptable STYLES], recipe (RECIPES), palette (PALETTES), pace, depth, sound
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / ".orion" / "brain" / "motion"

STYLES_A = {
    "kinetic_type": "words are the picture; big type cut to the beat",
    "swiss_editorial": "poster-like grid, huge clean type, strong colour blocks",
    "luxury_minimal": "slow, dark or cream, serif, lots of space, one object",
    "saas_ui": "app screens, cursors, cards and charts moving in a clean space",
    "glassmorphism": "frosted glass panels, soft light, blurred colour behind",
    "product_hero_3d": "one real 3D product, studio light, camera moves, exploded view",
    "isometric_3d": "small 3D worlds seen from a fixed angle, systems and processes",
    "soft_clay_3d": "rounded, matte, friendly 3D shapes and characters",
    "liquid_abstract_3d": "fluid, chrome or glass forms that melt and morph",
    "neon_cyber": "dark, glowing lines, HUD, glitch, gaming and tech",
    "retro_vhs": "80s-90s tape, scanlines, faded colour, nostalgia",
    "y2k_chrome": "chrome type, stars, blobs, playful early-2000s pop",
}
STYLES_B = {
    "paper_collage": "cut paper, torn edges, photos and texture, stop-motion timing",
    "hand_drawn": "doodles, sketch lines, boil, whiteboard or notebook",
    "flat_explainer": "flat vector shapes and people that explain an idea",
    "data_infographic": "numbers, charts and maps that build and compare",
    "listicle_cards": "numbered tips on stacked or swiped cards",
    "documentary_news": "archive photos, maps, highlighted text, Vox-like explanation",
    "cinematic_trailer": "film look, wide shots, slow push, big sound, short title lines",
    "logo_reveal": "a short sting that builds or uncovers a mark",
    "gradient_aura": "soft moving gradients, grain, calm modern type",
    "arabic_calligraphic": "Arabic lettering or geometric pattern is the hero",
    "cartoon_character": "characters that act: squash, stretch, expression",
    "eye_guide_flow": "one dot, line or shape leads the eye through one unbroken move",
}
STYLES_C = {
    "anime_cel": "Japanese-animation look: cel shading, speed lines, dramatic stills, impact frames",
    "pixel_8bit": "pixel art and old game screens, blocky type, stepped motion",
    "low_poly": "faceted 3D landscapes and objects with flat-shaded triangles",
    "stop_motion": "real or modelled objects moved frame by frame: clay puppets, food, toys on a table",
    "comic_halftone": "comic panels, ink outlines, halftone dots, speech bubbles",
    "watercolor_ink": "paint and ink that bleed and bloom on paper",
    "mixed_media_live": "filmed people or places with drawn lines, stickers and type on top",
    "surreal_dream": "impossible scenes, morphing places, dream logic",
    "film_noir": "black and white, hard shadows, blinds, smoke, mystery",
    "dark_horror": "dread: near-black, flicker, decay, sudden hits",
    "ugc_lofi": "phone-shot, native captions, unpolished and honest",
    "clean_corporate": "tidy brand colours, simple bars, people and offices, safe and clear",
    "photo_parallax": "still photos split into layers with slow 2.5D camera moves",
    "particle_data_tech": "particles, point clouds, networks and grids of light that form things",
    "op_art_pattern": "repeating geometric pattern, optical illusion, endless loops",
    "cinematic_live_action": "graded real footage: natural light, lens character, little graphics",
}
STYLES = {**STYLES_A, **STYLES_B, **STYLES_C}   # the order is the model's: only ever add at the end
KINDS_A = {
    "promo_ad": "sells an offer, a shop or a brand", "product_demo": "shows a physical product and what it does",
    "app_demo": "shows software or a website at work", "explainer": "explains one idea, service or process",
    "tutorial_howto": "teaches a skill step by step, recipes for making included", "listicle": "counted tips, facts or picks",
    "testimonial": "a customer or patient says what changed", "podcast_clip": "a captioned cut from a podcast or long talk",
    "talking_head": "one person speaks to camera", "interview": "questions and answers, two people or more",
    "event_recap": "what happened at an event", "event_invite": "announces or invites to something with a date",
    "wedding": "wedding, engagement or family celebration film", "travel_vlog": "a place, a trip, a day in a life",
    "real_estate": "a home, building or interior to sell or rent", "food": "dishes, a menu or a restaurant",
    "fashion_lookbook": "clothes, jewellery, beauty looks", "music_video": "pictures for a whole song",
}
KINDS_B = {
    "lyric_video": "the words of a song, poem or recitation on screen", "visualizer": "abstract pictures that react to sound",
    "short_film": "a story with characters and scenes", "trailer": "teases a film, book, game, course or launch",
    "documentary": "a true story told with evidence", "news_report": "news, a bulletin or a quick update",
    "sports_highlight": "best moments of a match or athlete", "gaming_montage": "gameplay moments, stream intros",
    "logo_intro": "a logo sting, channel intro or outro", "social_greeting": "holiday, birthday, thanks or condolence wishes",
    "data_report": "results, a survey, a year in numbers", "corporate_profile": "who a company is and what it stands for",
    "training_safety": "staff training, safety or onboarding rules", "kids_story": "stories, songs and lessons for children",
    "loop_background": "a seamless loop for a stage, screen, wallpaper or stream", "before_after": "a change shown side by side or in sequence",
    "recruitment": "a job opening or a reason to join", "charity_psa": "a cause, a donation appeal or public awareness",
}
KINDS = {**KINDS_A, **KINDS_B}
JOBS = {
    "create": "make a new video from an idea, a script, a product or a song",
    "edit_footage": "cut, join, clean, caption or colour clips the user already has",
    "animate_asset": "bring one still thing to life: a photo, logo, drawing, poster or model",
    "restyle_copy": "rebuild or restyle from a reference video, or turn one video into another look",
    "fix_change": "change something in the video being worked on now",
    "export_convert": "size, format, compress, loop, split for platforms, render",
    "ask_question": "wants advice, an explanation, a price or ideas, nothing built yet",
    "not_video": "is not about video at all",
}
AREAS = {
    "editing_montage": "cutting, montage, rhythm, continuity, J and L cuts, match cuts",
    "short_form": "reels, shorts, hooks, retention, captions, platform rules",
    "long_form": "YouTube and long videos: structure, chapters, A-roll and B-roll, pacing",
    "storytelling": "story structure, beats, character, tension, scripts",
    "color_grading": "correction, scopes, grading looks, LUTs, skin tones",
    "lighting": "light for film and 3D: key, fill, rim, motivated, HDRI, mood",
    "effects_compositing": "keying, tracking, masks, glows, particles, blend modes",
    "keyframes_graphs": "keyframes, easing, bezier and graph editor, animation principles, smoothness",
    "typography_text": "type on screen: hierarchy, kinetic type, captions, Arabic",
    "three_d_motion": "3D modeling, materials, rendering, product and explainer 3D",
    "three_d_film": "3D characters and films: blocking, rigging, acting, layout",
    "filmmaking_camera": "lenses, shot sizes, composition, camera moves, coverage",
    "sound_music": "sound design, music edit, loudness, ducking, sync",
}
ROUTES = {
    "omni": "Omni Studio: layered motion graphics, type, 3D parts, sound, built and exported in Orion",
    "timeline_editor": "the video editor: cuts, titles, colour and sound on the user's own clips",
    "blender": "Blender: real 3D models, physics, cameras and light",
    "after_effects": "After Effects, when it is installed and the user asks for it or needs the project file",
    "reverse_video": "rebuilds a reference video as editable layers",
    "user_films": "needs real footage the user must film or supply; Orion gives the shot list, then edits",
    "ai_video": "needs generated live-action clips from a service the user chooses and has access to",
}
RECIPES = {
    "blur_rise": "comes up out of a blur", "word_pop": "each word pops with a small overshoot", "line_mask_rise": "lines slide up from behind an edge",
    "typewriter": "typed out", "decode_scramble": "random signs settle into words", "wave_float": "gentle wave through the text",
    "flip_cards": "words flip like cards", "tracking_spread": "spacing opens or closes", "scale_slam": "huge, then slams to size",
    "stack_build": "lines stack into a block", "highlight_swipe": "a marker or box sweeps behind a key word", "count_up": "a number runs to its value",
    "drop_bounce": "falls and bounces", "spin_in": "turns into place", "outline_fill": "outline first, then filled", "light_sweep": "light passes over the letters",
    "glitch_hit": "breaks up for a few frames on a beat", "depth_push": "type in 3D space, camera moves through", "echo_repeat": "copies trail behind the word",
    "word_swap": "one word in a fixed line changes",
}
PALETTES = ("dark_luxury", "warm_earth", "clean_light", "neon_night", "pastel_soft", "bold_primary", "mono_contrast", "tech_blue", "nature_green", "retro_faded")
PACES = ("calm", "medium", "fast")
DEPTHS = ("flat", "layered", "full_3d")
SOUNDS = ("cinematic_rise", "minimal_pulse", "trap_hits", "lofi_warm", "electronic_drive", "orchestral", "playful_pluck", "ambient_air")
FILES = ("styles_a", "styles_b", "typography", "craft", "briefs_a", "briefs_b", "briefs_test",
         "styles_c", "kinds_a", "kinds_b", "briefs_c", "briefs_d", "briefs_e", "briefs_f", "briefs_g", "briefs_test2")
KNOW = ("know_a", "know_b", "know_c", "know_d", "know_e", "know_g", "know_h", "know_i", "know_n")
FILES += KNOW
OLD_BRIEFS = ("briefs_a", "briefs_b", "briefs_test")   # written before kinds and jobs existed
_HEX = re.compile(r"#[0-9a-fA-F]{6}")
_SNAKE = re.compile(r"[a-z][a-z0-9_]{2,40}")


def load(name: str) -> dict:
    return json.loads((FOLDER / f"{name}.json").read_text(encoding="utf-8"))


def _pair(value, low: float, high: float) -> bool:
    return (isinstance(value, list) and len(value) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value)
            and low <= value[0] <= value[1] <= high)


def _words(value, least: int = 1) -> bool:
    return isinstance(value, list) and len(value) >= least and all(isinstance(v, str) and v.strip() for v in value)


def _sources(value) -> bool:
    return isinstance(value, list) and bool(value) and all(
        isinstance(s, dict) and str(s.get("title") or "").strip() and re.match(r"https?://|template:|teacher:", str(s.get("url") or "")) for s in value)


def _style(s: dict, bad) -> None:
    for key in ("name", "name_ar", "summary"):
        bad(isinstance(s.get(key), str) and s[key].strip(), f"{key} is missing")
    for key in ("use_for", "avoid_for", "layout", "pitfalls"):
        bad(_words(s.get(key)), f"{key} must be a list of words")
    bad(_pair(s.get("seconds"), 2, 180), "seconds must be [lo, hi]")
    bad(_pair(s.get("shot_seconds"), .2, 30), "shot_seconds must be [lo, hi]")
    p = s.get("palette") or {}
    accents = p.get("accents") or []
    bad(p.get("mood") in PALETTES, "palette.mood is not in PALETTES")
    bad(1 <= len(accents) <= 3 and all(_HEX.fullmatch(str(c)) for c in [p.get("background"), p.get("text"), *accents]), "palette colours must be #rrggbb, 1-3 accents")
    t = s.get("type") or {}
    bad(_words(t.get("families")) and _words(t.get("arabic_families")), "type.families and type.arabic_families are needed")
    bad(isinstance(t.get("hero_px"), (int, float)) and 72 <= t["hero_px"] <= 500, "type.hero_px must be 72-500")
    bad(isinstance(t.get("support_px"), (int, float)) and 40 <= t["support_px"] <= 120, "type.support_px must be 40-120")
    recipes = s.get("type_recipes") or []
    bad(1 <= len(recipes) <= 4 and set(recipes) <= set(RECIPES), "type_recipes must be 1-4 of RECIPES")
    m = s.get("motion") or {}
    bad(isinstance(m.get("ease"), str) and isinstance(m.get("stagger_frames"), (int, float)) and _words(m.get("transitions")), "motion needs ease, stagger_frames, transitions")
    bad(s.get("depth") in DEPTHS and s.get("pace") in PACES and s.get("sound") in SOUNDS, "depth, pace or sound is not allowed")
    shots = s.get("shots") or []
    bad(3 <= len(shots) <= 8 and all(isinstance(x, dict) and x.get("purpose") and x.get("what") and isinstance(x.get("seconds"), (int, float)) for x in shots), "shots needs 3-8 of purpose, seconds, what")
    bad(_sources(s.get("sources")), "sources needs a title and url")


def _recipe(r: dict, bad) -> None:
    import omni

    for key in ("name", "feel", "how"):
        bad(isinstance(r.get(key), str) and r[key].strip(), f"{key} is missing")
    bad(_words(r.get("best_for")) and _words(r.get("pitfalls")), "best_for and pitfalls are needed")
    bad(r.get("arabic") in ("word", "line", "no"), "arabic must be word, line or no")
    bad(_pair(r.get("hold_seconds"), .1, 20), "hold_seconds must be [lo, hi]")
    o = r.get("omni") or {}
    bad(o.get("anim") in omni.TEXT_ANIMS and o.get("animOut") in omni.TEXT_ANIMS, "omni.anim or animOut is not an Omni text animation")
    bad(o.get("by") in ("letter", "word", "line") and o.get("loop", "none") in omni.LOOPS, "omni.by or loop is wrong")
    bad(isinstance(o.get("animTime"), (int, float)) and .05 <= o["animTime"] <= 10 and isinstance(o.get("stagger"), (int, float)) and 0 <= o["stagger"] <= 2, "omni.animTime or stagger is out of range")
    for prop, keys in (o.get("keys") or {}).items():
        bad(prop in omni.ANIMATED and isinstance(keys, list) and all(isinstance(k, list) and len(k) == 2 for k in keys), f"omni.keys.{prop} is not an animated Omni field")
    known = omni.effects()
    for fx in o.get("fx") or []:
        bad(fx.get("type") in known, f"effect {fx.get('type')} does not exist in Omni")
    bad(_sources(r.get("sources")), "sources needs a title and url")


def _craft(c: dict, bad) -> None:
    bad(bool(_SNAKE.fullmatch(str(c.get("id") or ""))), "id must be lower_snake")
    for key in ("name", "when", "light", "camera", "sound"):
        bad(isinstance(c.get(key), str) and c[key].strip(), f"{key} is missing")
    bad(_words(c.get("how"), 2) and _words(c.get("pitfalls")), "how needs 2 steps or more, and pitfalls")
    bad(_pair(c.get("seconds"), .05, 180), "seconds must be [lo, hi]")
    bad(_sources(c.get("sources")), "sources needs a title and url")


def _kind(k: dict, bad) -> None:
    for key in ("name", "name_ar", "summary", "goal", "route_note", "captions", "sound_note"):
        bad(isinstance(k.get(key), str) and k[key].strip(), f"{key} is missing")
    bad(_pair(k.get("seconds"), 1, 3600), "seconds must be [lo, hi]")
    bad(_words(k.get("needs")) and _words(k.get("pitfalls")) and _words(k.get("ask")) and len(k["ask"]) <= 3, "needs, pitfalls and 1-3 ask are needed")
    for key, known, most in (("frame", ("9:16", "16:9", "1:1", "4:5"), 3), ("styles", STYLES, 5), ("recipes", RECIPES, 4), ("routes", ROUTES, 4)):
        bad(_words(k.get(key)) and len(k[key]) <= most and set(k[key]) <= set(known), f"{key} must be 1-{most} known ids")
    beats = k.get("structure") or []
    good = 3 <= len(beats) <= 8 and all(isinstance(x, dict) and x.get("beat") and x.get("what") and isinstance(x.get("share"), (int, float)) for x in beats)
    bad(good and abs(sum(x["share"] for x in beats) - 1) < .02, "structure needs 3-8 of beat, share, what, with shares adding up to 1")
    bad(_sources(k.get("sources")), "sources needs a title and url")


def _topic(t: dict, bad) -> None:
    bad(bool(_SNAKE.fullmatch(str(t.get("id") or ""))), "id must be lower_snake")
    bad(t.get("area") in AREAS and t.get("level") in ("basic", "advanced", "pro"), "area or level is not allowed")
    for key in ("name", "when"):
        bad(isinstance(t.get(key), str) and t[key].strip(), f"{key} is missing")
    bad(_words(t.get("how"), 2) and len(t["how"]) <= 10, "how needs 2-10 steps")
    for key in ("numbers", "tools", "pitfalls"):
        bad(_words(t.get(key)), f"{key} must be a list of words")
    bad(_sources(t.get("sources")), "sources needs a title and url")


def _new_brief(b: dict, bad) -> None:
    """Briefs since kinds and jobs: a fix or a question may leave the look out, a new video may not."""
    bad(isinstance(b.get("text"), str) and 2 <= len(b["text"].strip()) <= 1200, "text must be 2-1200 characters")
    bad(b.get("job") in JOBS, "job is not in JOBS")
    bad(b.get("kind") in KINDS or b.get("kind") is None and b.get("job") != "create", "kind is not in KINDS")
    if b.get("job") == "create" or b.get("style"):
        _brief(b, bad, least=2)
    else:
        bad(b.get("lang") in ("en", "ar"), "lang must be en or ar")


def _brief(b: dict, bad, least: int = 8) -> None:
    bad(isinstance(b.get("text"), str) and len(b["text"].strip()) >= least, "text is too short")
    bad(b.get("lang") in ("en", "ar"), "lang must be en or ar")
    bad(b.get("lang") != "ar" or bool(re.search(r"[\u0600-\u06ff]", str(b.get("text")))), "an ar brief must be written in Arabic")
    bad(b.get("style") in STYLES and set(b.get("also") or []) <= set(STYLES), "style or also is not in STYLES")
    bad(b.get("recipe") in RECIPES, "recipe is not in RECIPES")
    bad(b.get("palette") in PALETTES and b.get("pace") in PACES and b.get("depth") in DEPTHS and b.get("sound") in SOUNDS, "palette, pace, depth or sound is not allowed")


def problems(name: str) -> list[str]:
    found: list[str] = []
    try:
        data = load(name)
    except (OSError, ValueError) as exc:
        return [f"{name}: cannot be read: {exc}"]

    def each(items, check, key="id", needed=()):
        seen = set()
        for i, item in enumerate(items or []):
            label = str(item.get(key) or i)[:50 if key == "id" else 200]
            check(item, lambda ok, text, label=label: None if ok else found.append(f"{name} {label}: {text}"))
            if label in seen:
                found.append(f"{name} {label}: twice")
            seen.add(label)
        found.extend(f"{name}: {x} is missing" for x in needed if x not in seen)
        found.extend(f"{name}: {x} is not a known id" for x in seen if needed and x not in needed)

    if name.startswith("styles"):
        each(data.get("styles"), _style, needed={"styles_a": STYLES_A, "styles_b": STYLES_B, "styles_c": STYLES_C}[name])
    elif name in KNOW:
        each(data.get("topics"), _topic)
        if len(data.get("topics") or []) < 20:
            found.append(f"{name}: needs 20 topics or more")
    elif name.startswith("kinds"):
        each(data.get("kinds"), _kind, needed=KINDS_A if name == "kinds_a" else KINDS_B)
    elif name == "typography":
        each(data.get("recipes"), _recipe, needed=RECIPES)
    elif name == "craft":
        for part, least in (("three_d", 10), ("film", 10), ("transitions", 10), ("sound", 8)):
            each(data.get(part), _craft)
            if len(data.get(part) or []) < least:
                found.append(f"craft.{part}: needs {least} or more")
    else:
        each(data.get("briefs"), _brief if name in OLD_BRIEFS else _new_brief, key="text")
    return found


def main(args: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    names = args or [n for n in FILES if (FOLDER / f"{n}.json").is_file()]
    found = [p for n in names for p in problems(n)]
    print("\n".join(found[:60]) or f"OK: {', '.join(names) or 'no files yet'}")
    return bool(found)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
