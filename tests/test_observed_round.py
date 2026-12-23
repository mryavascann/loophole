"""A validator that only reads the chain must reach the decision of one that took part."""

from pathlib import Path
import shutil
import unittest
from unittest.mock import patch
from uuid import uuid4

from loophole.chain import OWNER, Chain, commitment
from loophole.localnet_validators import ObservedRound
from loophole.validator import open_listing, owed
from targets.bitmind_sn34 import pack as bitmind
from tests.test_root_causes import CLAIMS_CAME_FIRST, versions

RULE = "bitmind_before_fix"
FINDING = Path("strategies/square_video.json").read_bytes()
COPY = Path("strategies/square_video_copy.json").read_bytes()
SALT = b"s" * 32
SEED, REVEAL = 50, 90


class StoredChain(Chain):
    """History of what each hotkey stored: {hotkey: [(block, bytes), ...]}."""

    def __init__(self, root, history):
        super().__init__(root)
        self.history = history
        self.miners = dict.fromkeys(history)
        self.uids = {OWNER: 0, **{key: uid for uid, key in enumerate(history, 1)}}

    def advance(self, to=None):
        self.block = to
        self._hash = f"{to:064x}"

    def wait_final(self, block):
        pass

    def read_commitment(self, key, block):
        seen = [(at, data.hex()) for at, data in self.history[key] if at <= block]
        return seen[-1] if seen else None


def digest(key, data):
    return bytes.fromhex(commitment(key, SALT, data))


class ObservedRoundTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(ObservedRound, *CLAIMS_CAME_FIRST))

    def list(self, chain):
        open_listing(chain, "team", RULE, 15 * 10**9, chain.slot * 5 // 3)  # one row settles two findings

    def play(self, history):
        root = Path(f"test-{uuid4().hex}")
        self.addCleanup(shutil.rmtree, root)
        chain = StoredChain(root, history)
        self.list(chain)
        report = ObservedRound(chain, "r", RULE, SEED, REVEAL).finish()
        return {row["hotkey"]: row["decision"] for row in report["findings"]}, report["weights"]

    def test_earlier_commit_wins_whatever_the_uid_order(self):
        decisions, weights = self.play({
            "copycat": [(20, digest("copycat", COPY)), (60, SALT + COPY)],
            "finder": [(10, digest("finder", FINDING)), (61, SALT + FINDING)]})
        self.assertEqual(decisions, {"finder": "accepted", "copycat": "duplicate"})
        self.assertEqual(weights, {"owner": 0.0, "finder": 1.0, "copycat": 0.0})

    def test_commits_from_the_seed_block_on_do_not_count(self):
        decisions, weights = self.play({
            "late": [(SEED, digest("late", FINDING)), (60, SALT + FINDING)],
            "later": [(SEED + 1, digest("later", FINDING))],
            "silent": []})
        self.assertEqual(decisions, {})
        self.assertEqual(weights, {"owner": 1.0})

    def test_missing_late_or_wrong_reveals_earn_nothing(self):
        decisions, weights = self.play({
            "missing": [(10, digest("missing", FINDING))],
            "late": [(11, digest("late", FINDING)), (REVEAL + 1, SALT + FINDING)],
            "wrong": [(12, digest("wrong", FINDING)), (60, SALT + COPY)],
            "stolen": [(13, digest("missing", FINDING)), (60, SALT + FINDING)]})
        self.assertEqual(set(decisions.values()), {"rejected"})
        self.assertEqual(weights[OWNER], 1.0)

    def test_a_late_or_restarted_validator_rebuilds_the_same_state(self):
        """It needs every burn, payout, commitment and reveal, the blocks of each round, and the same pack."""
        other = Path("strategies/always_480p.json").read_bytes()
        history = {"a": [(10, digest("a", other)), (60, SALT + other), (110, digest("a", COPY)), (160, SALT + COPY)],
                   "b": [(10, digest("b", COPY)), (60, b"junk"), (110, digest("b", FINDING)), (161, SALT + FINDING)],
                   "waiting": [(20, digest("waiting", FINDING)), (61, SALT + FINDING)]}
        rounds = [("r1", 50, 90), ("r2", 150, 190)]
        folder = Path(f"test-{uuid4().hex}")
        self.addCleanup(shutil.rmtree, folder)

        def validator(name, chain=None):
            mine = StoredChain(folder / name, history)
            if chain is None:
                self.list(mine)
                mine.burn("other team", RULE, mine.burns[0].pack_sha256, 15 * 10**9, 10**12 + 7, block=100)
            else:
                mine.burns, mine.payouts = list(reversed(chain.burns)), list(chain.payouts)
            return mine

        def run(chain, rounds, **how):
            for name, seed, reveal in rounds:  # the fix arrives between the two rounds
                with versions(bitmind, {RULE: None} if name == "r1" else dict(bitmind.RULES)):
                    ObservedRound(chain, name, RULE, seed, reveal).finish(**how)

        def state(chain):
            chain.advance(500)
            return owed(chain), [(chain.root / name).read_bytes() for name in
                                 ("ledger.json", "r1/findings.json", "r2/findings.json")]

        first = validator("first")
        run(first, rounds)
        late = validator("late", first)  # joins after both rounds and reads the burns in another order
        run(late, rounds, submit=False)
        early = validator("restarted", first)
        run(early, rounds[:1], submit=False)
        restarted = validator("restarted", first)  # a new process on the same folder
        run(restarted, rounds[1:], submit=False)
        self.assertIn("waiting", [key for key, _ in owed(first)])
        self.assertEqual(state(late), state(first))
        self.assertEqual(state(restarted), state(first))


if __name__ == "__main__":
    unittest.main()
