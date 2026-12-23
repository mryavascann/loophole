"""A finding on a live rule that its team reads first.

The miner stores two sealed copies of its file in one commitment. One opens with the team's key, at once.
The other opens for everybody at a set moment, with the public drand beacon that the chain uses for hidden
weights. Then every validator judges the claim as usual, in the order of the commitments.

Nobody has to believe the team or the miner about the first copy. Its one-time key comes from the salted
file itself, so whoever has opened the second copy can make the first again and compare every byte.
A miner that sent its team anything else is not paid.

    python -m loophole.private my-key.json     make a team's key, or show the public half of the one in this file

It needs `pip install pynacl`, imported only where it is used, because open rules do without.
"""

import argparse
from dataclasses import dataclass
from functools import cache
from hashlib import sha256
import json
from pathlib import Path

from .chain import FIELD, SALT_BYTES
from .validator import _save

KEY = 32
QUICKNET_START, QUICKNET_PERIOD = 1692803367000, 3000  # milliseconds, https://docs.drand.love
NONCE = bytes(24)  # always the same, because a key is used for one message only


@dataclass(frozen=True)
class Lock:
    """What a miner stores instead of its open file."""
    copy: bytes    # for the team
    locked: bytes  # for everybody, after drand round `round`
    round: int


def new_key(secret=None):
    """(secret, public) for a team, new or from its secret half. The public half goes into its pack as OWNER_KEY."""
    from nacl.public import PrivateKey
    secret = PrivateKey(secret) if secret else PrivateKey.generate()
    return bytes(secret), bytes(secret.public_key)


def key_file(path):
    """(secret, public) from a file that is made on first use and never replaced."""
    if path.exists():
        return new_key(bytes.fromhex(json.loads(path.read_text(encoding="utf-8"))["secret"]))
    secret, public = new_key()
    path.parent.mkdir(parents=True, exist_ok=True)
    _save(path, {"secret": secret.hex()})
    return secret, public


def owner_copy(owner_key, salt, data):
    """The team's copy. The same file and salt always give the same bytes."""
    from nacl.public import Box, PrivateKey, PublicKey
    once = PrivateKey(sha256(b"loophole:owner-copy:" + salt + data).digest())
    return bytes(once.public_key) + Box(once, PublicKey(owner_key)).encrypt(salt + data, NONCE).ciphertext


def read_copy(secret, copy):
    """(salt, file) for the team, or None if this copy is not for its key."""
    from nacl.exceptions import CryptoError
    from nacl.public import Box, PrivateKey, PublicKey
    try:
        opened = Box(PrivateKey(secret), PublicKey(copy[:KEY])).decrypt(copy[KEY:], NONCE)
    except (CryptoError, ValueError, TypeError):
        return None
    return (opened[:SALT_BYTES], opened[SALT_BYTES:]) if len(opened) >= SALT_BYTES else None


def seal(owner_key, salt, data, round):
    """Both copies, ready for the chain."""
    from bittensor import timelock
    return Lock(owner_copy(owner_key, salt, data), timelock.encrypt(salt + data, reveal_round=round).encrypted, round)


def envelope(locked, round):
    """The form in which the SDK opens a lock. The chain keeps its two parts apart."""
    size = len(locked)
    return (bytes([size << 2]) if size < 64 else (size << 2 | 1).to_bytes(2, "little")) + locked + round.to_bytes(8, "little")


@cache
def signature(round):
    """What the beacon published for a round. It first has to open a lock of our own, so that an unreachable or
    wrong beacon stops this validator for a moment, and never counts against a miner."""
    import bittensor_core as core
    try:
        found = core.get_signature_for_round(round)
        if core.decrypt_with_signature(core.encrypt_at_round(b"test", round)[0], found) == b"test":
            return found
    except Exception as error:
        raise ConnectionError(f"no signature for drand round {round}") from error
    raise ConnectionError(f"a wrong signature for drand round {round}")


def unlock(lock):
    """What a lock holds, or None if it is broken."""
    import bittensor_core as core
    key = signature(lock.round)
    try:
        return bytes(core.decrypt_with_signature(envelope(lock.locked, lock.round), key))
    except (KeyboardInterrupt, SystemExit):
        raise
    except BaseException:  # a panic in the library, which is written in Rust, is no Exception
        return None


def round_at(milliseconds):
    """The first drand round at or after a moment."""
    return -((QUICKNET_START - milliseconds) // QUICKNET_PERIOD) + 1


def time_of(round):
    """When a drand round is published, in milliseconds."""
    return QUICKNET_START + (round - 1) * QUICKNET_PERIOD


def opened(owner_key, lock, plain):
    """(salt, file) if the opened lock holds what the team was sent, otherwise None."""
    if plain is None or len(plain) < SALT_BYTES:
        return None
    salt, data = plain[:SALT_BYTES], plain[SALT_BYTES:]
    return (salt, data) if owner_copy(owner_key, salt, data) == lock.copy else None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Make the key of a team, or read it again, and print its public half.")
    parser.add_argument("file", type=Path, help="holds the secret half, so keep it to yourself")
    print(f"OWNER_KEY = \"{key_file(parser.parse_args().file)[1].hex()}\"")
