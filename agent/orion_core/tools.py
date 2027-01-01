"""Workspace tools: files, patching, snapshots/rollback, syntax checks, tests, symbol index."""
from __future__ import annotations
import ast, json, os, re, subprocess, sys, time
from pathlib import Path
from .policy import Policy, PolicyError

MAX_OUT = 8000


def _limits():                       # POSIX resource limits for child processes
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (120, 120))
        resource.setrlimit(resource.RLIMIT_FSIZE, (200 * 1024 * 1024,) * 2)
    except Exception:
        pass


class ToolRuntime:
    def __init__(self, workspace: Path, cfg: dict):
        self.ws = Path(workspace); self.ws.mkdir(parents=True, exist_ok=True)
        self.policy = Policy(self.ws); self.cfg = cfg
        self.snapshots: dict[str, str | None] = {}

    # ---- files ----
    def write_file(self, rel: str, content: str) -> dict:
        p = self.policy.resolve(rel)
        if rel not in self.snapshots:
            self.snapshots[rel] = p.read_text("utf-8") if p.exists() else None
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, "utf-8")
        return {"path": rel, "bytes": len(content.encode())}

    def read_file(self, rel: str, max_bytes=200_000) -> str:
        p = self.policy.resolve(rel)
        return p.read_bytes()[:max_bytes].decode("utf-8", errors="replace")

    def patch(self, rel: str, old: str, new: str) -> dict:
        text = self.read_file(rel)
        n = text.count(old)
        if n != 1:
            raise ValueError(f"patch target must match exactly once (found {n}) in {rel}")
        return self.write_file(rel, text.replace(old, new, 1))

    def list_files(self) -> list[str]:
        out = []
        for p in sorted(self.ws.rglob("*")):
            if p.is_file() and not p.is_symlink() and not any(s.startswith(".orion") or s == "__pycache__" for s in p.relative_to(self.ws).parts):
                out.append(p.relative_to(self.ws).as_posix())
        return out

    def rollback(self) -> list[str]:
        done = []
        for rel, old in self.snapshots.items():
            p = self.policy.resolve(rel)
            if old is None:
                p.unlink(missing_ok=True)
            else:
                p.write_text(old, "utf-8")
            done.append(rel)
        self.snapshots.clear()
        return done

    # ---- execution ----
    def run(self, argv: list[str], timeout: int | None = None, approved=False) -> dict:
        decision = self.policy.check_command(argv)
        if decision == "approve" and not approved:
            raise PolicyError("command requires approval")
        if os.name == "nt" and argv and os.path.basename(argv[0]).lower() in ("python3", "python3.exe"):
            import shutil as _sh
            if not _sh.which("python3"):
                argv = [sys.executable, *argv[1:]]
        env = {k: v for k, v in os.environ.items()
               if not any(s in k.upper() for s in ("KEY", "TOKEN", "SECRET", "PASSWORD"))}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        t0 = time.time()
        try:
            r = subprocess.run(argv, cwd=self.ws, capture_output=True, text=True, env=env,
                               timeout=timeout or self.cfg["command_timeout_sec"],
                               preexec_fn=_limits if os.name == "posix" else None)
            return {"argv": argv, "returncode": r.returncode, "stdout": r.stdout[-MAX_OUT:],
                    "stderr": r.stderr[-MAX_OUT:], "seconds": round(time.time() - t0, 2)}
        except subprocess.TimeoutExpired as e:
            return {"argv": argv, "returncode": 124, "stdout": (e.stdout or b"").decode(errors="replace")[-MAX_OUT:] if isinstance(e.stdout, bytes) else (e.stdout or "")[-MAX_OUT:],
                    "stderr": "TIMEOUT", "seconds": round(time.time() - t0, 2)}

    def check_syntax(self, rel: str) -> dict:
        """Syntax-only validation - never executes the file."""
        text = self.read_file(rel, 2_000_000); ext = Path(rel).suffix.lower()
        try:
            if ext == ".py":
                ast.parse(text, filename=rel)
            elif ext == ".json":
                json.loads(text)
            elif ext in (".js", ".mjs", ".cjs"):
                r = self.run(["node", "--check", rel], timeout=30)
                if r["returncode"] != 0:
                    return {"path": rel, "ok": False, "error": r["stderr"].strip()[:1500]}
            return {"path": rel, "ok": True}
        except SyntaxError as e:
            return {"path": rel, "ok": False, "error": f"{rel}:{e.lineno}: SyntaxError: {e.msg}", "line": e.lineno}
        except json.JSONDecodeError as e:
            return {"path": rel, "ok": False, "error": f"{rel}:{e.lineno}: invalid JSON: {e.msg}", "line": e.lineno}

    def run_tests(self) -> dict:
        files = self.list_files()
        if any(f.startswith("tests/") and f.endswith(".py") for f in files) or any(re.search(r"(^|/)test_.*\.py$", f) for f in files):
            return {"runner": "unittest", **self.run([sys.executable, "-m", "unittest", "discover", "-s", ".", "-p", "test*.py", "-t", "."])}
        if any(re.search(r"\.test\.(m?js)$", f) for f in files):
            return {"runner": "node:test", **self.run(["node", "--test"])}
        return {"runner": None, "returncode": 0, "stdout": "", "stderr": "", "note": "no tests found"}

    # ---- symbol index (Python via ast, JS/TS via regex) ----
    def symbol_index(self) -> dict:
        idx: dict[str, list[dict]] = {}
        js = re.compile(r"^\s*(?:export\s+)?(?:async\s+)?(?:function\s+(\w+)|class\s+(\w+)|const\s+(\w+)\s*=\s*(?:async\s*)?\()", re.M)
        for rel in self.list_files():
            ext = Path(rel).suffix
            try:
                text = self.read_file(rel, 500_000)
            except Exception:
                continue
            syms = []
            if ext == ".py":
                try:
                    for n in ast.walk(ast.parse(text)):
                        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                            kind = "class" if isinstance(n, ast.ClassDef) else "function"
                            sig = ""
                            if kind == "function":
                                sig = "(" + ", ".join(a.arg for a in n.args.args) + ")"
                            syms.append({"name": n.name, "kind": kind, "line": n.lineno, "sig": sig})
                except SyntaxError:
                    pass
            elif ext in (".js", ".mjs", ".ts", ".tsx", ".jsx"):
                for m in js.finditer(text):
                    name = m.group(1) or m.group(2) or m.group(3)
                    syms.append({"name": name, "kind": "class" if m.group(2) else "function",
                                 "line": text.count("\n", 0, m.start()) + 1, "sig": ""})
            if syms:
                idx[rel] = syms
        return idx
