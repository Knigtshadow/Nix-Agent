"""Storyboard frames drawn by the Gemini desktop app (a Task on Neon).

    python storyboard_images.py panels.json <output folder>

panels.json: {"style": "look shared by every frame", "panels": [{"name": "r1_s1", "prompt": "..."}]}
Gemini writes into a scratch folder inside this repository (the folder added in the app);
the finished frames are then copied to the output folder. Nothing existing is overwritten.
"""
import json
import re
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

PICTURES = (".png", ".jpg", ".jpeg", ".webp")
ROOT = helpers.ROOT


def brief(panels: list, style: str, scratch: str) -> str:
    lines = [f"Output folder (inside the attached folder): {scratch}",
             "Generate one image for each storyboard frame below with your image generation tool, "
             "9:16 portrait, and save each in the output folder under the exact name given (.png).",
             f"Shared look for every frame: {style}",
             "No lettering, logos or watermarks in the images: type is added later in the edit."]
    lines += [f"- {p['name']}.png: {p['prompt']}" for p in panels]
    return "\n".join(lines + ["Reply with the list of files you saved, and say which you could not."])


def load(path: Path) -> tuple[list, str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    panels = data.get("panels") or []
    names = [str(p.get("name") or "") for p in panels]
    if not panels or len(set(names)) != len(names) or not all(re.fullmatch(r"[\w-]{1,60}", n) for n in names):
        raise SystemExit("panels need unique names made of letters, digits, _ or -, and a prompt each")
    return panels, str(data.get("style") or "")


def main(argv: list) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    panels, style = load(Path(argv[0]))
    out = Path(argv[1]).resolve()
    scratch = Path(".cache") / "tmp" / "storyboards" / time.strftime("%Y%m%d-%H%M%S")
    (ROOT / scratch).mkdir(parents=True)
    try:
        print(helpers.gemini_reply(brief(panels, style, scratch.as_posix()), new_images=True, timeout=600)[-1500:])
    except RuntimeError as exc:
        print(f"Gemini: {exc}")   # still collect whatever it saved
    out.mkdir(parents=True, exist_ok=True)
    saved = []
    for panel in panels:
        for ext in PICTURES:
            made = ROOT / scratch / (panel["name"] + ext)
            target = out / made.name
            if made.is_file() and not target.exists():
                shutil.copy2(made, target)
                saved.append(target.name)
                break
    print(f"frames saved: {len(saved)}/{len(panels)} {saved} in {out}")
    return 0 if len(saved) == len(panels) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
