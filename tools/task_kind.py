"""What kind of work does a message ask for? (English and Arabic, no model call.)

The kind picks the card the UI raises behind the message box, the brain notes the
agent reads, and whether the Gemini app gets a Task or a plain Chat.
"""
from __future__ import annotations

import re

LABELS = {
    "code": "Coding", "web": "Building a web page", "app": "Building an app",
    "audio": "Creating audio", "task": "Running a task", "video": "Creating a video",
    "motion": "Motion graphics", "three_d": "3D animation", "image": "Creating an image",
    "design": "Designing", "files": "Working with files", "research": "Researching", "chat": "",
}
TASK_KINDS = ("code", "app", "audio", "web", "video", "motion", "three_d", "image", "design", "files")

# Checked in order: the first noun found names the kind.
_NOUNS = (
    ("code", r"bug|refactor|unit tests?|stack ?trace|traceback|python|javascript|typescript|function|api\b|sql|regex|كود|برمج\w*"),
    ("app", r"web ?app(lication)?s?|mobile app|android|ios app|application|app|تطبيق"),
    ("web", r"web ?sites?|web ?pages?|landing page|home ?page|html|front-?end|موقع|صفحة ويب"),
    ("three_d", r"3[- ]?d|three\.?js|blender|webgl|ثلاثي الأبعاد|ثري ?دي"),
    ("motion", r"motion( graphics?)?|after effects|animat\w+|kinetic|موشن|تحريك|أنيميشن"),
    ("audio", r"music|audio|songs?|voice ?over|sound ?track|sfx|podcast|موسيقى|أغنية|صوت\w*"),
    ("video", r"videos?|reels?|films?|movies?|trailers?|commercials?|footage|shorts|cinematic|فيديو\w*|ريلز?|فيلم|إعلان"),
    ("image", r"images?|pictures?|photos?|posters?|thumbnails?|logos?|illustrations?|صور\w*|بوستر|لوجو|شعار"),
    ("design", r"design\w*|mock-?up|brand\w*|storyboards?|ui\b|ux\b|تصميم|هوية"),
    ("code", r"code|scripts?|program|class|component|سكريبت"),
    ("files", r"files?|folders?|director(y|ies)|rename|zip|ملف\w*|مجلد"),
)
_MAKE = (r"make|create|build|write|render|design|animate|generate|produce|edit|fix|add|implement|develop|"
         r"draft|cut|compose|code|update|change|rename|organi[sz]e|convert|refactor|remove|delete|"
         r"اعمل\w*|سوي\w*|أنشئ|انشئ|صمم\w*|ابني|ابن |عدل\w*|صلح\w*|اكتب\w*|أضف|اضف|حول\w*|عايز|أريد|اريد|محتاج")
_ASK = r"^(what|how|why|when|where|who|which|is|are|does|do|can i|should|explain|tell me|ما|ماذا|كيف|ليه|لماذا|هل|إيه|ايه|اشرح)\b"
_FIND = r"\b(research|find|search|look up|compare|investigate|summari[sz]e)\b|ابحث|دور على|قارن|لخص"
_GREET = r"^(hi|hello|hey|thanks?|thank you|good (morning|evening|night)|ok(ay)?|مرحبا|أهلا|اهلا|السلام عليكم|شكرا|صباح|مساء)\b"
_POLITE = r"^\s*((please|pls|hey orion|orion|can you|could you|would you|i (want|need)( you)?( to)?|let'?s|لو سمحت|من فضلك)[\s,]+)+"


def _has(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.IGNORECASE) is not None


def _kind(text: str) -> str:
    body = re.sub(_POLITE, "", text.strip(), flags=re.IGNORECASE).strip()
    if not body:
        return "chat"
    wants_made = _has(rf"(^|[\s.,;!؟])({_MAKE})($|[\s.,;!؟])", body)
    asking = _has(_ASK, body)
    if _has(_GREET, body) and not wants_made and len(body.split()) < 8:
        return "chat"
    if _has(_FIND, body) and not wants_made:
        return "research"
    if asking:                       # a question about video is not a video job
        return "chat"
    noun = next((kind for kind, words in _NOUNS if _has(rf"(?<![\w])({words})(?![\w])", body)), "")
    if noun:
        # "a 10 second logo animation" is a request; "I like that video" is not.
        if wants_made or re.match(r"(a|an|one|some|new|\d+)\b", body, re.IGNORECASE):
            return noun
    elif wants_made and len(body.split()) >= 4:
        return "task"                # real work that fits no other name
    return "chat"


def _title(text: str, limit: int = 60) -> str:
    line = re.sub(_POLITE, "", " ".join((text or "").split()), flags=re.IGNORECASE).strip(" .,:;")
    if len(line) > limit:
        line = line[:limit].rsplit(" ", 1)[0] + "…"
    return line[:1].upper() + line[1:]


def classify(prompt: str) -> dict:
    kind = _kind(prompt or "")
    return {"kind": kind, "label": LABELS[kind], "title": _title(prompt),
            "gemini": "task" if kind in TASK_KINDS else "chat"}
