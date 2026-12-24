"""Official Claude Agent SDK Universal Agent for Nix Agent 2 (reusable across Nix & Blender)."""

from __future__ import annotations

import json
import os
import subprocess
from typing import Any, Dict, List

from .gateway import NixUniversalGateway


def get_sdk_python() -> str:
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    candidates = [
        os.path.join(appdata, "Blender Foundation", "Blender", "5.2", "config", "aether_sdk_venv", "Scripts", "python.exe"),
        os.path.join(os.path.dirname(__file__), ".venv", "Scripts", "python.exe"),
    ]
    for p in candidates:
        if os.path.isfile(p):
            return p
    return ""


def is_sdk_installed() -> bool:
    py = get_sdk_python()
    if not py:
        return False
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run([py, "-c", "import claude_agent_sdk; print('OK')"], capture_output=True, text=True, timeout=10, creationflags=flags)
        return res.returncode == 0 and "OK" in (res.stdout or "")
    except Exception:
        return False


class NixClaudeSDKAgent:
    """Drop-in Official Claude Agent SDK runner for Nix Agent 2 with multi-provider gateway."""

    def __init__(
        self,
        provider: str = "antigravity_cli",
        model: str = "gemini-4-neon-medium",
        blender_bridge_url: str = "http://127.0.0.1:18434",
    ) -> None:
        self.provider = provider
        self.model = model
        self.blender_bridge_url = blender_bridge_url
        self.gateway = NixUniversalGateway(provider=provider, model=model)

    def run_sync(self, prompt: str, system_prompt: str = "", max_turns: int = 10) -> Dict[str, Any]:
        py = get_sdk_python()
        if not py or not is_sdk_installed():
            return {"ok": False, "error": "Official claude-agent-sdk venv not installed."}

        runner = os.path.join(
            os.environ.get("APPDATA") or os.path.expanduser("~"),
            "Blender Foundation",
            "Blender",
            "5.2",
            "scripts",
            "addons",
            "aether_agent",
            "sdk_sidecar",
            "aether_claude_agent.py",
        )
        self.gateway.start()
        try:
            cmd = [
                py,
                runner,
                "--prompt", prompt,
                "--system-prompt", system_prompt,
                "--provider", self.provider,
                "--model", self.model,
                "--bridge-url", self.blender_bridge_url,
                "--gateway-url", self.gateway.base_url,
                "--max-turns", str(max_turns),
            ]
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, creationflags=flags, encoding="utf-8", errors="replace")
            events: List[Dict[str, Any]] = []
            for line in (proc.stdout or "").splitlines():
                line = line.strip()
                if line.startswith("{"):
                    try:
                        events.append(json.loads(line))
                    except Exception:
                        pass
            return {"ok": proc.returncode == 0, "events": events, "stderr": (proc.stderr or "")[-400:]}
        finally:
            self.gateway.stop()
