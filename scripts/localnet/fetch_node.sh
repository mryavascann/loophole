#!/usr/bin/env bash
# Take the node from the official localnet image instead of building it. Needs Docker, but only to
# unpack: start_node.sh then runs the binary directly, as it does after build_node.sh.
#
# The digest is what subtensor's own workflow published as v602 from the commit below:
# https://github.com/RaoFoundation/subtensor/actions/runs/51187415940
# For v601, https://github.com/RaoFoundation/subtensor/actions/runs/50912144383, set
#   SUBTENSOR_IMAGE=ghcr.io/raofoundation/subtensor-localnet@sha256:62ec500505f965efc156e6541bdd651491c918dcae200057f407d7bf6ca0d615
#   SUBTENSOR_COMMIT=26b0fa5537fa93668b3292f3f00563fcc9e291f3
set -euo pipefail

IMAGE="${SUBTENSOR_IMAGE:-ghcr.io/raofoundation/subtensor-localnet@sha256:d927a972081cda2797091aa59dcc7034543223af6c358b801e119d46724d82ae}"
COMMIT="${SUBTENSOR_COMMIT:-2b776f21d01eab2c6bab28d8157d764448fa9040}"
WORK="${LOOPHOLE_CHAIN_DIR:-$HOME/loophole-chain}"
NODE="$WORK/subtensor/target/fast-runtime/release/node-subtensor"

[ ! -e "$WORK/subtensor" ] || { echo "$WORK/subtensor already exists" >&2; exit 1; }
docker pull -q "$IMAGE"
container="$(docker create "$IMAGE")"
trap 'docker rm "$container" >/dev/null' EXIT

# The image keeps the layout of the source tree, which is what start_node.sh expects.
mkdir -p "$WORK/subtensor/target"
docker cp "$container:/target/fast-runtime" "$WORK/subtensor/target/"
docker cp "$container:/scripts" "$WORK/subtensor/"

# The build writes its commit into the binary, as the end of the version that the node reports over RPC.
grep -qaF -- "-dev-${COMMIT:0:11}" "$NODE" || { echo "unexpected subtensor commit" >&2; exit 1; }
