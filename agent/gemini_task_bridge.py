"""Gemini-to-Internal-Storage Agentic Task Bridge (stdlib only).

Executes agentic Tasks in three tightly coupled stages on the same single-port
Orion backend:

  Stage 1 — Gemini Subscription Process (Backend Gemini Engine + Smart Context):
    Inspects the target storage directory, injects relevant existing file contents
    for ground-truth context, and runs the user's directly signed-in Gemini
    subscription account to produce a concrete execution blueprint (<orion_file>,
    <orion_edit>, <orion_asset>, <orion_cmd>).

  Stage 2 — Internal Orion Grip & Real Storage Execution:
    Parses ("grips") every structured file write, surgical file edit, image/icon
    asset, and build command from Gemini's output and applies them INTERNALLY on
    real system storage (`write_file`, `edit_file`, `create_image`, `create_asset`).

  Stage 3 — Self-Healing Verification:
    Syntax-checks every modified/created file (`check_syntax`) and runs build/test
    commands (`run_command`) in the target storage directory, automatically
    invoking Orion's internal builder if any check needs repair.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable


BLUEPRINT_SYSTEM_PROMPT = """You are the Gemini Architecture & Generation Engine inside Orion's Agentic Tasks pipeline.
Your output is GRIPPED and EXECUTED INTERNALLY on real system storage by Orion's local builder.

Emit concrete execution blocks using these exact tags:

1. Create or overwrite a file (relative to target storage directory):
<orion_file path="relative/path/to/file.ext">
full file contents here
</orion_file>

2. Surgically edit an existing file on storage (exact search-and-replace):
<orion_edit path="relative/path/to/existing.ext">
<old>
exact existing lines
</old>
<new>
replacement lines
</new>
</orion_edit>

3. Generate real PNG/ICO/SVG images or a full app icon pack on storage:
<orion_asset path="assets/icon.png" style="icon" width="512" height="512" text="APP" colors="#2563eb,#7c3aed,#38bdf8" prompt="optional visual prompt" />
(For a complete icon bundle use kind="app_icon_pack" with path="assets/icons".)

4. Run a shell build, compile, or verification command inside the target storage directory:
<orion_cmd>python3 -m py_compile main.py</orion_cmd>

Rules:
- Prefer <orion_edit> for targeted changes to existing files shown in context; use <orion_file> for new files or full rewrites.
- Emit COMPLETE, production-ready code (no placeholders or ellipses).
- Keep paths relative to the target directory (no leading '/' or '..').
- Always include at least one verification <orion_cmd> when building or editing code."""


_FILE_TAG_RE = re.compile(
    r"""<orion_file\s+[^>]*path\s*=\s*["']([^"']+)["'][^>]*>\s*\n?(.*?)\n?</orion_file>""",
    re.S | re.I,
)
_EDIT_TAG_RE = re.compile(
    r"""<orion_edit\s+[^>]*path\s*=\s*["']([^"']+)["'][^>]*>\s*<old>\n?(.*?)\n?</old>\s*<new>\n?(.*?)\n?</new>\s*</orion_edit>""",
    re.S | re.I,
)
_ASSET_TAG_RE = re.compile(r"""<orion_asset\s+([^>]+?)/?>""", re.S | re.I)
_CMD_TAG_RE = re.compile(
    r"""<orion_cmd(?:\s+[^>]*cwd\s*=\s*["']([^"']*)["'][^>]*)?>\s*(.*?)\s*</orion_cmd>""",
    re.S | re.I,
)
_ATTR_RE = re.compile(r"""([a-zA-Z_][a-zA-Z0-9_-]*)\s*=\s*["']([^"']*)["']""")
_FENCED_FILE_RE = re.compile(
    r"""(?:^|\n)(?:#{1,4}\s*(?:File:?\s*)?`?([A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,8})`?\s*\n```[a-zA-Z0-9_-]*\n(.*?)\n```|```[a-zA-Z0-9_-]+:([A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,8})\n(.*?)\n```)""",
    re.S,
)


_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:")


def _clean_rel_path(raw: str) -> str:
    if not raw or "\x00" in raw:
        return ""
    p = raw.strip().replace("\\", "/")
    if not p or p.startswith("/") or _DRIVE_PREFIX_RE.match(p):
        return ""
    parts: list[str] = []
    for seg in p.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            return ""
        parts.append(seg)
    return "/".join(parts)


def _safe_target_child(target_dir: Path, rel: str) -> Path | None:
    if not rel or "\x00" in rel:
        return None
    try:
        base = target_dir.resolve()
        cur = base
        for part in Path(rel).parts:
            cur = cur / part
            if cur.is_symlink():
                return None
        dst = (base / rel).resolve()
        dst.relative_to(base)
        if dst == base:
            return None
        return dst
    except Exception:
        return None


def _clamp_dim(raw: Any, default: int = 256) -> int:
    s = str(raw or "").strip()
    if not s.isdigit():
        return default
    val = int(s)
    if val <= 0:
        return default
    return max(16, min(4096, val))


def parse_gemini_blueprint(text: str) -> dict[str, Any]:
    """Grip structured file writes, surgical edits, image assets, and commands from Gemini output."""
    raw = text or ""
    files: list[dict[str, str]] = []
    seen_paths: set[str] = set()

    file_index: dict[str, int] = {}
    for m in _FILE_TAG_RE.finditer(raw):
        rel = _clean_rel_path(m.group(1))
        if not rel:
            continue
        if rel in file_index:
            files[file_index[rel]] = {"path": rel, "content": m.group(2)}
        else:
            seen_paths.add(rel)
            file_index[rel] = len(files)
            files.append({"path": rel, "content": m.group(2)})

    edits: list[dict[str, str]] = []
    for m in _EDIT_TAG_RE.finditer(raw):
        rel = _clean_rel_path(m.group(1))
        old_t, new_t = m.group(2), m.group(3)
        if rel and old_t:
            edits.append({"path": rel, "old_text": old_t, "new_text": new_t})

    if not files and not edits:
        for m in _FENCED_FILE_RE.finditer(raw):
            rel = _clean_rel_path(m.group(1) or m.group(3) or "")
            body = m.group(2) if m.group(1) else m.group(4)
            if rel and body is not None and rel not in seen_paths:
                seen_paths.add(rel)
                files.append({"path": rel, "content": body})

    assets: list[dict[str, Any]] = []
    for m in _ASSET_TAG_RE.finditer(raw):
        attrs = {k.lower(): v for k, v in _ATTR_RE.findall(m.group(1))}
        rel = _clean_rel_path(attrs.get("path") or "")
        if not rel:
            continue
        colors = [c.strip() for c in (attrs.get("colors") or "").split(",") if c.strip()]
        assets.append({
            "path": rel,
            "kind": attrs.get("kind") or ("app_icon_pack" if not Path(rel).suffix else "image"),
            "style": attrs.get("style") or "icon",
            "width": _clamp_dim(attrs.get("width"), 256),
            "height": _clamp_dim(attrs.get("height"), 256),
            "text": attrs.get("text") or attrs.get("monogram") or "",
            "app_name": attrs.get("app_name") or attrs.get("text") or "App",
            "prompt": attrs.get("prompt") or "",
            "colors": colors or None,
        })

    commands: list[dict[str, str]] = []
    for m in _CMD_TAG_RE.finditer(raw):
        cmd = (m.group(2) or "").strip()
        if cmd:
            raw_cwd = (m.group(1) or "").strip()
            clean_cwd = _clean_rel_path(raw_cwd)
            entry: dict[str, str] = {"cwd": clean_cwd, "command": cmd}
            norm_segs = [seg for seg in raw_cwd.replace("\\", "/").split("/") if seg not in ("", ".")]
            is_root_dot = bool(raw_cwd) and "\x00" not in raw_cwd and not raw_cwd.startswith("/") and not _DRIVE_PREFIX_RE.match(raw_cwd) and len(norm_segs) == 0
            if raw_cwd and not is_root_dot and not clean_cwd:
                entry["unsafe_cwd"] = raw_cwd
            commands.append(entry)

    return {"files": files, "edits": edits, "assets": assets, "commands": commands}


def _collect_target_context(target_dir: Path, goal: str, max_total_chars: int = 14000) -> tuple[list[str], str]:
    """List existing files in target_dir and read contents of relevant files for ground-truth context."""
    existing_files: list[str] = []
    candidate_paths: list[Path] = []
    skip = {"__pycache__", "node_modules", "updates", "data", ".git", ".orion", "backups"}
    try:
        base = target_dir.resolve()
        for p in sorted(target_dir.rglob("*")):
            if len(existing_files) >= 60:
                break
            if p.is_symlink() or not p.is_file():
                continue
            try:
                p.resolve().relative_to(base)
            except (OSError, ValueError):
                continue
            rel_parts = p.relative_to(target_dir).parts
            if any(seg.startswith(".") or seg in skip for seg in rel_parts):
                continue
            rel = p.relative_to(target_dir).as_posix()
            existing_files.append(rel)
            candidate_paths.append(p)
    except OSError:
        return existing_files, ""

    goal_low = (goal or "").lower()
    priority_names = {"main.py", "app.py", "server.py", "index.html", "style.css", "styles.css", "app.js", "package.json", "readme.md"}

    def _score(p: Path) -> tuple[int, int]:
        rel = p.relative_to(target_dir).as_posix().lower()
        mentioned = 2 if (p.name.lower() in goal_low or rel in goal_low) else (1 if p.name.lower() in priority_names else 0)
        try:
            sz = p.stat().st_size
        except OSError:
            sz = 999999
        return (-mentioned, sz)

    snippets: list[str] = []
    used = 0
    for p in sorted(candidate_paths, key=_score)[:6]:
        if used >= max_total_chars:
            break
        if p.suffix.lower() in (".png", ".ico", ".jpg", ".jpeg", ".gif", ".webp", ".apk", ".zip", ".db", ".pyc"):
            continue
        try:
            if p.stat().st_size > 48_000:
                continue
            txt = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel = p.relative_to(target_dir).as_posix()
        chunk = txt[: min(4000, max_total_chars - used)]
        snippets.append(f"### Existing File: `{rel}`\n```\n{chunk}\n```")
        used += len(chunk)
    media_exts = {".mp4", ".mov", ".mkv", ".webm", ".wav", ".mp3", ".m4a", ".srt", ".vtt"}
    media_notes: list[str] = []
    for p in candidate_paths:
        if p.suffix.lower() in media_exts:
            try:
                sz_mb = p.stat().st_size / (1024 * 1024)
                media_notes.append(f"- `{p.relative_to(target_dir).as_posix()}` ({sz_mb:.2f} MB)")
            except OSError:
                pass
    if media_notes:
        snippets.append("### Media Assets Detected\n" + "\n".join(media_notes[:20]))
    return existing_files, "\n\n".join(snippets)


def execute_gemini_bridged_task(
    *,
    tid: str,
    title: str,
    goal: str,
    target_dir: Path,
    model: str,
    effort: str,
    gemini_generate_fn: Callable[[str, str, str], tuple[bool, str, str]],
    safe_path_fn: Callable[[str], Path],
    write_file_fn: Callable[[dict, str], str],
    edit_file_fn: Callable[[dict, str], str] | None = None,
    create_image_fn: Callable[[dict, str], str],
    create_asset_fn: Callable[[dict, str], str],
    check_syntax_fn: Callable[[dict], str],
    run_command_fn: Callable[[dict, str], str],
    fallback_agent_fn: Callable[[str], dict[str, Any]] | None,
    on_event: Callable[[str, dict[str, Any]], None],
    is_cancelled: Callable[[], bool],
) -> dict[str, Any]:
    """Run the 3-stage Gemini-to-Internal-Storage execution pipeline."""
    if Path(str(target_dir)).is_symlink():
        raise ValueError(f"target_dir cannot be a symlink: {target_dir}")
    target_dir = safe_path_fn(str(target_dir))
    if target_dir.is_symlink():
        raise ValueError(f"target_dir cannot be a symlink: {target_dir}")
    target_dir.mkdir(parents=True, exist_ok=True)

    existing_files, file_snippets = _collect_target_context(target_dir, goal)

    # ---------------- Stage 1: Gemini Subscription Process ---------------- #
    on_event("phase", {"phase": "gemini_process", "tool": f"gemini:{model}"})
    prompt = (
        f"{BLUEPRINT_SYSTEM_PROMPT}\n\n"
        f"## Task Title\n{title}\n\n"
        f"## Target Storage Directory\n{target_dir}\n\n"
        f"## Existing Files in Target Directory\n"
        + ("\n".join(f"- {f}" for f in existing_files) if existing_files else "(empty new project directory)")
        + (f"\n\n## Key Existing File Contents\n{file_snippets}" if file_snippets else "")
        + f"\n\n## User Task Goal\n{goal}\n"
    )
    ok_g, gem_text, gem_err = gemini_generate_fn(prompt, model, effort)
    if is_cancelled():
        return {"ok": False, "stopped": True, "response": ""}

    if not ok_g or not (gem_text or "").strip():
        on_event("phase", {"phase": "internal_build", "tool": "fallback_agent"})
        if fallback_agent_fn is not None:
            return fallback_agent_fn(
                f"Gemini blueprint step returned an error ({(gem_err or '')[:160]}). Execute the task directly in `{target_dir}`:\n\n{goal}"
            )
        return {"ok": False, "error": gem_err or "Gemini backend returned no output", "response": ""}

    # ---------------- Stage 2: Grip & Apply Internally on Storage --------- #
    bp = parse_gemini_blueprint(gem_text)
    n_files = len(bp["files"])
    n_edits = len(bp["edits"])
    n_assets = len(bp["assets"])
    n_cmds = len(bp["commands"])
    on_event("phase", {"phase": "internal_build", "tool": f"grip({n_files} files, {n_edits} edits, {n_assets} assets, {n_cmds} cmds)"})

    summary_lines: list[str] = [
        "### Gemini → Internal Storage Build Summary",
        f"- **Model:** `{model}`",
        f"- **Target Storage:** `{target_dir}`",
        f"- **Gripped from Gemini:** {n_files} file(s), {n_edits} surgical edit(s), {n_assets} asset(s), {n_cmds} command(s)",
    ]

    if n_files == 0 and n_edits == 0 and n_assets == 0 and n_cmds == 0:
        if fallback_agent_fn is not None:
            on_event("phase", {"phase": "internal_build", "tool": "orion_internal_builder"})
            return fallback_agent_fn(
                f"Build and apply the following Gemini-designed plan internally inside `{target_dir}` using your real filesystem, asset, and command tools, then verify every file:\n\n"
                f"## Original Goal\n{goal}\n\n## Gripped Gemini Plan\n{gem_text[:12000]}"
            )
        return {"ok": True, "response": gem_text}

    touched_paths: list[str] = []
    syntax_issues: list[str] = []
    cmd_failures: list[str] = []

    for f in bp["files"]:
        if is_cancelled():
            return {"ok": False, "stopped": True, "response": "\n".join(summary_lines)}
        dst = _safe_target_child(target_dir, f["path"])
        if dst is None:
            syntax_issues.append(f"blocked unsafe path: {f['path']}")
            continue
        on_event("tool", {"name": "write_file", "args": {"path": str(dst)}})
        out = write_file_fn({"path": str(dst), "content": f["content"]}, tid)
        ok_w = not (out or "").strip().lower().startswith(("tool error", "error"))
        on_event("tool_result", {"ok": ok_w, "output": out})
        if ok_w:
            touched_paths.append(str(dst))
            on_event("artifact", {"kind": "file", "path": str(dst)})
            summary_lines.append(f"- Wrote `{f['path']}` ({len(f['content'])} chars)")
        else:
            syntax_issues.append(f"write_file failed on {f['path']}: {out}")

    for ed in bp["edits"]:
        if is_cancelled():
            return {"ok": False, "stopped": True, "response": "\n".join(summary_lines)}
        dst = _safe_target_child(target_dir, ed["path"])
        if dst is None:
            syntax_issues.append(f"blocked unsafe edit path: {ed['path']}")
            continue
        if edit_file_fn is not None and dst.is_file():
            on_event("tool", {"name": "edit_file", "args": {"path": str(dst)}})
            out = edit_file_fn({"path": str(dst), "old_text": ed["old_text"], "new_text": ed["new_text"]}, tid)
            ok_e = (out or "").strip().lower().startswith("edited ")
            on_event("tool_result", {"ok": ok_e, "output": out})
            if ok_e:
                if str(dst) not in touched_paths:
                    touched_paths.append(str(dst))
                on_event("artifact", {"kind": "file", "path": str(dst)})
                summary_lines.append(f"- Edited `{ed['path']}` ({out})")
            else:
                syntax_issues.append(f"edit_file failed on {ed['path']}: {out}")
        else:
            reason = "edit_file unavailable" if edit_file_fn is None else "target file does not exist"
            syntax_issues.append(f"edit_file skipped on {ed['path']}: {reason}")

    for a in bp["assets"]:
        if is_cancelled():
            return {"ok": False, "stopped": True, "response": "\n".join(summary_lines)}
        dst = _safe_target_child(target_dir, a["path"])
        if dst is None:
            syntax_issues.append(f"blocked unsafe asset path: {a['path']}")
            continue
        if a["kind"] == "app_icon_pack":
            on_event("tool", {"name": "create_asset", "args": {"path": str(dst), "kind": "app_icon_pack"}})
            out = create_asset_fn({
                "path": str(dst), "kind": "app_icon_pack",
                "app_name": a["app_name"], "monogram": a["text"], "colors": a["colors"],
            }, tid)
        else:
            on_event("tool", {"name": "create_image", "args": {"path": str(dst), "style": a["style"]}})
            out = create_image_fn({
                "path": str(dst), "prompt": a["prompt"], "width": a["width"],
                "height": a["height"], "style": a["style"], "text": a["text"], "colors": a["colors"],
            }, tid)
        ok_a = False
        if out:
            try:
                _parsed_a = json.loads(out)
                if isinstance(_parsed_a, dict):
                    ok_a = bool(_parsed_a.get("ok"))
            except Exception:
                _low_a = out.lower()
                ok_a = '"ok": true' in _low_a or '"ok":true' in _low_a
        on_event("tool_result", {"ok": ok_a, "output": (out or "")[:200]})
        if ok_a:
            on_event("artifact", {"kind": "image", "path": str(dst)})
            summary_lines.append(f"- Created asset `{a['path']}`")
        else:
            syntax_issues.append(f"asset creation failed on {a['path']}: {(out or '')[:160]}")

    # ---------------- Stage 3: Verify Syntax & Run Build Commands --------- #
    on_event("phase", {"phase": "verifying", "tool": "check_syntax"})
    for fp in touched_paths:
        if is_cancelled():
            return {"ok": False, "stopped": True, "response": "\n".join(summary_lines)}
        chk = check_syntax_fn({"path": fp})
        if (chk or "").strip().lower().startswith(("syntax error", "check_syntax error")):
            syntax_issues.append(f"{fp}: {chk}")
            on_event("tool_result", {"ok": False, "output": (chk or "")[:200]})

    for c in bp["commands"]:
        if is_cancelled():
            return {"ok": False, "stopped": True, "response": "\n".join(summary_lines)}
        if c.get("unsafe_cwd"):
            cmd_failures.append(f"blocked unsafe cwd: {c['unsafe_cwd']}")
            continue
        run_dir = _safe_target_child(target_dir, c["cwd"]) if c["cwd"] else target_dir
        if run_dir is None:
            cmd_failures.append(f"blocked unsafe cwd: {c['cwd']}")
            continue
        on_event("tool", {"name": "run_command", "args": {"command": c["command"], "cwd": str(run_dir)}})
        out = run_command_fn({"command": c["command"], "cwd": str(run_dir), "timeout": 120}, tid)
        ok_c = bool(re.match(r"^exit\s+0(?:\b|$)", (out or "").strip()))
        on_event("tool_result", {"ok": ok_c, "output": (out or "")[:240]})
        first_line = (out or "error").splitlines()[0] if (out or "").splitlines() else "error"
        summary_lines.append(f"- Ran `{c['command']}` → {'OK' if ok_c else first_line}")
        if not ok_c:
            cmd_failures.append(f"`{c['command']}`: {(out or '')[:400]}")

    healed_ok = True
    if syntax_issues or cmd_failures:
        healed_ok = False
        if fallback_agent_fn is not None and not is_cancelled():
            on_event("phase", {"phase": "verifying", "tool": "self_heal"})
            issues_txt = "\n".join(syntax_issues + cmd_failures)
            heal_res = fallback_agent_fn(
                f"Files were built in `{target_dir}` from Gemini's blueprint, but verification found issues:\n{issues_txt}\n\n"
                "Fix these errors directly on disk and re-verify until everything passes."
            )
            if is_cancelled():
                return {"ok": False, "stopped": True, "response": "\n".join(summary_lines), "issues": syntax_issues + cmd_failures}
            healed_ok = bool(isinstance(heal_res, dict) and heal_res.get("ok", False))
            if isinstance(heal_res, dict) and heal_res.get("response"):
                summary_lines.append("\n### Verification & Self-Heal Notes\n" + str(heal_res["response"])[:2500])

    if not syntax_issues and not cmd_failures:
        summary_lines.append("\n**Status:** All files, edits, assets, and verification checks succeeded on storage.")
    elif not healed_ok:
        summary_lines.append("\n**Status:** Verification detected unresolved issues: " + "; ".join((syntax_issues + cmd_failures)[:5]))
    return {"ok": healed_ok, "response": "\n".join(summary_lines), "issues": syntax_issues + cmd_failures}
