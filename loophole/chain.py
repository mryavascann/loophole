"""Deterministic in-process stand-in used by the dependency-free demo and the tests.

subtensor_chain.py offers the same interface against a real subtensor node.
"""

from hashlib import sha256
import json
from pathlib import Path
import re
import secrets

SALT_BYTES = 32
OWNER = "owner"  # subnet owner, UID 0; weight set on it is burned


def commitment(hotkey, salt, data):
    """Digest a miner publishes. Binding the hotkey makes a copied digest worthless to
    anyone else, and the salt stops others from guessing the file by hashing candidates."""
    if len(salt) != SALT_BYTES:
        raise ValueError("invalid salt")
    return sha256(sha256(hotkey.encode()).digest() + salt + data).hexdigest()


class Chain:
    def __init__(self, root=Path("runs")):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.block = 0
        self._hash = secrets.token_hex(32)
        self.commitments = {}
        self.uids = {OWNER: 0}

    def advance(self):
        # Fresh randomness per block: nobody can compute a later block's worlds in advance.
        self.block += 1
        self._hash = sha256(f"{self._hash}:{self.block}:{secrets.token_hex(32)}".encode()).hexdigest()
        return self.block

    @property
    def block_hash(self):
        return self._hash

    def commit(self, hotkey, digest):
        if not hotkey or hotkey == OWNER or hotkey in self.commitments:
            raise ValueError("missing or duplicate hotkey")
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("invalid commitment")
        self.uids.setdefault(hotkey, len(self.uids))
        self.commitments[hotkey] = self.advance(), digest

    def set_weights(self, netuid, weights):
        # Local hotkeys have integer UIDs in registration order.
        call = {"call": "bt.SetWeights", "netuid": netuid,
                "uids": [self.uids[key] for key in weights],
                "weights": list(weights.values())}
        line = json.dumps(call, allow_nan=False)
        with (self.root / "weights.jsonl").open("a", encoding="utf-8") as log:
            log.write(line + "\n")
