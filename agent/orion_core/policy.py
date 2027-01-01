"""Sandbox policy: path containment, command allow-list, secret scrubbing.

This is defence-in-depth, NOT a security boundary against hostile code. Generated code
runs with your OS privileges; use the provided Dockerfile for real isolation.
"""
from __future__ import annotations
import os, re, shlex
from pathlib import Path


class PolicyError(Exception):
    pass


SECRET_RE = re.compile(r"(AIza[0-9A-Za-z_\-]{30,}|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{30,}|"
                       r"-----BEGIN [A-Z ]*PRIVATE KEY-----)")
SAFE_GIT = {"status", "diff", "log", "show", "rev-parse", "ls-files"}
PY_MODULES = {"unittest", "pytest", "py_compile", "compileall", "json.tool"}
ALLOWED = {"python3", "python", "node", "pytest", "ffmpeg", "ffprobe", "git"}
APPROVAL = {"blender"}          # allowed only after human approval


class Policy:
    def __init__(self, workspace: Path):
        self.ws = Path(workspace).resolve()

    def resolve(self, rel: str) -> Path:
        if not rel or "\x00" in rel:
            raise PolicyError("empty or invalid path")
        p = (self.ws / rel).resolve() if not os.path.isabs(rel) else Path(rel).resolve()
        if p != self.ws and self.ws not in p.parents:
            raise PolicyError(f"path escapes workspace: {rel}")
        cur = p
        while cur != self.ws and cur != cur.parent:
            if cur.is_symlink():
                raise PolicyError(f"symlink not allowed: {rel}")
            cur = cur.parent
        return p

    def check_command(self, argv: list[str]) -> str:
        """Return 'allow' or 'approve'; raise PolicyError for hard blocks."""
        if not argv:
            raise PolicyError("empty command")
        exe = os.path.basename(argv[0])
        if os.name == "nt" and exe.lower().endswith(".exe"):
            exe = exe[:-4]
        if exe in APPROVAL:
            return "approve"
        if exe not in ALLOWED:
            raise PolicyError(f"command not allowed: {exe}")
        rest = argv[1:]
        if exe in ("python3", "python"):
            if rest and rest[0] == "-c":
                raise PolicyError("python -c is blocked")
            if rest and rest[0] == "-m" and (len(rest) < 2 or rest[1] not in PY_MODULES):
                raise PolicyError("python -m module not allowed")
        if exe == "git" and (not rest or rest[0] not in SAFE_GIT):
            raise PolicyError("only read-only git subcommands are allowed")
        if exe == "node" and rest and rest[0] in ("-e", "--eval", "-p", "--print"):
            raise PolicyError("node eval is blocked")
        for a in rest:
            if a.startswith("/") and not a.startswith(str(self.ws)) and exe not in ("ffmpeg", "ffprobe"):
                raise PolicyError(f"absolute path outside workspace: {a}")
            if ".." in Path(a).parts:
                raise PolicyError("parent traversal in argument")
        return "allow"

    def explain(self, argv_or_str) -> dict:
        argv = shlex.split(argv_or_str) if isinstance(argv_or_str, str) else list(argv_or_str)
        try:
            return {"decision": self.check_command(argv), "reason": "ok"}
        except PolicyError as e:
            return {"decision": "deny", "reason": str(e)}

    @staticmethod
    def scrub(text: str) -> str:
        return SECRET_RE.sub("[REDACTED]", text or "")
