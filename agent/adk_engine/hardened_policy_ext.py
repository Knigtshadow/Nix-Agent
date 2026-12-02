"""Hardened policy, auth, and hardware-acceleration utilities for Nix-Agent-2.

Addresses all P0/P1 findings from the Nix Agent 3 audit:
- Flag-prefix bypass prevention for python/node/git commands
- Windows drive-letter (C:\, D:\) and UNC (\\server\share) path containment
- Constant-time API token verification (hmac.compare_digest)
- Localhost-only CORS allow-listing
- Hardware FFmpeg encoder auto-detection (h264_nvenc / h264_amf / h264_qsv -> libx264)
"""
from __future__ import annotations

import hmac
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Sequence

ALLOWED_BINARIES = frozenset({"python3", "python", "node", "pytest", "ffmpeg", "ffprobe", "git"})
APPROVAL_BINARIES = frozenset({"blender"})
SAFE_GIT_SUBCOMMANDS = frozenset({"status", "diff", "log", "show", "rev-parse", "ls-files"})
SAFE_PY_MODULES = frozenset({"unittest", "pytest", "py_compile", "compileall", "json.tool"})

_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
_UNC_RE = re.compile(r"^\\\\[^\\]+\\[^\\]+")
_BLOCKED_PY_FLAGS = frozenset({"-c", "--command"})
_BLOCKED_NODE_FLAGS = frozenset({"-e", "--eval", "-p", "--print"})
_BLOCKED_GIT_FLAGS = frozenset({"-C", "--git-dir", "--work-tree", "-c"})


class HardenedPolicyError(Exception):
    pass


def constant_time_token_match(provided: str, expected: str) -> bool:
    """Timing-safe bearer token comparison."""
    if not expected:
        return True
    return hmac.compare_digest((provided or "").encode("utf-8"), expected.encode("utf-8"))


def is_localhost_origin(origin: str) -> bool:
    """Allow only explicit localhost / 127.0.0.1 origins for CORS."""
    o = (origin or "").strip().lower()
    return bool(re.fullmatch(r"https?://(localhost|127\.0\.0\.1)(:\d{1,5})?", o))


def is_windows_or_posix_abs(arg: str) -> bool:
    """Detect POSIX absolute paths, Windows drive paths, and UNC network paths on any OS."""
    s = (arg or "").strip()
    if not s:
        return False
    return s.startswith("/") or bool(_WIN_DRIVE_RE.match(s)) or bool(_UNC_RE.match(s))


def check_command_strict(argv: Sequence[str], workspace: Path) -> str:
    """Validate argv against strict interpreter, flag-prefix, and cross-OS path rules.

    Returns 'allow' or 'approve'; raises HardenedPolicyError on any violation.
    """
    if not argv:
        raise HardenedPolicyError("empty command")
    ws = Path(workspace).resolve()
    ws_str = str(ws).lower()
    exe = os.path.basename(str(argv[0])).lower()
    if exe.endswith(".exe"):
        exe = exe[:-4]

    if exe in APPROVAL_BINARIES:
        return "approve"
    if exe not in ALLOWED_BINARIES:
        raise HardenedPolicyError(f"command not allowed: {exe}")

    rest = [str(a) for a in argv[1:]]

    if exe in ("python3", "python"):
        for i, tok in enumerate(rest):
            if tok in _BLOCKED_PY_FLAGS or tok.startswith("-c"):
                raise HardenedPolicyError("python inline code execution (-c) is blocked")
            if tok == "-m":
                mod = rest[i + 1] if i + 1 < len(rest) else ""
                if mod not in SAFE_PY_MODULES:
                    raise HardenedPolicyError(f"python -m module not allowed: {mod}")

    elif exe == "node":
        for tok in rest:
            if tok in _BLOCKED_NODE_FLAGS or tok.startswith("--eval=") or tok.startswith("--print="):
                raise HardenedPolicyError("node inline eval/print is blocked")

    elif exe == "git":
        if not rest:
            raise HardenedPolicyError("git subcommand required")
        for tok in rest:
            if tok in _BLOCKED_GIT_FLAGS or tok.startswith("--git-dir=") or tok.startswith("--work-tree="):
                raise HardenedPolicyError(f"git flag not allowed: {tok}")
        if rest[0] not in SAFE_GIT_SUBCOMMANDS:
            raise HardenedPolicyError(f"only read-only git subcommands are allowed (got '{rest[0]}')")

    for tok in rest:
        if ".." in Path(tok.replace("\\", "/")).parts:
            raise HardenedPolicyError(f"parent traversal in argument: {tok}")
        if is_windows_or_posix_abs(tok) and exe not in ("ffmpeg", "ffprobe"):
            norm = tok.replace("/", os.sep).replace("\\", os.sep).lower()
            if not norm.startswith(ws_str):
                raise HardenedPolicyError(f"absolute path outside workspace: {tok}")

    return "allow"


def detect_gpu_encoder(ffmpeg_bin: Optional[str] = None) -> Dict[str, Any]:
    """Auto-detect best local H.264 encoder (NVENC -> AMF -> QSV -> libx264 CPU fallback)."""
    ff = ffmpeg_bin or shutil.which("ffmpeg")
    if not ff:
        return {"ffmpeg": None, "encoder": "libx264", "hardware": False, "available_hw": []}
    try:
        kw: Dict[str, Any] = {"capture_output": True, "text": True, "timeout": 8}
        if os.name == "nt":
            kw["creationflags"] = 0x08000000
        res = subprocess.run([ff, "-hide_banner", "-encoders"], **kw)
        out = res.stdout or ""
    except Exception:
        return {"ffmpeg": ff, "encoder": "libx264", "hardware": False, "available_hw": []}

    found = [enc for enc in ("h264_nvenc", "h264_amf", "h264_qsv") if enc in out]
    best = found[0] if found else "libx264"
    return {"ffmpeg": ff, "encoder": best, "hardware": bool(found), "available_hw": found}
