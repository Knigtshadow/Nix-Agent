#!/usr/bin/env bash
# Self-launching Nix Agent Installer — automatically uninstalls the old app,
# installs the latest Nix Agent 2.0 build, starts the daemon, opens the app window,
# and keeps the terminal session alive.
set -uo pipefail
export PATH="$HOME/.local/bin:/data/data/com.termux/files/usr/bin:$PATH"
export TMOUT=0
command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock >/dev/null 2>&1 || true

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$DIR/setup.py" ]; then
  python3 "$DIR/setup.py" "$@"
elif [ -f "$DIR/setup/setup.py" ]; then
  python3 "$DIR/setup/setup.py" "$@"
fi

if [ -t 0 ] && [ "${NIX_NO_HOLD:-0}" != "1" ]; then
  echo ""
  echo "Nix Agent 2.0 is running at http://127.0.0.1:8080/ (terminal session kept active)."
  exec "${SHELL:-bash}" -i
fi
