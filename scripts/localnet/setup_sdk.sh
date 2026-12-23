#!/usr/bin/env bash
# Install the official Bittensor SDK in a virtual environment outside the repo.
set -euo pipefail

WORK="${LOOPHOLE_CHAIN_DIR:-$HOME/loophole-chain}"
mkdir -p "$WORK"
cd "$WORK"
if [ ! -x venv/bin/pip ]; then
  # --without-pip also works on Ubuntu images that lack python3-venv.
  python3 -m venv --without-pip venv
  curl -fsSL https://bootstrap.pypa.io/get-pip.py -o get-pip.py
  venv/bin/python get-pip.py -q
fi
venv/bin/pip install -q "bittensor==${BITTENSOR_VERSION:-11.3.16}" pynacl==1.6.2
venv/bin/pip list 2>/dev/null | grep -i bittensor
