#!/usr/bin/env bash
# Start a fresh four-authority local chain in the foreground. Ctrl+C or stop_node.sh ends it.
# RPC: ws://127.0.0.1:9944, reachable from this machine only.
#
# Up to v601, upstream scripts/localnet.sh starts three of the four genesis authorities. The SDK
# encrypts registrations for a coming block author, and refuses ("NextKey not available")
# when that author is the missing one. So this also starts the fourth. From v602 on upstream does.
set -euo pipefail

WORK="${LOOPHOLE_CHAIN_DIR:-$HOME/loophole-chain}"
cd "$WORK/subtensor"
NODE=target/fast-runtime/release/node-subtensor
SPEC=scripts/specs/local.json
BASE=/tmp/loophole-four
PIDS=()
trap 'kill "${PIDS[@]}" 2>/dev/null || true; wait; rm -f "$WORK/node.pid"' EXIT
trap 'exit 130' INT TERM
echo $$ > "$WORK/node.pid"

BUILD_BINARY=0 ./scripts/localnet.sh True &
PIDS+=($!)
until (: < /dev/tcp/127.0.0.1/9944) 2>/dev/null; do
  kill -0 "${PIDS[0]}"
  sleep 1
done

if ! grep -q Four scripts/localnet.sh; then
  rm -rf "$BASE"
  "$NODE" key insert --base-path "$BASE" --chain="$SPEC" --scheme Sr25519 --suri //Four --key-type aura
  "$NODE" key insert --base-path "$BASE" --chain="$SPEC" --scheme Ed25519 --suri //Four --key-type gran
  "$NODE" --base-path "$BASE" --chain="$SPEC" --name Four --port 30337 --rpc-port 9947 \
    --validator --allow-private-ipv4 --discover-local --unsafe-force-node-key-generation &
  PIDS+=($!)
fi
wait -n
