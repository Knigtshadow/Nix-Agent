"""Build After Effects environment inventory and reel lessons context."""

from __future__ import annotations

from pathlib import Path

_PANEL_SUFFIXES = {".jsx", ".jsxbin"}


def _list_plugins(plugins_dir: Path) -> list[str]:
    if not plugins_dir.is_dir():
        return []
    names: list[str] = []
    for entry in plugins_dir.iterdir():
        if entry.is_dir():
            names.append(entry.name)
        elif entry.is_file() and entry.suffix.lower() == ".aex":
            names.append(entry.stem)
    return sorted(names, key=str.casefold)


def _list_panels(panels_dir: Path) -> list[str]:
    if not panels_dir.is_dir():
        return []
    names = [
        entry.stem
        for entry in panels_dir.iterdir()
        if entry.is_file() and entry.suffix.lower() in _PANEL_SUFFIXES
    ]
    return sorted(names, key=str.casefold)


def inventory(support_files: Path) -> str:
    """List installed After Effects plug-ins and ScriptUI panels by name."""
    if not support_files.is_dir():
        return f"After Effects Support Files folder not found: {support_files}"
    plugins = _list_plugins(support_files / "Plug-ins")
    panels = _list_panels(support_files / "Scripts" / "ScriptUI Panels")
    plugins_str = ", ".join(plugins) if plugins else "(none)"
    panels_str = ", ".join(panels) if panels else "(none)"
    return f"Plug-ins: {plugins_str}\nScriptUI Panels: {panels_str}"


def knowledge(root: Path, support_files: Path | None, limit: int = 4000) -> str:
    """Return recent reel lessons, append instructions, and optional AE inventory."""
    lessons_path = root / ".orion" / "lessons" / "reel.md"
    if lessons_path.is_file():
        raw = lessons_path.read_text(encoding="utf-8", errors="replace")
        body = raw[-limit:] if limit > 0 else ""
    else:
        body = "(no lessons yet)"

    parts = [
        f"Lessons file: {lessons_path}",
        "After each job, append one short lesson to this file.",
        body.strip(),
    ]
    if support_files is not None:
        parts.append(inventory(support_files))
    return "\n\n".join(parts)
