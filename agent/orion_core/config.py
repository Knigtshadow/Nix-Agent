"""Layered configuration: defaults < config.json < config.local.json < environment."""
from __future__ import annotations
import copy, json, os, shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # backend-python/
PROJECT_ROOT = ROOT.parent


def _ensure_ffmpeg_on_path() -> None:
    if shutil.which("ffmpeg"):
        return
    base = Path(os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages"))
    if base.is_dir():
        for exe in base.rglob("ffmpeg.exe"):
            os.environ["PATH"] = str(exe.parent) + os.pathsep + os.environ.get("PATH", "")
            return


_ensure_ffmpeg_on_path()

DEFAULTS = {
    "host": "127.0.0.1",
    "port": 8765,
    "data_dir": "data",
    "skills_dir": "skills",
    "api_token": "",                      # empty = no auth (local use only)
    "gemini_api_key": "",                 # or env GEMINI_API_KEY, or config.local.json
    # Model ids are CONFIG, not code. Verify against Google's current model list.
    "gemini_models": {"fast": "gemini-3.6-flash", "smart": "gemini-4-argon"},
    "orion_engine_enabled": False,
    "orion_engine_models": {"smart": "gemini-4-neon-high", "fast": "gemini-4-hydrogen-high"},
    "local_openai": {"base_url": "", "model": "", "api_key": ""},   # LM Studio / Ollama
    "routing_priority": ["gemini", "local_openai"],
    "circuit_breaker": {"threshold": 3, "cooldown_sec": 30.0},
    "request_timeout_sec": 90,
    "max_parallel_steps": 4,
    "max_step_retries": 2,
    "max_fix_rounds": 3,
    "command_timeout_sec": 120,
    "execute_generated_code": True,       # run tests of generated code (use Docker for isolation)
    "require_approval": False,            # pause on steps flagged risky
    "approval_timeout_sec": 600,
    "serve_frontends": True,
}


def _merge(a: dict, b: dict) -> dict:
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(a.get(k), dict):
            _merge(a[k], v)
        else:
            a[k] = v
    return a


def load(overrides: dict | None = None) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    for name in ("config.json", "config.local.json"):
        p = ROOT / name
        if p.exists():
            _merge(cfg, json.loads(p.read_text("utf-8")))
    env = os.environ
    if env.get("GEMINI_API_KEY"):
        cfg["gemini_api_key"] = env["GEMINI_API_KEY"]
    if env.get("ORION_API_TOKEN"):
        cfg["api_token"] = env["ORION_API_TOKEN"]
    if env.get("ORION_HOST"):
        cfg["host"] = env["ORION_HOST"]
    if env.get("ORION_PORT"):
        cfg["port"] = int(env["ORION_PORT"])
    if env.get("ORION_DATA_DIR"):
        cfg["data_dir"] = env["ORION_DATA_DIR"]
    if env.get("ORION_GEMINI_FAST"):
        cfg["gemini_models"]["fast"] = env["ORION_GEMINI_FAST"]
    if env.get("ORION_GEMINI_SMART"):
        cfg["gemini_models"]["smart"] = env["ORION_GEMINI_SMART"]
    if env.get("ORION_ENGINE_ENABLED") == "1":
        cfg["orion_engine_enabled"] = True
    if overrides:
        _merge(cfg, overrides)
    for key in ("data_dir", "skills_dir"):
        p = Path(cfg[key])
        cfg[key] = str(p if p.is_absolute() else ROOT / p)
    return cfg
