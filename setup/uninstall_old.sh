#!/usr/bin/env bash
# Orion — Uninstall Old App Only
# Stops old server processes and deletes legacy ~/nix-agent, /sdcard/nix-stage, and antigravity_* files.
set -euo pipefail

export PATH="$HOME/.local/bin:/data/data/com.termux/files/usr/bin:$PATH"
SETUP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

python3 "$SETUP_DIR/setup.py" --uninstall-only
