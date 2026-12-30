"""Configuration loading for orion-mcp (stdlib-only with optional PyYAML)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def _default_ls_binary() -> str:
    env_bin = os.environ.get("ORION_LS_BINARY") or os.environ.get("ANTIGRAVITY_LS_BINARY")
    if env_bin:
        return env_bin
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        cand = Path(local) / "Programs" / "antigravity" / "resources" / "bin" / "language_server.exe"
        if cand.is_file():
            return str(cand)
    for cand in (
        Path("/Applications/Antigravity.app/Contents/Resources/bin/language_server"),
        Path.home() / ".local" / "share" / "antigravity" / "bin" / "language_server",
    ):
        if cand.is_file():
            return str(cand)
    return ""


DEFAULTS: dict[str, Any] = {
    "credential_path": str(Path.home() / ".orion-mcp" / "auth.json"),
    "daemon_dir": str(Path.home() / ".gemini" / "antigravity" / "daemon"),
    "ls_binary": _default_ls_binary(),
    "auto_launch_ls": True,
    "timeout": 120.0,
    "default_model": "",
    "proxy": {
        "host": os.environ.get("ORION_MCP_HOST", "127.0.0.1"),
        "port": int(os.environ.get("ORION_MCP_PORT", "8765")),
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in override.items():
        if key in out and isinstance(out[key], dict) and isinstance(value, dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _parse_minimal_yaml(text: str) -> dict[str, Any]:
    root: dict[str, Any] = {}
    stack: list[tuple[int, dict[str, Any]]] = [(-1, root)]
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        if ":" not in stripped:
            continue
        k, v = stripped.split(":", 1)
        key = k.strip()
        val_s = v.strip()
        if "#" in val_s and not (val_s.startswith('"') or val_s.startswith("'")):
            val_s = val_s.split("#", 1)[0].strip()
        if not val_s:
            child: dict[str, Any] = {}
            stack[-1][1][key] = child
            stack.append((indent, child))
            continue
        if (val_s.startswith('"') and val_s.endswith('"')) or (val_s.startswith("'") and val_s.endswith("'")):
            val: Any = val_s[1:-1]
        elif val_s.lower() in ("true", "yes"):
            val = True
        elif val_s.lower() in ("false", "no"):
            val = False
        elif val_s.lower() in ("null", "none", "~"):
            val = None
        else:
            try:
                val = int(val_s) if "." not in val_s else float(val_s)
            except ValueError:
                val = val_s
        stack[-1][1][key] = val
    return root


def _load_structured(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix.lower() == ".json":
        data = json.loads(text)
        return data if isinstance(data, dict) else {}
    try:
        import yaml  # type: ignore[import-untyped]
        data = yaml.safe_load(text)
        return data if isinstance(data, dict) else {}
    except ImportError:
        return _parse_minimal_yaml(text)


def resolve_config_path(explicit: str | None = None) -> Path | None:
    if explicit:
        return Path(explicit).expanduser()
    env_path = os.environ.get("ORION_MCP_CONFIG")
    if env_path:
        return Path(env_path).expanduser()
    home = Path.home()
    candidates = [
        home / ".orion-mcp" / "config.yaml",
        home / ".orion-mcp" / "config.json",
        Path(__file__).resolve().parent / "examples" / "config.yaml",
    ]
    for c in candidates:
        if c.is_file():
            return c
    return None


def load_config(config_path: str | None = None) -> dict[str, Any]:
    merged = _deep_merge(DEFAULTS, {})
    src = resolve_config_path(config_path)
    if src and src.is_file():
        raw = _load_structured(src)
        section = raw.get("orion_mcp", raw)
        if isinstance(section, dict):
            merged = _deep_merge(merged, section)
    for key in ("credential_path", "daemon_dir", "ls_binary"):
        if merged.get(key):
            merged[key] = str(Path(str(merged[key])).expanduser())
    if os.environ.get("ORION_MCP_HOST"):
        merged["proxy"]["host"] = os.environ["ORION_MCP_HOST"]
    if os.environ.get("ORION_MCP_PORT"):
        merged["proxy"]["port"] = int(os.environ["ORION_MCP_PORT"])
    return merged
