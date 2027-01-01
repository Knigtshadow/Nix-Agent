"""CLI for Nous Portal login, free-model discovery and swarm runs.

    python -m agent.adk_engine.nous_portal_cli login
    python -m agent.adk_engine.nous_portal_cli status
    python -m agent.adk_engine.nous_portal_cli models [--json]
    python -m agent.adk_engine.nous_portal_cli swarm "your prompt" --strategy race -n 3
    python -m agent.adk_engine.nous_portal_cli logout
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import List, Optional

from .nous_free_models import NousModelCatalog
from .nous_portal_oauth import NousAuthError, NousPortalAuth
from .nous_swarm import NousSwarm


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="nous-portal", description="Nous Portal OAuth + free model swarm")
    parser.add_argument("--workspace", default=os.environ.get("ORION_WORKSPACE", os.getcwd()))
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_login = sub.add_parser("login", help="Sign in with the device-code flow")
    p_login.add_argument("--no-browser", action="store_true")
    sub.add_parser("logout", help="Delete stored tokens")
    sub.add_parser("status", help="Show session status")
    p_models = sub.add_parser("models", help="List all currently free models")
    p_models.add_argument("--json", action="store_true")
    p_swarm = sub.add_parser("swarm", help="Run a prompt through the free-model swarm")
    p_swarm.add_argument("prompt")
    p_swarm.add_argument("--strategy", default="race", choices=["distribute", "race", "ensemble"])
    p_swarm.add_argument("-n", type=int, default=3)

    args = parser.parse_args(argv)
    auth = NousPortalAuth(args.workspace)

    try:
        if args.cmd == "login":
            print(json.dumps(auth.login(open_browser=not args.no_browser), indent=2))
        elif args.cmd == "logout":
            print("Logged out." if auth.logout() else "No stored session.")
        elif args.cmd == "status":
            print(json.dumps(auth.status(), indent=2))
        elif args.cmd == "models":
            catalog = NousModelCatalog(auth)
            models = catalog.get_free_models(force=True)
            if args.json:
                print(json.dumps({"summary": catalog.summary(), "models": models}, indent=2))
            else:
                for m in models:
                    print(f"{m['id']}\t{m.get('context_length') or '?'}")
                print(f"\n{len(models)} free model(s) of {catalog.total_models} total.")
                if catalog.last_error:
                    print(f"warning: {catalog.last_error}", file=sys.stderr)
        elif args.cmd == "swarm":
            report = NousSwarm(args.workspace, auth=auth).run(args.prompt, strategy=args.strategy, n=args.n)
            print(report.final_text or "(no successful result)")
            for r in report.results:
                tag = "ok" if r.ok else f"FAIL {r.error}"
                print(f"- {r.model or '?'}: {tag} ({r.latency_s:.1f}s)", file=sys.stderr)
            return 0 if report.ok else 1
    except NousAuthError as exc:
        print(f"auth error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())