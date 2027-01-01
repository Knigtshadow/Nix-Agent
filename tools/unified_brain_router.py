"""Which of Orion's two small brains a message belongs to, and whether a tool call has the right arguments.

    python tools/unified_brain_router.py status                        what is installed and working
    python tools/unified_brain_router.py route "a 15s reel for a cafe"  motion, coder, both or none, with the reasons
    python tools/unified_brain_router.py check studio_model '{"src": "logo.png"}'

Orion Alpha (tools/motion_brain.py) was taught what is not about video, so it has a vote. Orion Coder (tools/coder_brain.py) was only ever
taught coding requests: it names a coding job for "good morning" too. So words decide whether a message is about code, and Orion Coder only
says which job it is. Nothing here guesses quietly: whatever did not work is in `degraded`, with the reason.
"""
from __future__ import annotations

import functools
import hashlib
import importlib
import json
import math
import os
import re
import sys
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

CONFIG = ROOT / ".orion" / "brain" / "unified_brain_config.json"
BRAINS = {"motion": ("motion_brain", "ORION_MOTION_READER"), "coder": ("coder_brain", "ORION_CODER_READER")}
SHOWN = {"motion": ("job", "kind", "style"), "coder": ("job", "kind", "stack", "verify", "tool")}
LONGEST = 4000   # both brains read no further


# ---------- the words ----------
_ARABIC = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ـ": None})


def _plain(text: str) -> str:
    """Lower case, one spelling for Arabic letters, no vowel marks. A name like getUser becomes get_user, so it still looks like code."""
    text = re.sub(r"\b([a-z]{2,})([A-Z][a-z]+)\b", r"\1_\2", str(text)[:LONGEST])
    text = unicodedata.normalize("NFKC", text).lower().translate(_ARABIC)
    return "".join(c for c in text if not unicodedata.combining(c))


def _words(english: str, arabic: str, also: str = "") -> re.Pattern:
    """Whole English words; Arabic ones with the usual joined beginnings (و ف ب ل ك ال) and short endings."""
    return re.compile(rf"(?<![a-z0-9_])(?:{english})(?![a-z0-9_])"
                      rf"|(?<![\u0621-\u064a])(?:[وف]?[بلك]?(?:ال|ل)?)(?:{arabic})[\u0621-\u064a]{{0,3}}(?![\u0621-\u064a])" + (f"|{also}" if also else ""))


VIDEO = _words(
    r"videos?|reels?|clips?|footage|teasers?|trailers?|promos?|montages?|animat\w*|motion graphics?|films?|movies?|cinematic|typography|"
    r"storyboards?|keyframes?|tiktok|youtube shorts?|b-?roll|voice-?overs?|intro|outro|colou?r grad\w+|grade|subtitles?|captions?|after effects|"
    r"premiere|davinci|capcut|hyperframes|remotion|manim|lottie|ffmpeg|commercials?|whoosh|sfx|scenes?|shots?|slow motion|timelapse",
    r"فيديو|فيديوهات|ريلز?|موشن|انيميشن|مونتاج|اعلان|فيلم|افلام|سينما|برومو|تيك توك|مشهد|مشاهد|لقطه|لقطات|تحريك|مقطع|مقاطع|ستوري بورد",
    r"\b(?:[\w-]+\.)?(?:mp4|mov|webm|mkv)\b")
CODE = _words(
    r"code|coding|python|javascript|typescript|java|rust|golang|php|sql|sqlite|postgres|html|css|react|vue|next\.?js|node\.?js|apis?|endpoints?|"
    r"bugs?|debug\w*|refactor\w*|(?:unit|integration|regression) tests?|pytest|stack ?trace|traceback|exceptions?|null pointer|compil\w+|git|github|"
    r"pull requests?|merge conflicts?|repo|repository|docker|regex|back-?end|front-?end|webhooks?|mcp|cli|npm|pip|functions?|shaders?|glsl|webgl|jsx|"
    r"tsx|onnx|pytorch|algorithms?|localhost|memory leak|race condition|migrations?|lockfile|extendscript|bpy|\w+error",
    r"كود|اكواد|بايثون|جافاسكريبت|جافا سكريبت|برمج\w*|باج|باجز|داله|دوال|سيرفر|خادم|قاعده بيانات|قواعد بيانات|ريبو|جيت هاب|مكتبات|ثغر\w*|واجهه برمج\w*",
    r"c\+\+|c#|```|\b\w+\(\)|\b[a-z]+(?:_[a-z0-9]+)+\b|\b[\w-]+\.(?:py|jsx?|tsx?|json|sql|cpp|rs|go|html|css|sh|ps1|ya?ml|toml)\b")
MAYBE_CODE = _words(   # two different ones are needed, and only when the message is not about a video
    r"script|crash\w*|errors?|server|database|tables?|quer(?:y|ies)|class|module|component|login|page|app|website|form|button|build|deploy\w*|"
    r"tests?|install\w*|fix|window|settings|column|workflow|dependenc(?:y|ies)|cache|latency|plugin|toggle",
    r"سكريبت|خطا|موقع|تطبيق|برنامج|صفحه|زر|اصلح|صلح|ملف|تسجيل الدخول|اعدادات|جدول|بيقفل|يقفل|بيهنج|مشكله")
VIDEO_CODE = _words(   # programs that make a video out of code: both brains, whatever Orion Alpha thinks of the code words
    r"hyperframes|remotion|manim|motion canvas|lottie|ffmpeg|extendscript|blender python|bpy", r"هايبرفريمز|ريموشن")
MAYBE_VIDEO = _words(   # Orion Alpha must agree before one of these counts
    r"logos?|titles?|photos?|music|songs?|beat|cuts?|zoom\w*|fad(?:e|es|ing)|transitions?|eas(?:e|ing)|reveals?|slower|faster|slow|exports?|"
    r"render\w*|vertical|landscape|9:16|16:9|1:1|4k|fps|3d|camera|lighting|ads?|advert\w*|campaign|launch|podcast|voice|sounds?|loop\w*|hooks?|"
    r"frames?|motion|instagram|posters?|thumbnails?",
    r"لوجو|شعار|عنوان|صوره|صور|موسيقي|اغنيه|ابطا|اسرع|ابطي|حرك|كاميرا|اضاءه|صوت|ايقاع|انستجرام|انستا|تيزر|حمله|منتج|قص|ترجمه|مؤثر\w*|موثر\w*")


def _seen(pattern: re.Pattern, text: str) -> list[str]:
    return list(dict.fromkeys(m.group(0).strip() for m in pattern.finditer(text)))


# ---------- the brains ----------
@dataclass(frozen=True)
class Reading:
    """What one brain said, and which of its two readers really answered."""
    brain: str
    readers: tuple[str, ...] = ()                                     # "light" (NumPy), "deep" (ONNX)
    labels: dict[str, tuple[str, float]] = field(default_factory=dict)
    not_video: float | None = None                                    # Orion Alpha only
    problem: str = ""


def _module(brain: str):
    return importlib.import_module(BRAINS[brain][0])


@functools.lru_cache(maxsize=32)
def _digest(path: str, size: int, changed: int) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _light_problem(module) -> str:
    if not module.MODEL.is_file():
        return f"light reader: {module.MODEL.name} is missing"
    return f"light reader: {module.MODEL.name} is damaged or made for other labels"


def _deep_problem(module, switch: str) -> str:
    """Why the deep reader is not in use. The brains keep this to themselves or print it once; here it is an answer."""
    if os.environ.get(switch) == "0":
        return f"deep reader: switched off with {switch}=0"
    for path in (module.READER, module.READER_TOKENS, module.MANIFEST):
        if not path.is_file():
            return f"deep reader: {path.name} is missing"
    card = module.manifest()
    for path in (module.READER, module.READER_TOKENS):
        stat = path.stat()
        if _digest(str(path), stat.st_size, stat.st_mtime_ns) != card.get(path.name):
            return f"deep reader: refused, {path.name} does not match its checksum"
    if card.get("heads") != {h: len(x) for h, x in module.HEADS.items()}:
        return "deep reader: refused, it was made for other labels"
    for package in ("onnxruntime", "tokenizers"):
        try:
            importlib.import_module(package)
        except Exception as exc:  # noqa: BLE001 - a broken install raises more than ImportError
            return f"deep reader: {package} cannot be used ({type(exc).__name__})"
    return "deep reader: installed, but it gave no usable answer"


def read(brain: str, text: str) -> Reading:
    """Ask one brain. Never raises: a brain that fails is a Reading with a problem."""
    try:
        module = _module(brain)
    except Exception as exc:  # noqa: BLE001
        return Reading(brain, problem=f"cannot be loaded ({type(exc).__name__}: {str(exc)[:120]})")
    try:
        said = module.predict(text)
        clean = module.tidy(text)
        light = module._model() is not None
        readers = ("light",) if light and module.features(clean) else ()
        problems = [] if light else [_light_problem(module)]
        if clean and module.deep(text) is not None:   # asked again, a few ms: predict() does not say whether the deep reader had a part in it
            readers += ("deep",)
        elif clean or not module.reader():
            problems.append(_deep_problem(module, BRAINS[brain][1]))
        chances = {h: dict(x) for h, x in said.items()}
        return Reading(brain, readers, {h: (said[h][0][0], round(float(said[h][0][1]), 4)) for h in SHOWN[brain] if said.get(h)},
                       round(float(chances["job"]["not_video"]), 4) if "not_video" in chances.get("job", {}) else None, "; ".join(problems))
    except Exception as exc:  # noqa: BLE001
        return Reading(brain, problem=f"failed while reading ({type(exc).__name__}: {str(exc)[:120]})")


def layer2() -> dict[str, Any]:
    """The large local model. None is installed: the cloud agent in the chat does the thinking."""
    try:
        spec = json.loads(CONFIG.read_text(encoding="utf-8"))["brains"]["orion_alpha_director"]
        files = [ROOT / spec["local_dir"] / name for name in spec["artifacts"]]
    except (OSError, ValueError, KeyError, TypeError):
        files = []
    if files and all(f.is_file() for f in files):
        return {"status": "not connected", "why": "the model files exist, but nothing in Orion loads them"}
    return {"status": "not installed", "why": "the cloud agent does the thinking"}


# ---------- the route ----------
@dataclass(frozen=True)
class Route:
    route: str                                   # motion, coder, both, none
    confidence: float                            # of the less certain of the two decisions (video or not, code or not)
    reasons: tuple[str, ...]
    readers: dict[str, tuple[str, ...]]          # brain -> readers that answered
    labels: dict[str, dict[str, tuple[str, float]]]   # only for the brains on the route
    degraded: dict[str, str]                     # brain -> what does not work; empty when all is well
    layer2: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return json.loads(json.dumps(asdict(self), ensure_ascii=False))


def _decide(plain: str, alpha: Reading) -> tuple[bool, bool, float, list[str]]:
    video, code, tools, hint, maybe = (_seen(p, plain) for p in (VIDEO, CODE, VIDEO_CODE, MAYBE_VIDEO, MAYBE_CODE))
    why = []
    if alpha.not_video is None:
        motion, sure = bool(video), .6   # words alone, without the trained reader
        why.append("no trained opinion on video, words alone decided")
    else:
        p = 1 - alpha.not_video
        motion, sure = p >= .5, max(p, 1 - p)
        why.append(f"Orion Alpha: {p:.0%} about video")
        # it was hardly taught everyday messages: soup recipes and exchange rates are "video" to it, so its yes needs a word to go with it
        if motion and not video and (code or not hint):
            motion, sure = False, .7
            why.append("no video word" + (" among code words" if code else "") + ", so not video")
    if tools:
        motion, sure = True, max(sure, .8) if motion else .8
        why.append("makes video from code: " + ", ".join(tools[:4]))
        code = code + [t for t in tools if t not in code]
    if video or hint:
        why.append("video words: " + ", ".join((video + hint)[:4]))
    if code:
        coder, strong = True, .9 if len(code) > 1 else .8
        why.append("code words: " + ", ".join(code[:4]))
    elif not motion and len(maybe) > 1:
        coder, strong = True, .65
        why.append("words common in coding: " + ", ".join(maybe[:4]))
    else:
        coder, strong = False, .6 if maybe and not motion else .8
        why.append("no code words")
    return motion, coder, round(min(sure, strong), 4), why


def route(message: str) -> Route:
    """Deterministic: the same message and the same installed files give the same answer."""
    text = str(message or "").strip()[:LONGEST]
    alpha, coder = read("motion", text or " "), read("coder", text or " ")
    degraded = {r.brain: r.problem for r in (alpha, coder) if r.problem} if text else {}
    readers = {r.brain: r.readers for r in (alpha, coder)}
    if not text:
        return Route("none", 1.0, ("empty message",), {"motion": (), "coder": ()}, {}, degraded, layer2())
    is_video, is_code, sure, why = _decide(_plain(text), alpha)
    name = {(True, True): "both", (True, False): "motion", (False, True): "coder", (False, False): "none"}[is_video, is_code]
    labels = {r.brain: r.labels for r, on in ((alpha, is_video), (coder, is_code)) if on}
    return Route(name, sure, tuple(why), readers, labels, degraded, layer2())


def status() -> dict[str, Any]:
    said = {b: read(b, "a short test message") for b in BRAINS}
    return {**{b: {"readers": list(r.readers), "degraded": r.problem or None} for b, r in said.items()}, "layer2": layer2()}


# ---------- tool calls ----------
TEXT_MAX = 20_000        # characters in one text argument
BRIEF_MAX = 4_000        # the brains read no further, so more would be cut off without a word
CALL_MAX = 2_000_000     # the whole call, the same limit as a request file in omni/requests
TYPES = {"string": str, "boolean": bool, "integer": int, "number": (int, float), "array": list, "object": dict}


@functools.lru_cache(maxsize=1)
def _specs() -> dict[str, dict]:
    import omni_tools

    return {s["function"]["name"]: s["function"]["parameters"] for s in omni_tools.schemas()}


def _is(value: Any, kind: str) -> bool:
    if isinstance(value, bool):
        return kind == "boolean"
    if kind == "integer" and isinstance(value, float):
        return value.is_integer()
    return isinstance(value, TYPES[kind]) and not (isinstance(value, float) and not math.isfinite(value))


def _wrong(value: Any, spec: dict, at: str) -> list[str]:
    kind = spec.get("type")
    if kind and not _is(value, kind):
        return [f"{at}: must be {kind}, not {'null' if value is None else type(value).__name__}"]
    if "enum" in spec and value not in spec["enum"]:
        return [f"{at}: '{str(value)[:60]}' is not one of: {', '.join(map(str, spec['enum']))}"]
    if kind == "string":
        most = BRIEF_MAX if at in ("brief", "find") else TEXT_MAX
        return [f"{at}: {len(value)} characters, at most {most}"] if len(value) > most else []
    if kind == "array" and "items" in spec:
        return [e for i, x in enumerate(value) for e in _wrong(x, spec["items"], f"{at}[{i}]")][:10]
    if kind == "object":
        inner, errors = spec.get("properties", {}), []
        for key in spec.get("required", ()):
            if key not in value:
                errors.append(f"{at}.{key}: missing".lstrip("."))
        for key, x in value.items():
            if key in inner:
                errors += _wrong(x, inner[key], f"{at}.{key}".lstrip("."))
            elif inner:   # an object without listed fields may hold anything
                errors.append(f"{at}.{str(key)[:60]}: unknown, known are: {', '.join(inner)}".lstrip("."))
        return errors
    return []


def validate_call(name: str, args: Any, specs: dict[str, dict] | None = None) -> list[str]:
    """What is wrong with a tool call, as sentences; empty when it is right. Changes nothing and runs nothing."""
    specs = _specs() if specs is None else specs
    if not isinstance(name, str) or name not in specs:
        return [f"unknown tool '{str(name)[:60]}', known are: {', '.join(specs)}"]
    if not isinstance(args, dict):
        return [f"arguments must be an object, not {'null' if args is None else type(args).__name__}"]
    try:
        size = len(json.dumps(args, ensure_ascii=False))
    except (TypeError, ValueError, RecursionError) as exc:
        return [f"arguments are not plain JSON ({type(exc).__name__})"]
    if size > CALL_MAX:
        return [f"arguments are {size} characters, at most {CALL_MAX}"]
    return _wrong(args, specs[name], "")


def main(args: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    if args == ["status"]:
        said: Any = status()
    elif len(args) > 1 and args[0] == "route":
        said = route(" ".join(args[1:])).to_dict()
    elif len(args) == 3 and args[0] == "check":
        said = validate_call(args[1], json.loads(args[2]))
    else:
        print(__doc__)
        return 1
    print(json.dumps(said, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
