"""Verify the Nix Agent icon pack and hero banner under assets/."""

from __future__ import annotations

import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
PNG_SIG = b"\x89PNG\r\n\x1a\n"


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    if data[:8] != PNG_SIG:
        raise ValueError("not a valid PNG signature")
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def check_png(name: str, expected: tuple[int, int]) -> str | None:
    path = ASSETS / name
    if not path.is_file():
        return f"missing {name}"
    try:
        size = png_size(path)
    except Exception as exc:
        return f"{name}: {exc}"
    if size != expected:
        return f"{name}: expected {expected[0]}x{expected[1]}, got {size[0]}x{size[1]}"
    print(f"OK  {name} {size[0]}x{size[1]} ({path.stat().st_size} bytes)")
    return None


def check_ico() -> str | None:
    path = ASSETS / "favicon.ico"
    if not path.is_file():
        return "missing favicon.ico"
    data = path.read_bytes()
    if len(data) < 6:
        return "favicon.ico too small"
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    if reserved != 0 or kind != 1 or count < 1:
        return f"favicon.ico invalid header (reserved={reserved}, type={kind}, count={count})"
    print(f"OK  favicon.ico {count} image(s) ({len(data)} bytes)")
    return None


def check_svg() -> str | None:
    path = ASSETS / "icon.svg"
    if not path.is_file():
        return "missing icon.svg"
    try:
        root = ET.parse(path).getroot()
    except Exception as exc:
        return f"icon.svg XML error: {exc}"
    if not root.tag.endswith("svg"):
        return "icon.svg root element is not <svg>"
    print(f"OK  icon.svg viewBox={root.get('viewBox')} ({path.stat().st_size} bytes)")
    return None


def main() -> int:
    errors = [
        e
        for e in (
            check_png("icon-512.png", (512, 512)),
            check_png("icon-192.png", (192, 192)),
            check_png("hero-banner.png", (1600, 640)),
            check_ico(),
            check_svg(),
        )
        if e
    ]
    if errors:
        for err in errors:
            print(f"FAIL {err}")
        return 1
    print("Icon pack verification passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())