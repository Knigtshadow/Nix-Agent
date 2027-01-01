"""What a short video request leaves out: ask only what changes the work, assume the rest and say so."""
from __future__ import annotations

import re

MOST = 2   # more questions than this and people stop answering

# words that ask for something without saying what it is about
_EMPTY = frozenset("""a an the me us my our i we you it one some something please can could would want need make create do
give build generate video videos reel reels clip animation animated motion graphic graphics ad ads advert promo short intro
cool nice good great best awesome amazing new for of to with and
اعمل اعملي عايز عاوز محتاج ممكن لي ليا لنا فيديو ريل اعلان إعلان انيميشن أنيميشن موشن جرافيك برومو انترو حلو جامد كويس قصير من في على""".split())
_PLACE = re.compile(r"\b(?:instagram|insta|tiktok|youtube|shorts|reels?|story|stories|facebook|linkedin|snapchat|whatsapp|twitter|website|tv|screen|billboard|presentation)\b"
                    r"|انستا|انستجرام|تيك ?توك|يوتيوب|ريلز?|ستوري|فيسبوك|لينكد|واتساب|موقع|تلفزيون|شاشة", re.IGNORECASE)
_UPRIGHT = re.compile(r"\b(?:instagram|insta|tiktok|shorts|reels?|story|stories|snapchat|whatsapp)\b|انستا|انستجرام|تيك ?توك|ريلز?|ستوري|واتساب", re.IGNORECASE)
_BRAND = re.compile(r"\b(?:brand|logo|identity|guidelines?)\b|براند|لوجو|شعار|هوية", re.IGNORECASE)
_SELLS = re.compile(r"\b(?:ads?|advert\w*|promo\w*|commercial|launch|sale|offer|product|business|company|shop|store)\b|اعلان|إعلان|برومو|عرض|خصم|منتج|شركة|محل|متجر", re.IGNORECASE)
_OFFER = re.compile(r"\b(?:sale|offer|discount|price)\b|عرض|خصم|تخفيض|سعر", re.IGNORECASE)
_SOUND = re.compile(r"\b(?:music|sound|sfx|voice ?over|narration|audio|silent|mute)\b|موسيقى|مزيكا|صوت|تعليق صوتي", re.IGNORECASE)

_ASK = {
    "about": ("What is it about, and what should a viewer do after watching?", "الفيديو عن إيه بالظبط، وعايز المشاهد يعمل إيه بعده؟"),
    "offer": ("What is the exact offer (price or discount), and until when?", "العرض بالظبط إيه (السعر أو الخصم)، ولغاية إمتى؟"),
    "place": ("Where will it be shown: a phone feed (vertical), YouTube or a screen (wide), or both?", "هيتعرض فين: على الموبايل (بالطول) ولا يوتيوب أو شاشة (بالعرض) ولا الاتنين؟"),
    "brand": ("Can you send the logo and brand colours, or should I choose them?", "ممكن تبعت اللوجو وألوان البراند، ولا أختارها أنا؟"),
}


def plan(text: str, seconds: float = 0, framed: bool = False) -> tuple[list[str], list[str]]:
    """(questions worth asking, most important first; defaults to use and tell the user)."""
    arabic = bool(re.search(r"[؀-ۿ]", text))
    words = [w for w in re.findall(r"[^\W\d_]+", text.lower()) if w not in _EMPTY and not _PLACE.fullmatch(w)]
    placed = framed or bool(_PLACE.search(text))
    missing = []
    if not words:
        missing.append("about")
    if _OFFER.search(text) and not re.search(r"\d", text):
        missing.append("offer")
    if not placed:
        missing.append("place")
    if _SELLS.search(text) and not _BRAND.search(text):
        missing.append("brand")

    assume = []
    if not framed and (_UPRIGHT.search(text) or not placed):
        assume.append("9:16, 1080x1920, key words inside the middle of the frame")
    if not seconds:
        assume.append("15 seconds")
    if not _SOUND.search(text):
        assume.append("music and light sound effects, no voice over")
    return [_ASK[k][arabic] for k in missing[:MOST]], assume


def lines(text: str, seconds: float = 0, framed: bool = False) -> str:
    ask, assume = plan(text, seconds, framed)
    out = []
    if ask:
        out.append("Ask the user before building (only these, in one message): " + " | ".join(ask))
    if assume:
        out.append("Not said, so assume and tell the user in one line: " + "; ".join(assume) + ".")
    if _SELLS.search(text) or _OFFER.search(text):
        out.append("Use only the prices, figures, names and claims the user gave. Never invent one: ask, or leave it out.")
    return "\n".join(out)
