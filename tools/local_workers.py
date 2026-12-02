"""Extended Local MCP Workers & Specialist Sub-Agents for Nix-Agent-2 (stdlib only).

Implements Google's "Agent-as-a-Tool" + structured MCP worker patterns:
  - Every tool returns a structured status dictionary:
      {"status": "success" | "error", "data": ..., "next_hint": "..."}
  - Asset Indexer Worker: scans local project folders using ``os.walk`` with
    in-place pruning of ``SKIP_DIRS`` and dotfiles, parallelized ``ffprobe``
    probing with ``(abs_path, mtime_ns, size)`` caching.
  - Media/FFprobe/FFmpeg Worker: inspects media streams and executes
    deterministic local media assembly with explicit stream mapping and
    timeout guards.
  - Specialist Sub-Agent Router (``delegate_specialist``): isolates roles
    (asset_indexer, media_editor, code_builder, qa_verifier).
  - Stdio MCP Server (``python tools/local_workers.py``) compatible with
    MCP JSON-RPC 2.0 (UTF-8 stdio, ``ping``, ``notifications/*`` ignore,
    ``-32700`` parse errors, and per-call exception barrier).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
from typing import Any

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}
AUDIO_EXTS = {".mp3", ".wav", ".aac", ".flac", ".ogg", ".m4a"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".bmp", ".ico"}
CODE_EXTS = {".py", ".js", ".ts", ".html", ".css", ".json", ".yaml", ".yml", ".sh", ".ps1", ".cmd"}
DOC_EXTS = {".md", ".txt", ".pdf", ".docx", ".csv"}

SKIP_DIRS = {"__pycache__", "node_modules", ".git", ".nix", "backups", "updates"}

_VOICE_TOKEN_RE = re.compile(r"(?:^|[^a-z0-9])(?:voice|voiceover|vo|narration)(?:[^a-z0-9]|$)")

_PROBE_CACHE_LOCK = threading.Lock()
_PROBE_CACHE: dict[tuple[str, int, int], dict[str, Any]] = {}
_PROBE_CACHE_MAX = 2048


def _ok(data: Any, next_hint: str = "") -> dict[str, Any]:
    return {"status": "success", "data": data, "next_hint": next_hint}


def _err(message: str, next_hint: str = "", data: Any = None) -> dict[str, Any]:
    return {"status": "error", "error": message, "data": data, "next_hint": next_hint}


def _classify_media_bucket(rel_path: str, ext: str) -> str:
    low = rel_path.lower()
    if ext in VIDEO_EXTS:
        if "b-roll" in low or "broll" in low or "b_roll" in low:
            return "b_roll"
        if "a-roll" in low or "aroll" in low or "a_roll" in low:
            return "a_roll"
        return "video"
    if ext in AUDIO_EXTS:
        if "sfx" in low or "sound" in low or "effect" in low:
            return "sfx"
        if "music" in low or "bgm" in low or "track" in low:
            return "music"
        if _VOICE_TOKEN_RE.search(low):
            return "voice"
        return "audio"
    if ext in IMAGE_EXTS:
        return "image"
    if ext in CODE_EXTS:
        return "code"
    if ext in DOC_EXTS:
        return "docs"
    return "other"


def probe_media(file_path: str | Path, *, timeout: float = 15.0) -> dict[str, Any]:
    """Inspect a local video/audio file using ffprobe with (abs_path, mtime_ns, size) caching."""
    p = Path(file_path)
    if not p.is_file():
        return _err(f"File not found: {p}", next_hint="Verify the file path exists on local storage.")

    try:
        st = p.stat()
    except OSError as exc:
        return _err(f"Cannot stat file {p}: {exc}")

    abs_str = str(p.resolve())
    cache_key = (abs_str, st.st_mtime_ns, st.st_size)

    with _PROBE_CACHE_LOCK:
        cached = _PROBE_CACHE.get(cache_key)
        if cached is not None:
            return _ok(dict(cached))

    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return _ok(
            {"path": str(p), "size_bytes": st.st_size, "ffprobe_available": False, "streams": []},
            next_hint="Install ffmpeg/ffprobe for full stream duration and codec inspection.",
        )
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(p)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(1.0, float(timeout)),
            check=False,
        )
        if proc.returncode != 0:
            return _err(f"ffprobe failed (exit {proc.returncode}): {(proc.stderr or '').strip()[:200]}")
        info = json.loads(proc.stdout or "{}")
        streams = [
            {
                "codec_type": s.get("codec_type"),
                "codec_name": s.get("codec_name"),
                "width": s.get("width"),
                "height": s.get("height"),
                "sample_rate": s.get("sample_rate"),
            }
            for s in (info.get("streams") or [])
        ]
        duration = float((info.get("format") or {}).get("duration") or 0.0)
        data = {
            "path": str(p),
            "size_bytes": st.st_size,
            "ffprobe_available": True,
            "duration_sec": duration,
            "streams": streams,
        }
        with _PROBE_CACHE_LOCK:
            if len(_PROBE_CACHE) >= _PROBE_CACHE_MAX:
                _PROBE_CACHE.pop(next(iter(_PROBE_CACHE)))
            _PROBE_CACHE[cache_key] = dict(data)
        return _ok(data)
    except subprocess.TimeoutExpired:
        return _err(f"ffprobe timed out after {timeout:.0f}s for {p}")
    except Exception as exc:
        return _err(f"probe_media error: {exc}")


def index_project_assets(project_path: str | Path, *, probe: bool = False, max_files: int = 300) -> dict[str, Any]:
    """Scan a local project directory using pruned ``os.walk`` and return a categorized asset manifest."""
    root = Path(project_path)
    if not root.is_dir():
        return _err(f"Project directory not found: {root}", next_hint="Provide an existing local directory path.")

    limit = max(1, int(max_files))
    buckets: dict[str, list[dict[str, Any]]] = {
        "a_roll": [],
        "b_roll": [],
        "video": [],
        "music": [],
        "sfx": [],
        "voice": [],
        "audio": [],
        "image": [],
        "code": [],
        "docs": [],
        "other": [],
    }
    total = 0
    truncated = False
    media_entries_to_probe: list[dict[str, Any]] = []

    for dirpath, dirnames, filenames in os.walk(root):
        # Prune skipped directories and dotfiles in-place so os.walk never descends into them
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS)
        filenames.sort()

        for fname in filenames:
            if fname.startswith("."):
                continue
            p = Path(dirpath) / fname
            if not p.is_file():
                continue
            if total >= limit:
                truncated = True
                break
            rel = p.relative_to(root).as_posix()
            ext = p.suffix.lower()
            bucket = _classify_media_bucket(rel, ext)
            try:
                size_bytes = p.stat().st_size
            except OSError:
                continue
            entry: dict[str, Any] = {
                "path": rel,
                "abs_path": str(p),
                "size_bytes": size_bytes,
                "ext": ext,
            }
            buckets[bucket].append(entry)
            if probe and ext in (VIDEO_EXTS | AUDIO_EXTS):
                media_entries_to_probe.append(entry)
            total += 1

        if truncated:
            break

    if probe and media_entries_to_probe:
        workers = min(8, max(1, os.cpu_count() or 4), len(media_entries_to_probe))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            future_map = {pool.submit(probe_media, item["abs_path"]): item for item in media_entries_to_probe}
            for fut in as_completed(future_map):
                item = future_map[fut]
                try:
                    pr = fut.result()
                    if pr.get("status") == "success":
                        item["media"] = pr["data"]
                except Exception:
                    pass

    counts = {k: len(v) for k, v in buckets.items() if v}
    return _ok(
        {
            "project_path": str(root),
            "total_files": total,
            "max_files": limit,
            "truncated": truncated,
            "counts": counts,
            "assets": {k: v for k, v in buckets.items() if v},
        },
        next_hint="Pass this manifest to Gemini or assemble_media_plan to plan edits.",
    )


def assemble_media_plan(
    output_path: str | Path,
    inputs: list[str],
    *,
    mode: str = "concat",
    dry_run: bool = True,
    timeout: float = 300.0,
) -> dict[str, Any]:
    """Build or execute a deterministic ffmpeg media assembly command locally."""
    out = Path(output_path)
    if not inputs:
        return _err("No input media files provided.", next_hint="Provide at least one input media path.")
    missing = [i for i in inputs if not Path(i).is_file()]
    if missing:
        return _err(f"Missing input files: {missing}", next_hint="Check input paths from index_project_assets.")

    ffmpeg = shutil.which("ffmpeg")
    if mode == "concat":
        cmd = [ffmpeg or "ffmpeg", "-y"]
        for inp in inputs:
            cmd.extend(["-i", str(inp)])
        n = len(inputs)
        cmd.extend(["-filter_complex", f"concat=n={n}:v=1:a=1[v][a]", "-map", "[v]", "-map", "[a]", str(out)])
    elif mode == "audio_overlay":
        if len(inputs) < 2:
            return _err("audio_overlay requires [video_path, audio_path].")
        cmd = [
            ffmpeg or "ffmpeg", "-y",
            "-i", str(inputs[0]), "-i", str(inputs[1]),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-shortest", str(out),
        ]
    else:
        return _err(f"Unsupported mode '{mode}'. Use 'concat' or 'audio_overlay'.")

    if dry_run:
        return _ok(
            {"dry_run": True, "command": cmd, "output_path": str(out), "ffmpeg_available": bool(ffmpeg)},
            next_hint="Re-run with dry_run=False after user/HITL approval to render output.",
        )

    if not ffmpeg:
        return _err("ffmpeg is not installed on PATH.", next_hint="Install ffmpeg to render media locally.")

    out.parent.mkdir(parents=True, exist_ok=True)
    run_timeout = max(1.0, float(timeout))
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=run_timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return _err(f"ffmpeg timed out after {run_timeout:.0f}s while rendering {out}")
    except Exception as exc:
        return _err(f"ffmpeg execution error: {exc}")

    if proc.returncode != 0:
        return _err(f"ffmpeg failed (exit {proc.returncode}): {(proc.stderr or '')[-300:]}")
    return _ok({"dry_run": False, "output_path": str(out), "size_bytes": out.stat().st_size if out.exists() else 0})


def delegate_specialist(
    role: str,
    task: str,
    project_path: str | Path,
    *,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Agent-as-a-Tool specialist dispatcher returning structured status dicts."""
    role_norm = (role or "").strip().lower()
    extra = extra or {}
    if role_norm == "asset_indexer":
        return index_project_assets(
            project_path,
            probe=bool(extra.get("probe", False)),
            max_files=int(extra.get("max_files", 300)),
        )
    if role_norm == "media_editor":
        out_path = extra.get("output_path") or str(Path(project_path) / "output_render.mp4")
        inputs = extra.get("inputs") or []
        return assemble_media_plan(
            out_path,
            inputs,
            mode=str(extra.get("mode", "concat")),
            dry_run=bool(extra.get("dry_run", True)),
            timeout=float(extra.get("timeout", 300.0)),
        )
    if role_norm == "qa_verifier":
        from loop_agent import verify_outputs
        return verify_outputs(
            Path(project_path),
            expected_files=extra.get("expected_files"),
            media_files=extra.get("media_files"),
        )
    if role_norm == "code_builder":
        return _ok(
            {"role": "code_builder", "project_path": str(project_path), "task": task},
            next_hint="Route code_builder tasks through LoopAgent + gemini_task_bridge.",
        )
    return _err(
        f"Unknown specialist role '{role}'.",
        next_hint="Use one of: asset_indexer, media_editor, code_builder, qa_verifier.",
    )


# --------------------------------------------------------------------------- #
# Minimal Stdio MCP Server (JSON-RPC 2.0 over stdin/stdout)
# --------------------------------------------------------------------------- #
MCP_TOOLS = [
    {
        "name": "index_project_assets",
        "description": "Scan a local project folder and categorize A-roll, B-roll, music, SFX, images, and code.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_path": {"type": "string"},
                "probe": {"type": "boolean"},
                "max_files": {"type": "integer", "minimum": 1},
            },
            "required": ["project_path"],
        },
    },
    {
        "name": "probe_media",
        "description": "Inspect local video/audio file streams and duration via ffprobe.",
        "inputSchema": {
            "type": "object",
            "properties": {"file_path": {"type": "string"}},
            "required": ["file_path"],
        },
    },
    {
        "name": "assemble_media_plan",
        "description": "Build or run a deterministic ffmpeg media assembly command locally.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "output_path": {"type": "string"},
                "inputs": {"type": "array", "items": {"type": "string"}},
                "mode": {"type": "string", "enum": ["concat", "audio_overlay"]},
                "dry_run": {"type": "boolean"},
            },
            "required": ["output_path", "inputs"],
        },
    },
    {
        "name": "delegate_specialist",
        "description": "Delegate a scoped task to a specialist sub-agent (asset_indexer, media_editor, code_builder, qa_verifier).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "role": {"type": "string", "enum": ["asset_indexer", "media_editor", "code_builder", "qa_verifier"]},
                "task": {"type": "string"},
                "project_path": {"type": "string"},
                "extra": {"type": "object"},
            },
            "required": ["role", "task", "project_path"],
        },
    },
]


def _dispatch_mcp_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(args, dict):
        return _err(f"Tool '{name}' arguments must be a JSON object.")
    if name == "index_project_assets":
        if "project_path" not in args:
            return _err("Missing required argument: project_path")
        return index_project_assets(
            args["project_path"],
            probe=bool(args.get("probe", False)),
            max_files=int(args.get("max_files", 300)),
        )
    if name == "probe_media":
        if "file_path" not in args:
            return _err("Missing required argument: file_path")
        return probe_media(args["file_path"])
    if name == "assemble_media_plan":
        if "output_path" not in args:
            return _err("Missing required argument: output_path")
        return assemble_media_plan(
            args["output_path"],
            args.get("inputs") or [],
            mode=str(args.get("mode", "concat")),
            dry_run=bool(args.get("dry_run", True)),
        )
    if name == "delegate_specialist":
        if "role" not in args or "project_path" not in args:
            return _err("Missing required arguments: role and project_path")
        return delegate_specialist(
            args["role"],
            args.get("task", ""),
            args["project_path"],
            extra=args.get("extra"),
        )
    return _err(f"Unknown tool: {name}")


def _write_jsonrpc(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def run_stdio_mcp_server() -> None:
    """Serve MCP tools over JSON-RPC 2.0 stdin/stdout with UTF-8 pipes and exception barriers."""
    if hasattr(sys.stdin, "reconfigure"):
        try:
            sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            _write_jsonrpc({
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            })
            continue

        if not isinstance(req, dict):
            _write_jsonrpc({
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "Invalid Request: expected JSON object"},
            })
            continue

        rid = req.get("id")
        method = req.get("method")
        params = req.get("params")
        if not isinstance(params, dict):
            params = {}

        # Silently ignore JSON-RPC notifications (notifications/* or missing id)
        if rid is None or (isinstance(method, str) and method.startswith("notifications/")):
            continue

        if method == "initialize":
            result: dict[str, Any] = {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "nix_local_workers", "version": "1.1.0"},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": MCP_TOOLS}
        elif method == "tools/call":
            try:
                tool_out = _dispatch_mcp_tool(
                    str(params.get("name") or ""),
                    params.get("arguments") if isinstance(params.get("arguments"), dict) else {},
                )
            except Exception as exc:
                tool_out = _err(f"Unhandled tool error: {exc}")
            result = {
                "content": [{"type": "text", "text": json.dumps(tool_out, ensure_ascii=False)}],
                "isError": tool_out.get("status") != "success",
            }
        else:
            _write_jsonrpc({
                "jsonrpc": "2.0",
                "id": rid,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            })
            continue

        _write_jsonrpc({"jsonrpc": "2.0", "id": rid, "result": result})


if __name__ == "__main__":
    run_stdio_mcp_server()
