#!/data/data/com.termux/files/usr/bin/bash
# Gemini Android Agent Service Installer (Phone & Tablet — Termux + Termux:Boot)
# Usage:
#   bash install_android_bridge.sh --role phone
#   bash install_android_bridge.sh --role tablet

set -euo pipefail

ROLE="phone"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --role) ROLE="${2:-phone}"; shift 2 ;;
    *) shift ;;
  esac
done

if [[ "$ROLE" != "phone" && "$ROLE" != "tablet" ]]; then
  echo "ERROR: --role must be 'phone' or 'tablet'"
  exit 1
fi

echo "=== Installing Gemini Android Agent Service (role=$ROLE) ==="
pkg update -y >/dev/null 2>&1 || true
pkg install -y python rclone termux-api >/dev/null 2>&1 || true

ORION_ROOT="${ORION_ROOT:-$HOME/Orion}"
mkdir -p "$ORION_ROOT/scripts" "$HOME/.termux/boot" "$HOME/.gemini_android_bridge"

# Pull latest bridge script from Google Drive (Orion/scripts)
if command -v rclone >/dev/null 2>&1; then
  rclone copyto "gdrive:android_drive_bridge.py" "$ORION_ROOT/scripts/android_drive_bridge.py" \
    --drive-root-folder-id "1Ibs5u7o4HCgWJKqjB68BN55ifiQ0MNHT" || true
fi

chmod +x "$ORION_ROOT/scripts/android_drive_bridge.py"

# Persist device role environment
cat > "$HOME/.gemini_android_bridge/env.sh" <<EOF
export GEMINI_DEVICE_ROLE="$ROLE"
export ORION_ROOT="$ORION_ROOT"
export ORION_RCLONE_REMOTE="gdrive:"
export GEMINI_ANDROID_POLL_SEC="4.0"
EOF

# Create Termux:Boot auto-start script (auto-starts silently on every phone/tablet reboot)
BOOT_SCRIPT="$HOME/.termux/boot/start-gemini-agent.sh"
cat > "$BOOT_SCRIPT" <<'EOF'
#!/data/data/com.termux/files/usr/bin/bash
termux-wake-lock || true
source "$HOME/.gemini_android_bridge/env.sh"
LOG="$HOME/.gemini_android_bridge/bridge.log"
nohup python3 -u "$ORION_ROOT/scripts/android_drive_bridge.py" >> "$LOG" 2>&1 &
EOF
chmod +x "$BOOT_SCRIPT"

# Start immediately in background
pkill -f "android_drive_bridge.py" 2>/dev/null || true
source "$HOME/.gemini_android_bridge/env.sh"
termux-wake-lock 2>/dev/null || true
nohup python3 -u "$ORION_ROOT/scripts/android_drive_bridge.py" >> "$HOME/.gemini_android_bridge/bridge.log" 2>&1 &
sleep 2

echo "=== Gemini Android Agent Service ($ROLE) is RUNNING ==="
echo "Auto-boot script installed: $BOOT_SCRIPT"
echo "Log file: $HOME/.gemini_android_bridge/bridge.log"
ps -ef | grep android_drive_bridge || true
