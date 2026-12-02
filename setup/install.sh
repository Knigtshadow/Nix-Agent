#!/usr/bin/env bash
# Nix Agent — One-command manual setup for Android Termux & Linux.
# Removes the old app (including ~/nix-agent in Termux), installs/starts the new Nix Agent,
# and keeps the terminal session open so it never closes automatically.
set -uo pipefail

export PATH="$HOME/.local/bin:/data/data/com.termux/files/usr/bin:$PATH"
export TMOUT=0
command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock >/dev/null 2>&1 || true

SETUP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(cd "$SETUP_DIR/.." && pwd)"

echo "========================================================"
echo "  Nix Agent 2.0 — Manual Uninstaller & Clean Installer"
echo "  Target directory: $APP_DIR"
echo "========================================================"

python3 "$SETUP_DIR/setup.py" "$@"

# Keep interactive terminal session alive so the terminal never closes automatically
if [ -t 0 ] && [ "${NIX_NO_HOLD:-0}" != "1" ]; then
  echo ""
  echo "Nix Agent 2.0 is running at http://127.0.0.1:8080/ (terminal session kept active)."
  cd "$APP_DIR"
  exec "${SHELL:-bash}" -i
fi
