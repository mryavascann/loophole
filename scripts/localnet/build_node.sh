#!/usr/bin/env bash
# Build subtensor from the official source at a pinned release tag. Linux/WSL, no root needed.
# Needs: rustup, protoc, a C compiler, libclang.
set -euo pipefail

TAG="${SUBTENSOR_TAG:-v601}"
COMMIT="${SUBTENSOR_COMMIT:-26b0fa5537fa93668b3292f3f00563fcc9e291f3}"
WORK="${LOOPHOLE_CHAIN_DIR:-$HOME/loophole-chain}"
export CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-12}"
if [ -z "${LIBCLANG_PATH:-}" ] && [ -d /usr/lib/llvm-18/lib ]; then
  export LIBCLANG_PATH=/usr/lib/llvm-18/lib
fi

mkdir -p "$WORK"
cd "$WORK"
[ -d subtensor ] || git clone --depth 1 -b "$TAG" https://github.com/opentensor/subtensor.git
cd subtensor
[ "$(git rev-parse HEAD)" = "$COMMIT" ] || { echo "unexpected subtensor commit" >&2; exit 1; }

# Same features and target directory as upstream scripts/localnet.sh, but only the node package.
export CARGO_TARGET_DIR="$PWD/target/fast-runtime"
cargo build --locked --release -p node-subtensor \
  --features "pow-faucet metadata-hash fast-runtime"
ls -lh "$CARGO_TARGET_DIR/release/node-subtensor"
