#!/usr/bin/env bash
# One more node that never forgets, next to a chain started by start_node.sh. Runs in the foreground.
# RPC: ws://127.0.0.1:9948. The public test network's own endpoint keeps old blocks too.
set -euo pipefail

cd "${LOOPHOLE_CHAIN_DIR:-$HOME/loophole-chain}/subtensor"
BASE=/tmp/loophole-archive
rm -rf "$BASE"
exec target/fast-runtime/release/node-subtensor --base-path "$BASE" --chain scripts/specs/local.json \
  --name Archive --port 30340 --rpc-port 9948 --state-pruning archive --blocks-pruning archive \
  --allow-private-ipv4 --discover-local --unsafe-force-node-key-generation
