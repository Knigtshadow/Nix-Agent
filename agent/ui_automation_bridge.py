"""Dual-Layer OS/UI Automation Bridge for Nix-Agent-2 (stdlib only, NO API keys).

Combines Option 2 (OS-level / Browser UI Automation) with Option 3 (Extended
Local MCP Workers) so the user can drive their signed-in Gemini Pro desktop/web
session without paying for API keys, while executing all file/media/build steps
locally on their PC.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Callable

from gemini_task_bridge import BLUEPRINT_SYSTEM_PROMPT, parse_gemini_blueprint
from local_workers import index_project_assets
from loop_agent import verify_outputs
from memory_bank import get_memory_bank


def build_gemini_ui_prompt(
    goal: str,
    project_path: str | Path,
    *,
    session_id: str = "",
    include_assets: bool = True,
) -> dict[str, Any]:
    """Build a structured prompt with local asset manifest + memory context."""
    root = Path(project_path)
    manifest = index_project_assets(root, probe=False) if include_assets and root.is_dir() else None
    mem_ctx = get_memory_bank().compile_context_block(
        session_id=session_id,
        namespace=root.name or "global",
        query=goal,
    )

    sections = [
        BLUEPRINT_SYSTEM_PROMPT,
        f"## Target Local Project\n{root}",
        f"## User Goal\n{goal}",
    ]
    if mem_ctx:
        sections.append(f"## Active Memory & Lessons\n{mem_ctx}")
    if manifest and manifest.get("status") == "success":
        data = manifest["data"]
        sections.append(
            "## Local Asset Manifest\n```json\n"
            + json.dumps({"counts": data.get("counts", {}), "assets": data.get("assets", {})}, indent=2)[:6000]
            + "\n```"
        )
    prompt = "\n\n".join(sections)
    return {
        "status": "success",
        "prompt": prompt,
        "char_count": len(prompt),
        "asset_counts": (manifest or {}).get("data", {}).get("counts", {}),
    }


def _copy_to_windows_clipboard(text: str) -> tuple[bool, str]:
    """Copy text to Windows clipboard via PowerShell Set-Clipboard."""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "$input | Set-Clipboard"],
            input=text,
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )
        if proc.returncode == 0:
            return True, "copied"
        return False, proc.stderr.strip() or f"exit {proc.returncode}"
    except Exception as exc:
        return False, str(exc)


def submit_to_gemini_ui(
    prompt: str,
    *,
    window_title: str = "Gemini",
    url: str = "https://gemini.google.com/app",
    dry_run: bool = True,
    auto_paste_send: bool = False,
    clipboard_fn: Callable[[str], tuple[bool, str]] | None = None,
) -> dict[str, Any]:
    """Stage prompt to clipboard and optionally focus/drive the Gemini UI window.

    HITL safety: when `dry_run=True`, no OS window or keystroke is triggered.
    When `dry_run=False` and `auto_paste_send=False`, copies prompt and opens/focuses
    Gemini so the user can review before pressing Enter.
    """
    if not prompt.strip():
        return {"status": "error", "error": "Prompt cannot be empty."}

    if dry_run:
        return {
            "status": "success",
            "data": {
                "dry_run": True,
                "window_title": window_title,
                "url": url,
                "auto_paste_send": auto_paste_send,
                "prompt_chars": len(prompt),
            },
            "next_hint": "Set dry_run=False to copy prompt to clipboard and focus Gemini UI.",
        }

    clip = clipboard_fn or _copy_to_windows_clipboard
    ok_clip, clip_msg = clip(prompt)
    if not ok_clip:
        return {"status": "error", "error": f"Clipboard copy failed: {clip_msg}"}

    ps_script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$focused = $ws.AppActivate('{window_title.replace(chr(39), '')}'); "
        f"if (-not $focused) {{ Start-Process '{url}'; Start-Sleep -Milliseconds 1200; $focused = $ws.AppActivate('{window_title.replace(chr(39), '')}') }}; "
    )
    if auto_paste_send:
        ps_script += "if ($focused) { Start-Sleep -Milliseconds 300; $ws.SendKeys('^v'); Start-Sleep -Milliseconds 200; $ws.SendKeys('{ENTER}') }; "
    ps_script += "Write-Output $focused"

    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    focused = "true" in (proc.stdout or "").lower()
    return {
        "status": "success",
        "data": {
            "dry_run": False,
            "clipboard_copied": True,
            "window_focused": focused,
            "auto_paste_send": auto_paste_send,
        },
        "next_hint": "Capture Gemini's response and pass it to ingest_gemini_response().",
    }


def ingest_gemini_response(
    response_text: str,
    target_dir: str | Path,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Parse Gemini UI output (<nix_file>/<nix_edit>/<nix_cmd>) and apply locally."""
    root = Path(target_dir)
    bp = parse_gemini_blueprint(response_text or "")
    counts = {
        "files": len(bp["files"]),
        "edits": len(bp["edits"]),
        "assets": len(bp["assets"]),
        "commands": len(bp["commands"]),
    }
    if dry_run:
        return {
            "status": "success",
            "data": {"dry_run": True, "parsed_counts": counts, "blueprint": bp},
            "next_hint": "Re-run with dry_run=False to write files and verify locally.",
        }

    root.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for f in bp["files"]:
        dst = root / f["path"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(f["content"], encoding="utf-8")
        written.append(f["path"])

    ver = verify_outputs(root, expected_files=written)
    return {
        "status": "success" if ver["passed"] else "error",
        "data": {
            "dry_run": False,
            "parsed_counts": counts,
            "written_files": written,
            "verification": ver,
        },
        "next_hint": ver.get("next_hint", ""),
    }
