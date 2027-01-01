"""Which specialist studio a request needs, its brief, and its MCP server. Shared by both engines."""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

try:
    import project_folder
except ImportError:  # imported as tools.studios
    from tools import project_folder

SKILLS = Path(__file__).resolve().parent.parent / ".orion" / "skills"

_WORDS = {
    "montage": re.compile(
        r"\b(montage|documentar(?:y|ies)|short film|feature film|long[- ]form|long videos?|episodes?|vlogs?|podcasts?|[jl][- ]cuts?|rough cut|fine cut|footage|(?:edit|cut|join|combine|assemble|stitch) (?:\w+ ){0,4}(?:clips?|scenes?|shots?|footage|films?|movies?|videos?))\b"
        r"|مونتاج|وثائقي|فيلم قصير|فيلم طويل|فيديو طويل|حلقه|حلقة|بودكاست|فوتاج", re.IGNORECASE),
    "video_craft": re.compile(
        r"\b(videos?|reels?|promos?|ads?|adverts?|commercials?|cartoons?|animat\w+|explainers?|storyboards?|motion[- ]?graphics?)\b"
        r"|فيديو|ريلز|اعلان|إعلان|كرتون|موشن|ستوري ?بورد", re.IGNORECASE),
    "reel_studio": re.compile(
        r"\b(after ?effects|reels?|tiktok|shorts video|promo video|kinetic typography|lower third)\b"
        r"|ريلز|ريل\b|افتر ?افكت|أفتر ?إفكت", re.IGNORECASE),
    "motion_studio": re.compile(
        r"\b(blender|3d|motion[- ]?graphics?|animat\w+|render\w*|cinematic|storyboard|movie|film|title sequence)\b"
        r"|بلندر|موشن|انيميشن|أنيميشن|ثلاثي[ة]? ال[أا]بعاد|فيلم", re.IGNORECASE),
}


def read(name: str) -> str:
    try:
        text = (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
        return text.replace("{ORION}", SKILLS.parents[1].as_posix())   # tools are run from the user's folder
    except OSError:
        return ""


def wanted(message: str) -> list[str]:
    return [name for name, words in _WORDS.items() if words.search(message or "")]


def after_effects_folder() -> Path | None:
    """The newest installed "Support Files" folder, wherever Adobe apps were put."""
    if custom := os.environ.get("ORION_AE_SUPPORT_FILES"):
        return Path(custom)
    found: list[Path] = []
    for drive in "CDEF":
        for parent in ("Program Files/Adobe", "Adobe Apps", "Adobe"):
            found += Path(f"{drive}:/{parent}").glob("Adobe After Effects */Support Files")
    return max(found, key=lambda p: p.parent.name, default=None)


_VIDEO = re.compile(r"\b(video|videos|reels?|clips?|footage|timeline|trim|subtitles?|captions?|montage|movie|film)\b|فيديو|ريلز?|فيلم", re.IGNORECASE)

_REVERSE = re.compile(
    r"reverse[- ]?engineer|\b(recreate|rebuild|remake|replicate)\b.{0,40}\b(video|reel|clip|edit|ad|animation)\b"
    r"|\b(like|copy|match|analy[sz]e|break ?down)\b.{0,40}\b(video|reel|clip)\b|\S\.(mp4|mov|webm|mkv)\b",
    re.IGNORECASE)

_NAMES_AE = re.compile(r"after ?effects|\bAE\b|\.aep\b|افتر ?افكت|أفتر ?إفكت", re.IGNORECASE)
_NAMES_BLENDER = re.compile(r"blender|\.blend\b|بلندر", re.IGNORECASE)
_CUT = re.compile(r"cut editor|timeline\.json|\b(trim|subtitles?|captions?|footage|clips?|montage)\b", re.IGNORECASE)

_IMAGE = re.compile(r"\b(images?|photos?|pictures?|poster|thumbnail|banner|flyer)\b|صورة|بوستر", re.IGNORECASE)

PICTURE = """## Image studio
The user has a layered image editor beside this chat. It shows image/project.json in your working folder and reloads when you change it, so design by writing that file (keep fields you are not changing).
Format: {"version":1,"width":1080,"height":1080,"background":"#ffffff","layers":[layer]} — later layers draw on top.
layer: {"id","type":"text"|"rect"|"image","x","y","width","height","rotation","opacity","color","radius","text","size","src","brightness","contrast","saturation","blur"}
x,y are the layer's centre, 0-1 of the canvas. width/height are fractions of the canvas (an image keeps its own shape from width). size and radius are pixels; rotation is degrees. color is #rrggbb. "src" is an image path relative to the working folder.
The user exports a PNG with the editor's Export button."""

EDITOR = """## Video studio
The user has a video editor beside this chat. It shows the file video/timeline.json in your working folder and reloads when you change it, so edit the video by reading and writing that file (keep fields you are not changing).
Format: {"version":1,"width":1920,"height":1080,"fps":30,"tracks":{"video":[clip],"titles":[title],"audio":[sound]}}
clip: {"id","src","start","in","out","speed","volume","brightness","contrast","saturation","fadeIn","fadeOut"}
title: {"id","text","start","duration","x","y","size","color"}   sound: {"id","src","start","in","out","volume"}
Times are seconds. "start" is the place on the timeline; "in"/"out" trim the source (for an image, in=0 and out=seconds shown). "src" is a media file path relative to the working folder. x and y are 0-1, color is #rrggbb, brightness/contrast/saturation/speed/volume use 1 as unchanged.
The user exports with the editor's Export button; you cannot render."""


def _direction(message: str) -> str:
    """The trained motion brain's suggestion for a new video. A broken brain never stops a chat."""
    try:
        import motion_brain

        return motion_brain.advise(message)
    except Exception:  # noqa: BLE001
        return ""


# where the user's finished video should go is not a reference to rebuild
_SAVED = re.compile(r"\b(?:sav|export|render|deliver|output|call|nam)\w*\b[^.\n]{0,40}?\S+\.(?:mp4|mov|webm|mkv)\b"
                    r"|(?:احفظ|خزن|صدر|سمي)\w*[^.\n]{0,40}?\S+\.(?:mp4|mov|webm|mkv)\b", re.IGNORECASE)


def _needs_direction(message: str, known: bool) -> bool:
    """A new video or still design gets Orion Alpha's direction, in whatever words it was asked for; code, cutting the user's clips or rebuilding a reference does not."""
    try:
        import alpha_design
        import motion_brain
        import unified_brain_router

        if alpha_design.asked(motion_brain.brief_only(message)):
            return True
        if _DEFINITION.match(message) or _WATCH.search(message) or _EVERYDAY.match(message) and unified_brain_router.CODE.search(unified_brain_router._plain(message)):
            return False   # a question of knowledge, not a piece of work
        text = unified_brain_router._plain(message)
        if not unified_brain_router.VIDEO.search(text) and len({m.group(0) for m in unified_brain_router.MAYBE_CODE.finditer(text)}) > 1:
            return False   # "fix the photo upload button on the page"
        route = unified_brain_router.route(message).route
        if route == "coder" or not known and route == "none":   # "برومو", "teaser": no studio word, but Orion Alpha knows it is a video
            return False
        message = _SAVED.sub(" ", message)
        reverse = _REVERSE.search(message)
        if not reverse and not _CUT.search(message):
            return True
        # "with captions" or "save it as reel.mp4" in a request for a new video
        job = (motion_brain.predict(motion_brain.brief_only(message)).get("job") or [("", 0)])[0][0]
        return job == "create" or job in motion_brain.LOOKS_NEEDED and not reverse
    except Exception:  # noqa: BLE001
        return False


_DEFINITION = re.compile(r"\s*(?:what(?:'s| is| are| does)|define|who|(?:يعني )?[اإ]يه (?:هو|هي|معنى)|ما (?:هو|هي|معنى))\b(?!.{0,40}\b(?:best|should|right|good|look|style)\b)", re.IGNORECASE)
_HELLO = re.compile(r"\W*(?:(?:hi|hello|hey|thanks?|thank you|thx|good (?:morning|evening|night)|bye|مرحبا|[أا]هلا|السلام عليكم|شكرا|تسلم|صباح (?:الخير|النور)|مساء (?:الخير|النور))\W*)+(?:\w+\W*)?$", re.IGNORECASE)
_WATCH = re.compile(r"\b(?:films?|movies?|videos?|series) (?:to|for) (?:watch|see)\b|\b(?:best|top|favou?rite) (?:\w+ )?(?:films?|movies?) (?:of|in|ever|on)\b|(?:[اأ]حسن|[أا]فضل) (?:فيلم|[اأ]فلام|مسلسل)", re.IGNORECASE)
_EVERYDAY = re.compile(r"\s*(?:what|who|when|where|why|which|how|is|are|does|did|explain|translate|مين|امتى|فين|ليه|كام|هل|[اإ]يه|ما|ترجم|اشرح)\b", re.IGNORECASE)

KEPT = SKILLS.parents[1] / "data" / "motion_brain" / "directions.json"   # each chat's direction, so a follow-up works on the same piece
KEPT_CHATS = 60
_kept_lock = threading.Lock()

_VIDEO_THING = (r"(?:(?:promo|brand|music|product|launch|short|3d|motion graphics?) )*(?:videos?|reels?|films?|movies?|teasers?|trailers?|promos?|animations?|commercials?|adverts?|ads?|explainers?|montages?|tiktoks?)")
# a new piece, not a change to this one: "now make a teaser for ...", "اعمل ريل جديد"
_NEW_VIDEO = re.compile(
    rf"(?<!like )(?<!as )(?<!into )(?<!for )(?<!of )(?<!in )\b(?:a|an|another|new|next|two|three|\d+)(?: new| second| separate| \d+[ -]?(?:s|sec|seconds?|minutes?)| [a-z0-9]+(?<!er)){{0,4}} {_VIDEO_THING}\b"
    r"(?! (?:feel|look|style|vibe|effect|version|editor|(?:in|on|at|after|before|over) (?:the|it|this)))"
    r"|(?<![\u0621-\u064a])(?:فيديو|ريل|ريلز|اعلان|فيلم|برومو|تيزر|انيميشن) (?:جديد|تاني|ثاني|اخر|كمان)(?![\u0621-\u064a])"
    r"|(?<![\u0621-\u064a])(?:[اتن]?عمل\w*|عايز|عاوز|محتاج|صمم\w*) (?:كمان )?(?:فيديو|ريل|ريلز|اعلان|فيلم|برومو|تيزر|انيميشن)(?![\u0621-\u064a])")
_SAME = re.compile(r"\b(?:same|this|that|version|cut of|from it|of it)\b|نفس|نسخه|منه|منها|(?<![\u0621-\u064a])(?:ده|دي|دا)(?![\u0621-\u064a])")
_OTHER_LOOK = re.compile(r"\b(?:another|different|new|other) (?:visual )?(?:style|look|direction|idea|concept|feel|vibe)\b|(?:ستايل|شكل|فكره|اتجاه|لوك|روح) (?:تاني\w*|جديد\w*|مختلف\w*|غير)|غير (?:ال)?(?:ستايل|شكل|فكره|لوك)")


def _directions() -> dict[str, str]:
    try:
        data = json.loads(KEPT.read_text(encoding="utf-8"))
        return {str(k): v for k, v in data.items() if isinstance(v, str)}
    except (OSError, ValueError, AttributeError):
        return {}


def _keep(cid: str, said: str) -> None:
    with _kept_lock:
        kept = _directions()
        kept.pop(cid, None)
        kept[cid] = said
        temp = KEPT.with_suffix(f".{os.getpid()}.tmp")
        try:
            KEPT.parent.mkdir(parents=True, exist_ok=True)
            temp.write_text(json.dumps(dict(list(kept.items())[-KEPT_CHATS:]), ensure_ascii=False), encoding="utf-8")
            os.replace(temp, KEPT)
        except OSError:
            temp.unlink(missing_ok=True)   # the next message then gets a fresh direction


def _line(said: str, start: str) -> str:
    return next((x for x in said.splitlines() if x.startswith(start)), "")


def _new_piece(message: str, before: str) -> bool:
    """Does the message ask for another piece than the one this chat's direction was made for?"""
    import alpha_design
    import motion_brain
    import unified_brain_router as router

    text = router._plain(motion_brain.brief_only(message))
    still, old = alpha_design.asked(text), _line(before, "Design: ")[8:].partition(".")[0]
    if still:
        if still == "picture" or re.search(r"\b(?:in|on|at|to|into|over|after|before) (?:the|it|this|every|each)\b", text):   # a picture or a logo for the work already going on
            return False
        return still != old and not re.search(r"\b(?:the|my|our) (?:\w+ )?" + re.escape(still.replace("_", " ")), text) or bool(re.search(r"\b(?:another|new|next)\b|جديد|تاني|كمان", text) and not _SAME.search(text))
    if old and router.VIDEO.search(text):   # the poster is now to move
        return True
    return bool(_NEW_VIDEO.search(text)) and not _SAME.search(text)


def _alpha(message: str, cid: str, known: bool) -> str:
    """Orion Alpha's direction for this message, before the agent's first step. In one chat it stays the same one until the user asks for another piece."""
    message = _SAVED.sub(" ", message)
    fresh = _needs_direction(message, known)
    before = _directions().get(cid, "") if cid else ""
    try:
        import unified_brain_router as router

        if before and not (fresh and _new_piece(message, before)):
            route = router.route(message).route
            if _HELLO.match(message) or route == "coder" or route == "none" and not fresh and _EVERYDAY.match(message) and not router.MAYBE_VIDEO.search(router._plain(message)):
                return ""
            other = (" The user wants another look now: keep the message, size and brand, and take one of its other styles or look more up with studio_brain find."
                     if _OTHER_LOOK.search(router._plain(message)) else "")
            return ("(This is Orion Alpha's direction from the start of this chat, kept so the work stays one piece. Change only what the user asks for now; "
                    f"where their newer words differ from it, their words win.{other})\n{before}")
    except Exception:  # noqa: BLE001
        pass
    said = _direction(message) if fresh else ""
    if said and before and _line(before, "Style: ") and not _OTHER_LOOK.search(message.lower()):
        said += f"\nThe piece before this one in the chat had {_line(before, 'Style: ')[:200]} If this is for the same brand, keep that look, its colours and type."
    if said and cid and re.search(r"^Job: (?:create|animate_asset|restyle_copy|edit_footage)\b", said, re.MULTILINE):
        _keep(cid, said)
    return said


def _begin(message: str, cid: str) -> None:
    """A new message in a chat: the film's tests start counting again, with what the user fixed in their own words."""
    if not cid:
        return
    try:
        import video_gates

        video_gates.begin(project_folder.current(Path(".")), message or "")
    except Exception as exc:  # noqa: BLE001 - the chat goes on without them
        print(f"video_gates: {exc}")


def first_direction(message: str, cid: str = "") -> str:
    """Only Orion Alpha's direction, for an agent that has no studio tools to go with it."""
    _begin(message, cid)
    said = _alpha(message or "", cid, bool(wanted(message) or _VIDEO.search(message or "")))
    return "\n".join(x for x in said.splitlines() if not x.startswith("More: "))


def brief(message: str, cid: str = "") -> str:
    """The specialist knowledge for one message. cid: the chat, so that its follow-ups keep Orion Alpha's first direction."""
    import omni_tools

    _begin(message, cid)
    names = wanted(message)
    here = project_folder.current(Path("."))
    # a short "proceed" says nothing about video, but the studio's folder does
    omni = bool(names or _VIDEO.search(message or "") or "Omni Studio" in (message or "") or (here / "omni").is_dir())
    if omni:   # one place to build in: other programs' instructions only when the user names them, or the agent works there unseen
        named = {"reel_studio": _NAMES_AE, "motion_studio": _NAMES_BLENDER}
        names = [name for name in names if name not in named or named[name].search(message or "")]
    parts = [read(name) for name in names]
    if _REVERSE.search(message or ""):
        parts.append(read("reverse_video"))
    if _CUT.search(message or "") or not omni and (here / "video" / "timeline.json").is_file():
        parts.append(EDITOR)
    video = _VIDEO.search(message or "")
    if (_IMAGE.search(message or "") and not video) or (
            project_folder.current(Path(".")) / "image" / "project.json").is_file():
        parts.append(PICTURE)
    if "reel_studio" in names:
        import ae_knowledge  # saved lessons and the installed tool list

        parts.append(ae_knowledge.knowledge(Path(__file__).resolve().parent.parent, after_effects_folder()))
    parts.append(_alpha(message or "", cid, bool(names or video)))
    if omni:
        parts.append(omni_tools.BRIEF)   # last, so nothing before it wins
    return "\n\n".join(filter(None, parts))


def for_gemini_app(message: str, folder: Path, cid: str = "") -> str:
    """The brief for a Task in the Gemini app, which has Orion's own folder open: Orion Alpha's direction, and where its requests go."""
    import omni_tools

    said = brief(message, cid)
    if omni_tools.BRIEF not in said:
        return said
    return (f"{said}\n\nYou work in the Gemini app, so you have no studio_ tools. This project's folder is {folder.as_posix()}: write your requests in "
            f"{(folder / 'omni' / 'requests').as_posix()} and read the answers there. Write nowhere else unless the user asks.")


def after_effects_server() -> dict | None:
    """The After Effects MCP server the user already set up for Antigravity."""
    for path in ("~/.gemini/config/mcp_config.json", "~/.gemini/antigravity/mcp_config.json"):
        try:
            data = json.loads(Path(os.path.expanduser(path)).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        entry = (data.get("mcpServers") or {}).get("after-effects-bridge")
        if entry and entry.get("command") and not entry.get("disabled"):
            return {"type": "stdio", "command": entry["command"], "args": entry.get("args", []),
                    "env": entry.get("env", {})}
    return None
