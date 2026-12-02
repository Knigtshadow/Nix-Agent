#!/bin/bash
# Stop the Nous Portal free-model sync daemon.
set -eu
DIR="$(cd "$(dirname "$0")" && pwd)"
PIDFILE="$DIR/sync.pid"

if [ ! -f "$PIDFILE" ]; then
  echo "sync daemon is not running (no pid file)"
  exit 0
fi
PID="$(cat "$PIDFILE")"
if kill -0 "$PID" 2>/dev/null; then
  kill "$PID"
  echo "stopped sync daemon (pid $PID)"
else
  echo "sync daemon (pid $PID) was not running"
fi
rm -f "$PIDFILE"
