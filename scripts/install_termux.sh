#!/data/data/com.termux/files/usr/bin/bash
# Orion — Adaptive Termux Full Backend Starter & Google Drive Sync Installer
# Automatically adapts to ongoing Agent Engine updates on Google Drive:
#   - Syncs latest code in ~3s while protecting local data/ (SQLite DBs, auth, memories)
#   - Auto-guards desktop-only imports (cv2, numpy, torch, onnxruntime) on local Termux copy
#   - Exports full PYTHONPATH (root + agent + tools) so server.py always resolves agent_engine
#   - Launches tools/server.py on 0.0.0.0:8081 and runs a live /api/health + /api/tasks/init probe
set -euo pipefail

echo "=== Orion Adaptive Termux Setup ==="
[ -d "$HOME/storage" ] || termux-setup-storage || true

mkdir -p "$HOME/.termux"
grep -qxF "allow-external-apps = true" "$HOME/.termux/termux.properties" 2>/dev/null || echo "allow-external-apps = true" >> "$HOME/.termux/termux.properties"
termux-reload-settings || true

ORION_DIR="$HOME/Orion"
RCLONE_REMOTE="${ORION_GDRIVE_REMOTE:-gdrive:}"
ORION_FOLDER_ID="${ORION_GDRIVE_FOLDER_ID:-1q2hczmoS6X6pP8F39yHborrO44XGIUdK}"
EXCLUDES=(
  --exclude "node_modules/**"
  --exclude "electron-runtime/**"
  --exclude "__pycache__/**"
  --exclude "archive/**"
  --exclude "dist/**"
  --exclude "updates/**"
  --exclude "data/**"
)

if ! rclone listremotes | grep -q "^${RCLONE_REMOTE%%:*}:"; then
  echo "Google Drive remote '${RCLONE_REMOTE%%:*}' not configured yet. Running rclone config..."
  rclone config
fi

echo "[1/4] Syncing latest Orion code from Google Drive (local data/ protected)..."
mkdir -p "$ORION_DIR/data"
rclone sync "${RCLONE_REMOTE%%:*}:" "$ORION_DIR" --drive-root-folder-id="$ORION_FOLDER_ID" "${EXCLUDES[@]}" --progress

echo "[2/4] Writing adaptive Termux compatibility guard (~/.orion_termux_guard.py)..."
cat > "$HOME/.orion_termux_guard.py" << 'GUARDPY'
"""Adapt rapidly-updated desktop Agent Engine files for Android Termux after each Drive sync."""
import pathlib, re, sys

base = pathlib.Path(sys.argv[1])
OPTIONAL_MODS = [
    (r"(?m)^import cv2\s*$", "try:\n    import cv2\nexcept ImportError:\n    cv2 = None"),
    (r"(?m)^import numpy as np\s*$", "try:\n    import numpy as np\nexcept ImportError:\n    np = None"),
    (r"(?m)^import numpy\s*$", "try:\n    import numpy\nexcept ImportError:\n    numpy = None"),
    (r"(?m)^import torch\s*$", "try:\n    import torch\nexcept ImportError:\n    torch = None"),
    (r"(?m)^import onnxruntime as ort\s*$", "try:\n    import onnxruntime as ort\nexcept ImportError:\n    ort = None"),
]

for sub in ("agent", "tools"):
    d = base / sub
    if not d.is_dir():
        continue
    for py in d.rglob("*.py"):
        txt = py.read_text(encoding="utf-8", errors="replace")
        orig = txt
        for pat, repl in OPTIONAL_MODS:
            txt = re.sub(pat, repl, txt)
        if txt != orig:
            py.write_text(txt, encoding="utf-8")
GUARDPY

python3 "$HOME/.orion_termux_guard.py" "$ORION_DIR"
export PYTHONPATH="$ORION_DIR:$ORION_DIR/agent:$ORION_DIR/tools:${PYTHONPATH:-}"
cd "$ORION_DIR"
python3 -m py_compile tools/server.py agent/adk_engine/gemini_tasks_gateway.py agent/adk_engine/ag_ui_adapter.py agent/adk_engine/__init__.py
if [ -f "tools/test_gemini_tasks_e2e.py" ]; then
  python3 tools/test_gemini_tasks_e2e.py
fi

echo "[3/4] Creating full adaptive backend starter ~/start_orion_termux.sh..."
cat > "$HOME/start_orion_termux.sh" << 'LAUNCH'
#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
ORION_DIR="$HOME/Orion"
RCLONE_REMOTE="${ORION_GDRIVE_REMOTE:-gdrive:}"
ORION_FOLDER_ID="${ORION_GDRIVE_FOLDER_ID:-1q2hczmoS6X6pP8F39yHborrO44XGIUdK}"

# Stop any stale server on 8081 cleanly before restarting
pkill -f "tools/server.py" 2>/dev/null || true

if command -v rclone >/dev/null 2>&1 && rclone listremotes | grep -q "^${RCLONE_REMOTE%%:*}:"; then
  echo "[Sync] Pulling latest Orion updates from Google Drive (data/ protected)..."
  rclone sync "${RCLONE_REMOTE%%:*}:" "$ORION_DIR" --drive-root-folder-id="$ORION_FOLDER_ID" \
    --exclude "node_modules/**" --exclude "electron-runtime/**" --exclude "__pycache__/**" \
    --exclude "archive/**" --exclude "dist/**" --exclude "updates/**" --exclude "data/**" || true
fi

[ -f "$HOME/.orion_termux_guard.py" ] && python3 "$HOME/.orion_termux_guard.py" "$ORION_DIR" || true

cd "$ORION_DIR"
export PYTHONPATH="$ORION_DIR:$ORION_DIR/agent:$ORION_DIR/tools:${PYTHONPATH:-}"
export ORION_HOST="0.0.0.0"
export ORION_PORT="8081"
export ORION_WORKSPACE="$ORION_DIR"

echo "[Start] Launching Orion Backend on http://127.0.0.1:8081 (LAN: 0.0.0.0:8081)..."
python3 tools/server.py &
SRV_PID=$!
trap 'kill $SRV_PID 2>/dev/null || true' EXIT INT TERM

# Live health + Tasks Agent readiness check
python3 - << 'PROBE'
import json, sys, time, urllib.request
for _ in range(25):
    try:
        with urllib.request.urlopen("http://127.0.0.1:8081/api/health", timeout=1.5) as r:
            if r.status == 200:
                health = json.loads(r.read().decode("utf-8", "replace"))
                req = urllib.request.Request(
                    "http://127.0.0.1:8081/api/tasks/init",
                    data=b'{"user_id":"tablet"}',
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=3.0) as tr:
                    tinit = json.loads(tr.read().decode("utf-8", "replace"))
                print("\n========================================================")
                print("[READY] Orion Backend LIVE on http://127.0.0.1:8081")
                print(f"[READY] Tasks Agent : {tinit.get('status')} (paid_api={tinit.get('paid_api_used')}, adk={tinit.get('adk_ready')})")
                print("[READY] Open the Orion app on your tablet now!")
                print("========================================================\n")
                sys.exit(0)
    except Exception:
        time.sleep(0.5)
print("[WARN] Server did not answer /api/health within 12.5s — check logs above.")
PROBE

wait $SRV_PID
LAUNCH
chmod +x "$HOME/start_orion_termux.sh"

echo "[4/4] Copying Orion.apk to Android Downloads..."
if [ -f "$ORION_DIR/Orion.apk" ] && [ -d "$HOME/storage/downloads" ]; then
  cp -f "$ORION_DIR/Orion.apk" "$HOME/storage/downloads/Orion.apk"
  echo "[OK] APK copied to Downloads/Orion.apk"
fi

echo ""
echo "=== Setup Complete ==="
echo "Start & test backend : bash ~/start_orion_termux.sh"
echo "Install/update APK   : termux-open ~/storage/downloads/Orion.apk"
