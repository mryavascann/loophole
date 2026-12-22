"""A validator that only reads the chain must reach the decision of one that took part."""

from pathlib import Path
import shutil
import unittest
from uuid import uuid4

from loophole.chain import OWNER, Chain, commitment
from loophole.localnet_validators import ObservedRound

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
        self.sub = self

    def advance(self, to=None):
        self.block = to
        self._hash = f"{to:064x}"

    def wait_for_block(self, block):
        pass

    def read_commitment(self, key, block):
        seen = [(at, data.hex()) for at, data in self.history[key] if at <= block]
        return seen[-1] if seen else None


def digest(key, data):
    return bytes.fromhex(commitment(key, SALT, data))


class ObservedRoundTests(unittest.TestCase):
    def play(self, history):
        root = Path(f"test-{uuid4().hex}")
        self.addCleanup(shutil.rmtree, root)
        chain = StoredChain(root, history)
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


if __name__ == "__main__":
    unittest.main()
