"""Still design for Orion Alpha: is a poster, logo, thumbnail or post being asked for, and what each needs. The looks and craft stay in motion_brain."""
from __future__ import annotations

import re

# id: (English words, Arabic words after unified_brain_router._plain, frame, how to work)
STILLS = {
    "thumbnail": (r"thumbnails?", r"ثامبنيل|ثمبنيل|ثمبنيلز|صوره مصغره|الصوره المصغره",
                  "1280x720; keep the lower right corner empty, the play time sits there.",
                  "one face or object filling half the frame, three to five words at most, strong light against a plain ground; check it at 168 px wide."),
    "business_card": (r"(?:business|visiting|name) cards?|letterheads?", r"(?:كارت|كروت|بطاقه|بطاقات) (?:شخصي\w*|عمل|بيزنس|فيزيت)|بيزنس كارد",
                      "85x55 mm plus 3 mm bleed on every side, 300 dpi, text at least 5 mm from the edge.",
                      "name first, then role, then at most four contact lines; the mark alone on the other side; no text under 7 pt."),
    "logo": (r"logos?|logotypes?|wordmarks?|monograms?|brand ?marks?|app icons?", r"لوجو|لوجوهات|شعار|شعارات|ايقونه تطبيق",
             "square vector artboard (SVG), with clear space of a quarter of the mark's height around it.",
             "three different ideas as plain black shapes first, then one refined; colour last. It must hold at 24 px, in one colour and on dark and light. Draw it as shapes, never as a generated picture."),
    "brand_identity": (r"brand(?:ing| identity| guidelines?| book)|visual identity|corporate identity", r"هويه(?: بصريه| تجاريه)?|براندنج|دليل الهويه",
                       "pages of 1920x1080 or A4, one subject each.",
                       "settle the mark, then two to five colours with exact values and contrast, one type pair with Arabic, one picture style, and show them on three real uses."),
    "packaging": (r"packag(?:e|es|ing) designs?|packaging|product labels?|(?:box|bottle|can|pouch) designs?", r"تغليف|عبوه|عبوات|ليبل|علبه",
                  "the printer's die line at true size plus 3 mm bleed; ask for it before the final art.",
                  "product name readable at two metres, one thing that sets it apart, then the legal text in its own panel; show it on a 3D pack."),
    "social_post": (r"(?:social(?: media)?|instagram|insta|facebook|fb) (?:posts?|stor(?:y|ies)|designs?|graphics?|ads?|carousels?|creatives?|feeds?)|carousels?|(?:linkedin|twitter|x|post) designs?",
                    r"(?:بوست|بوستات|ستوري|كاروسيل|منشور|منشورات|سوشيال ميديا|سوشيال)",
                    "1080x1350 for a post or carousel, 1080x1920 for a story with the top 250 px and bottom 340 px free of text.",
                    "one message, one picture, one call to act; the headline reads in two seconds on a phone; a carousel keeps one grid and gives each card one point."),
    "banner": (r"banners?|billboards?|roll-?ups?|(?:facebook|youtube|linkedin|twitter|book|album|magazine|podcast|channel|page|event) (?:covers?|headers?)|(?:cover|header) (?:designs?|images?|art)|(?:a|an|the|new) cover (?:for|of)",
               r"بانر|بنر|بانرات|يافطه|غلاف|اغلفه|كفر|رول ?اب",
               "take the exact size from where it will hang or be posted, and ask when it is not said; YouTube channel art is 2560x1440 with the text inside the middle 1546x423.",
               "one line and one picture, read from left to right (right to left in Arabic), nothing important near the edges, which are cropped on phones."),
    "flyer": (r"fl[iy]ers?|leaflets?|brochures?|pamphlets?|menus?|certificates?|invitations?|(?:greeting|wedding|invitation|birthday) cards?",
              r"فلاير|فلايرات|بروشور|بروشورات|مطويه|منيو|قائمه طعام|شهاده تقدير|دعوه|كارت (?:دعوه|فرح|معايده)|بطاقه (?:دعوه|معايده)",
              "A5 148x210 mm, or A4 210x297 mm for a menu or brochure, plus 3 mm bleed, 300 dpi.",
              "what, when, where and how in that order of size; group the details in one block on a grid; prices and dates line up."),
    "infographic": (r"infographics?", r"انفوجراف|انفوجرافيك|انفو جرافيك",
                    "1080x1920, or 1080 wide and as tall as five to seven sections need.",
                    "one claim as the title, the biggest number largest, one chart form for each kind of number, the source in small type at the end."),
    "poster": (r"posters?|album art|key visuals?|artworks?|t-?shirts?(?: designs?)?|stickers?|mock-?ups?|graphic designs?|wallpapers?", r"بوستر|بوسترات|ملصق|ملصقات|افيش|ستيكر\w*|موك ?اب|تيشيرت|تيشرت|(?:تصميم|تصاميم)(?: جرافيك)?",
               "1080x1350 on a screen, or A3 297x420 mm with 3 mm bleed at 300 dpi for print.",
               "one picture or one word fills most of it; three sizes of type only (title, line, details), each about twice the next; margins of at least 5% of the width."),
    "picture": (r"pictures?|images?|photos?|illustrations?|drawings?|portraits?|mascots?|tattoos?|(?:character|icon|pattern) designs?|(?<=draw )(?:me )?(?:a|an) (?!conclusion|line|card|comparison|parallel|blank|distinction|table|chart|graph|diagram|flow|plot)[a-z]+|(?:a|an|some|new) (?:[a-z]+ )?designs? (?:for|of)", r"صوره|صور|رسمه|رسومات|رسم توضيحي|لوحه",
                "1080x1350 upright, 1920x1080 wide or 1080x1080, whichever the place it is used in needs.",
                "name the subject, its place, the light (direction, softness, warmth), the lens and distance, then the look; leave room where words will go and add the words as real text, not inside the picture."),
}
_EN = {k: rf"(?:{v[0]})" for k, v in STILLS.items()}
_AR = {k: rf"(?<![\u0621-\u064a])[وف]?[بلك]?(?:ال|ل)?(?:{v[1]})(?:ات|ين|ي|نا)?(?![\u0621-\u064a])" for k, v in STILLS.items()}
_THING = {k: re.compile(rf"(?<![a-z0-9_]){_EN[k]}(?![a-z0-9_])|{_AR[k]}") for k in STILLS}
_ANY = re.compile("|".join(p.pattern for p in _THING.values()))
# what a program is made of, not a design: "a logo component", "the image upload"
_PART = re.compile(r"[\s-]*(?:components?|sessions?|notifications?|class(?:es)?|endpoints?|uploads?|uploader|urls?|fields?|functions?|buttons?|tables?|columns?|viewer|gallery|tags?|paths?|files?|folders?|formats?|"
                   r"patterns?|systems?|cards? game|recognition|classif\w+|detect\w*|process\w*|resiz\w*|loader|loading|slider|bar|items?|tokens?)\b")
_MAKE = re.compile(r"\b(?:make|making|create|creating|design|designing|redesign|draw|drawing|generate|produce|craft|illustrate|sketch|paint|build|prepare|need|want|give me|come up with|(?:concepts?|ideas?|options?) for|do (?:me |us )?an?|do)\b"
                   r"|(?<![\u0621-\u064a])(?:و|ف)?(?:ممكن |عايزك |عاوزك )?(?:[اتن]?عمل\w*|[اتن]?صمم\w*|تصميم|[اتن]?رسم\w*|عايز\w*|عاوز\w*|محتاج\w*|اريد|ابغي|ابي|حابب\w*|نفسي|سوي\w*|هات\w*|جهز\w*|طلع\w*)(?![\u0621-\u064a])")
_ASKS = re.compile(r"(?:what|who|when|where|why|which|is|are|does|did|was|explain|define|tell me|ما|ماذا|مين|امتي|فين|ليه|هل|يعني|ايه|اشرح)(?![a-z\u0621-\u064a])")
_BARE = re.compile(r"\s*(?:designs?|ideas?|concepts?|for|about|with|in|تصميم|افكار|عن|[لب][\u0621-\u064a]{3,})(?![a-z])")
_FOR = re.compile(r"\b(?:for|of|about|from|announcing|promoting|advertising)\b|(?:^|\s)(?:ل|لل|عن|بتاع\w*|من)[\u0621-\u064a]*")
_MOVES = re.compile(r"\b(?:moves?|moving(?! (?:compan|house|service|truck|boxes))|gifs?|spins?|spinning|rotat\w+)\b|(?<![\u0621-\u064a])(?:متحرك\w*|[ايبتن]?حرك\w*|[يبت]تحرك\w*)")
_INTO = re.compile(r"\b(?:into|that|which|moves?|then|and|as)\b|(?:^|\s)(?:يتحرك|بتتحرك|متحرك\w*|يتحول|وبعدين)")


def _first(text: str) -> tuple[str, re.Match] | None:
    """The first thing named that is a still design and not part of a program."""
    found = []
    for name, words in _THING.items():
        m = next((m for m in words.finditer(text) if not _PART.match(text, m.end())), None)
        if m:
            found.append((m.start(), list(STILLS).index(name), name, m))
    if not found:
        return None
    sure = [f for f in found if f[2] != "picture"]
    _, _, name, m = min(sure or found)
    return name, m


def asked(text: str) -> str:
    """Which still design the message asks for, '' when it asks for none: a video with a logo in it, code, a definition."""
    import unified_brain_router as router

    text = router._plain(text)
    thing = _first(text)
    if not thing:
        return ""
    name, at = thing
    if re.match(r"\s*(?:who|when|where)\b|\s*(?:مين|امتي|فين)(?![\u0621-\u064a])", text):
        return ""
    make = next((m for m in _MAKE.finditer(text) if m.start() <= at.start() and len(text[m.end():at.start()].split()) <= 8), None)
    code = router.CODE.search(text) or len(set(m.group(0) for m in router.MAYBE_CODE.finditer(text))) > 1
    near = make and len(text[make.end():at.start()].split()) <= 4
    if code and not (near and name != "picture" and not re.search(r"\b(?:the|this|that|my|our)\b", text[make.end():at.start()])):
        return ""
    if not make:
        start = len(text[:at.start()].split()) <= 4 and not _ASKS.match(text.strip())
        if name == "picture" and "design" not in at.group(0) or not start or not (_BARE.match(text, at.end()) or "design" in at.group(0) or len(text.split()) <= 4):
            return ""
    if make and name == "picture" and re.search(r"\b(?:of|from|with|in|for)\b", text[make.end():at.start()]):   # "a table of image sizes"
        return ""
    moving = next((m for words in (router.VIDEO, _MOVES) for m in words.finditer(text)
                   if words is _MOVES or text[m.end():at.start()].strip() or m.start() >= at.start() or m.group(0).startswith("anim")), None)   # not the film of "a film poster"
    if moving and moving.start() < at.start():
        return ""
    if moving:   # "a poster for our film" is a poster; "a logo animation" and "turn this poster into a video" are videos
        between = text[at.end():moving.start()]
        if not _FOR.search(between + " " + moving.group(0)) or _INTO.search(between):
            return ""
    return name


def lines(name: str) -> tuple[str, str]:
    """(frame, how to work) for one still design."""
    return STILLS[name][2], STILLS[name][3]
