"""CLI entry point for nix-mcp."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .client import NixClient
from .config import load_config


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="nix-mcp",
        description="Nix Agent MCP server and OpenAI-compatible gateway.",
    )
    parser.add_argument("--config", help="Path to config.yaml or config.json")
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("run", help="Run stdio MCP server (default)")

    p_proxy = sub.add_parser("proxy", help="Run OpenAI-compatible HTTP proxy")
    p_proxy.add_argument("--host", help="Bind host (default 127.0.0.1)")
    p_proxy.add_argument("--port", type=int, help="Bind port (default 8765)")

    p_login = sub.add_parser("login", help="Sign in to your Nix Agent Google account")
    p_login.add_argument("--force", action="store_true", help="Force a fresh browser sign-in")
    p_login.add_argument("--mode", choices=["auto", "language_server", "nix_cli", "oauth"], default="auto")

    sub.add_parser("logout", help="Clear saved standalone OAuth credentials")

    p_models = sub.add_parser("models", help="List available models from your account")
    p_models.add_argument("--refresh", action="store_true", help="Force refresh")
    p_models.add_argument("--all", action="store_true", help="Include internal/tab models")
    p_models.add_argument("--json", action="store_true", help="Output JSON")

    sub.add_parser("info", help="Print safe config and auth status (never secrets)")
    sub.add_parser("mcp-config", help="Print mcp_config.json snippet for Nix Agent / OpenCode")

    args = parser.parse_args(argv)
    cfg = load_config(args.config)
    cmd = args.cmd or "run"

    if cmd == "run":
        from .mcp_server import run_stdio

        run_stdio(cfg)
        return 0

    if cmd == "proxy":
        from .proxy import run_proxy

        run_proxy(cfg, host=args.host, port=args.port)
        return 0

    client = NixClient(cfg)

    if cmd == "login":
        res = client.sign_in(force=args.force, mode=args.mode)
        print(json.dumps(res, indent=2))
        return 0

    if cmd == "logout":
        print(json.dumps(client.sign_out(), indent=2))
        return 0

    if cmd == "models":
        models = client.get_available_models(force_refresh=args.refresh, include_internal=args.all)
        if args.json:
            print(json.dumps([m.to_dict() for m in models], indent=2))
        else:
            for m in models:
                q = f"{m.quota_remaining * 100:.0f}%" if m.quota_remaining is not None else "n/a"
                flag = " [disabled]" if m.disabled else ""
                print(f"{m.id:32s} | {m.display_name:30s} | {m.provider:9s} | quota={q:4s}{flag}")
        return 0

    if cmd == "info":
        st = client.auth_status()
        print(json.dumps({"config": {k: v for k, v in cfg.items() if k != "csrf_token"}, "auth": st}, indent=2))
        return 0

    if cmd == "mcp-config":
        pkg_root = str(Path(__file__).resolve().parent.parent)
        snippet = {
            "mcpServers": {
                "nix-agent": {
                    "command": sys.executable,
                    "args": ["-m", "nix_mcp", "run"],
                    "env": {"PYTHONPATH": pkg_root},
                }
            }
        }
        print(json.dumps(snippet, indent=2))
        return 0

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
