"""Bundle frontend/ (HTML + CSS + JS) into the single-file root orion_ui.html."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT / "frontend" if (ROOT / "frontend").is_dir() else ROOT / "New UI"


def main() -> None:
    html = (FRONTEND_DIR / "index.html").read_text(encoding="utf-8")
    for css in ("styles.css", "platform.css", "composer.css", "popover.css"):
        css_path = FRONTEND_DIR / css
        if not css_path.is_file():
            continue
        body = re.sub(r"</(style)", r"<\/\1", css_path.read_text(encoding="utf-8"), flags=re.I)
        html = re.sub(
            rf'<link\s+rel="stylesheet"\s+href="{re.escape(css)}"\s*/?>',
            lambda _m, b=body, n=css: f'<style data-bundled="{n}">\n{b}\n</style>',
            html,
            count=1,
        )
    for js in ("bootstrap.js", "tabs.js", "app.js", "extras.js", "theme.js", "components.js", "platform.js"):
        js_path = FRONTEND_DIR / js
        if not js_path.is_file():
            continue
        body = re.sub(r"</(script)", r"<\/\1", js_path.read_text(encoding="utf-8"), flags=re.I)
        html = re.sub(
            rf'<script\s+src="{re.escape(js)}"\s*></script>',
            lambda _m, b=body, n=js: f'<script data-bundled="{n}">\n{b}\n</script>',
            html,
            count=1,
        )
    out = ROOT / "orion_ui.html"
    out.write_text(html, encoding="utf-8")
    print(f"Built {out} ({out.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
