#!/bin/bash
# Start the Nous Portal free-model sync daemon (checks every 6 hours).
set -eu
DIR="$(cd "$(dirname "$0")" && pwd)"
PY="${PYTHON:-python3}"
PIDFILE="$DIR/sync.pid"

if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo "sync daemon already running (pid $(cat "$PIDFILE"))"
  exit 0
fi

# Interval can be overridden, e.g. NOUS_FREE_SYNC_INTERVAL=3600 ./start.sh
# The script logs to sync.log itself; send stdout/stderr to a separate file
# so log lines are not duplicated (/sdcard is mounted noexec, so use `bash start.sh`).
nohup "$PY" "$DIR/sync_free_models.py" --loop >>"$DIR/daemon.out" 2>&1 &
echo $! > "$PIDFILE"
sleep 1
echo "started sync daemon (pid $(cat "$PIDFILE")); log: $DIR/sync.log"
