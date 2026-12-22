#!/usr/bin/env bash
# Stop the chain started by start_node.sh, and nothing else.
set -euo pipefail

PID_FILE="${LOOPHOLE_CHAIN_DIR:-$HOME/loophole-chain}/node.pid"
[ -f "$PID_FILE" ] || { echo "no local chain is running"; exit 0; }
pid="$(cat "$PID_FILE")"
if ps -p "$pid" -o args= | grep -q start_node.sh; then
  kill -TERM "$pid"
  while kill -0 "$pid" 2>/dev/null; do sleep 1; done
else
  rm -f "$PID_FILE"
fi
echo "stopped"
