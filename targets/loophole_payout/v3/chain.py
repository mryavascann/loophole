"""In-process stand-in for a chain, used by the dependency-free demo and the tests."""

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
import secrets

SALT_BYTES = 32
FIELD = 512                          # bytes in one field of a commitment on chain
MAX_OPEN = FIELD - SALT_BYTES        # bytes that leaves for a strategy file
MAX_SEALED = MAX_OPEN - 32 - 16      # on a private rule: a one-time key and a checksum go with it
OWNER = "owner"  # subnet owner, UID 0; weight set on it is burned


def commitment(hotkey, salt, data):
    """Digest a miner publishes. Binding the hotkey makes a copied digest worthless to
    anyone else, and the salt stops others from guessing the file by hashing candidates."""
    if len(salt) != SALT_BYTES:
        raise ValueError("invalid salt")
    return sha256(sha256(hotkey.encode()).digest() + salt + data).hexdigest()


@dataclass(frozen=True)
class Burn:
    """One payment for a listing, as a validator reads it from the chain. Amounts are in rao."""
    block: int
    index: int              # place in the block, so (block, index) names it
    lister: str             # the key that signed
    rule: str
    pack_sha256: str        # which version of the target pack it pays for
    tao: int                # what the lister paid
    alpha: int              # what that bought and burned
    registration_cost: int  # of a subnet, in chain storage at that block


class Money:
    """Listings and payouts of the stand-in, kept in memory. SubtensorChain reads both from real events."""
    slot = 147_600_000_000               # alpha for miners per tempo: 41% of 360 alpha
    floor = 10 * 10**9                   # rao, no listing costs less
    registration_cost = 285_996_215_426  # mainnet block 9,777,659, as in evidence/chain-snapshot.json

    def __init__(self):
        self.burns = []    # every Burn so far
        self.payouts = []  # (block, {hotkey: rao}) for every tempo the chain has paid miners

    def burn(self, lister, rule, pack_sha256, tao, alpha, block=None):
        """Buy alpha and burn it for a listing. On a real chain the pool decides how much `tao` buys."""
        self.burns.append(Burn(self.block if block is None else block, len(self.burns), lister, rule,
                               pack_sha256, tao, alpha, self.registration_cost))

    def pay_out(self, block, weights):
        """One row of weights is one tempo of emission. The owner's part is burned."""
        self.payouts.append((block, {key: round(weight * self.slot) for key, weight in weights.items()
                                     if weight and key != OWNER}))


class Chain(Money):
    def __init__(self, root=Path("runs")):
        super().__init__()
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
        self.pay_out(self.block + 1, weights)
