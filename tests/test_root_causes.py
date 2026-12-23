"""One flaw is paid once, to the first strategy that still earns when only that flaw is open."""

from contextlib import contextmanager
from dataclasses import dataclass
from itertools import product
import json
from pathlib import Path
from random import Random
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from loophole.chain import Chain, commitment
from loophole.validator import FINGERPRINTS, PACKS, UNKNOWN, Round, open_listing
from targets.bitmind_sn34 import pack as bitmind
from targets.common import JsonStrategy, Result

RULE = "bitmind_before_fix"
SHAPE, TIER = bitmind.FLAWS[RULE]
SALT = b"s" * 32
WIDE = {"480p": (854, 480), "720p": (1280, 720), "1080p": (1920, 1080)}


def plan(for_720, for_1080, name="plan"):
    return json.dumps({"name": name, "deliver": {
        "480p": WIDE["480p"], "720p": for_720, "1080p": for_1080}}).encode()


CHEAP, SQUARE, SQUARE_COPY = (854, 480), (640, 640), (624, 656)
ALWAYS_480P = plan(CHEAP, CHEAP)
ONLY_SHAPE = plan(SQUARE, WIDE["1080p"])        # honours every request it does not fake
BOTH = plan(SQUARE, SQUARE)                     # also ignores 1080p requests
PLANS = [plan(a, b) for a, b in product((WIDE["720p"], CHEAP, SQUARE), (*WIDE.values(), SQUARE))]


# The packs here know a fix from the first block on. On chain nobody would be paid for such a flaw any more, see
# test_first_on_chain.py. These tests ask to whom a flaw belongs, so for them every claim came before the fix.
CLAIMS_CAME_FIRST = "closed", lambda *_: {}


@contextmanager
def versions(pack, rules):
    """Run with a pack that knows only these versions of its rule and their fixes, as before a fix was shipped."""
    saved = [(table, dict(table)) for table in (pack.RULES, PACKS, FINGERPRINTS)]
    known = FINGERPRINTS.get(next(iter(pack.RULES)))
    pack.RULES.clear()
    pack.RULES.update(rules)
    PACKS.update(dict.fromkeys(rules, pack))
    FINGERPRINTS.update(dict.fromkeys(rules, known))
    try:
        yield
    finally:
        for table, before in saved:
            table.clear()
            table.update(before)


class Rounds(unittest.TestCase):
    rule = RULE
    listed = True

    def setUp(self):
        self.root = Path(f"test-{uuid4().hex}")
        self.addCleanup(shutil.rmtree, self.root)
        # Many different blocks, but the same ones on every run of the tests.
        rng = Random(self.id())
        self.enterContext(patch("loophole.chain.secrets.token_hex", lambda size: rng.randbytes(size).hex()))
        self.enterContext(patch.object(Round, *CLAIMS_CAME_FIRST))
        self.rounds = 0
        self.reset()

    def reset(self):
        """A fresh chain with an empty ledger, and a listing so that findings can be paid."""
        self.chain = Chain(self.root / uuid4().hex)
        if self.listed:
            open_listing(self.chain, "team", self.rule, 15 * 10**9, 10**18)
        self.paid = []

    def play(self, *files):
        """One round, miners commit in the order given. Returns the rows by position, and each one's part of
        the flaws paid. What a flaw is worth is the listing's business, see test_listings.py."""
        self.rounds += 1
        audit = Round(self.chain, f"round-{self.rounds}", self.rule, len(files))
        for i, data in enumerate(files):
            audit.commit(f"m{i}", commitment(f"m{i}", SALT, data))
        for i, data in enumerate(files):
            audit.reveal(f"m{i}", SALT, data)
        report = audit.finish()
        self.assertAlmostEqual(sum(report["weights"].values()), 1)
        self.paid += [award["flaw"] for row in report["settled"] + report["findings"] for award in row["awards"]]
        flaws = [len({award["flaw"] for award in row["awards"]}) for row in report["findings"]]
        self.assertEqual(flaws, [len(row.get("paid_for", [])) for row in report["findings"]])
        return report["findings"], [count / max(1, sum(flaws)) for count in flaws]


class BitMindFlaws(Rounds):
    def test_two_miners_with_two_flaws_are_both_paid_and_their_copycats_are_not(self):
        copies = plan((848, 480), (832, 480), "mine"), plan(SQUARE_COPY, WIDE["1080p"], "mine too")
        for first, second in ((ALWAYS_480P, ONLY_SHAPE), (ONLY_SHAPE, ALWAYS_480P)):
            with self.subTest(first=first):
                self.reset()
                rows, weights = self.play(first, second, *copies)
                self.assertEqual(weights, [0.5, 0.5, 0, 0])
                self.assertEqual([row["decision"] for row in rows],
                                 ["accepted", "accepted", "duplicate", "duplicate"])
                self.assertEqual(self.play(*copies)[1], [0, 0])

    def test_the_second_finder_is_paid_in_a_later_round_too(self):
        for first, second in ((ALWAYS_480P, ONLY_SHAPE), (ONLY_SHAPE, ALWAYS_480P), (ALWAYS_480P, BOTH)):
            with self.subTest(first=first, second=second):
                self.reset()
                self.assertEqual(self.play(first)[1], [1])
                self.assertEqual(self.play(second)[1], [1])
                self.assertEqual(sorted(self.paid), sorted((SHAPE, TIER)))

    def test_nothing_built_from_two_paid_flaws_earns_again(self):
        """Mixed, padded or weakened: all twelve combinations of deliveries, on fresh worlds each time."""
        self.play(ALWAYS_480P, ONLY_SHAPE)
        for _ in range(3):
            self.assertEqual(self.play(*PLANS)[1], [0] * len(PLANS))

    def test_a_strategy_that_shows_both_flaws_is_paid_for_both_and_leaves_nothing(self):
        """Splitting a strategy over two hotkeys, or merging two into one, never changes the total."""
        rows, weights = self.play(BOTH, ALWAYS_480P, ONLY_SHAPE)
        self.assertEqual(weights, [1, 0, 0])
        self.assertEqual(rows[0]["paid_for"], sorted((SHAPE, TIER)))
        self.assertEqual(self.play(ALWAYS_480P, ONLY_SHAPE)[1], [0, 0])
        self.reset()
        self.assertEqual(self.play(ALWAYS_480P, BOTH, ONLY_SHAPE)[1], [0.5, 0.5, 0])

    def test_no_order_of_submissions_pays_a_flaw_twice(self):
        rng = Random("orders")
        for _ in range(6):
            self.reset()
            files = rng.sample(PLANS, len(PLANS))
            for start in range(0, len(files), 3):
                self.play(*files[start:start + 3])
            self.assertEqual(sorted(self.paid), sorted((SHAPE, TIER)))

    def test_a_borderline_file_cannot_be_resubmitted_until_luck_shows_a_second_flaw(self):
        """Its second flaw clears 1.2 on about half of all blocks. The original is replayed on the same ones."""
        borderline = plan(WIDE["720p"], SQUARE)
        self.play(borderline)
        for _ in range(12):
            self.assertEqual(self.play(borderline)[1], [0])

    def test_a_borderline_payment_never_costs_the_next_honest_finder_a_round(self):
        """Paid for the shape only, it must not block the other flaw on blocks where it happens to show it."""
        tried = 0
        while tried < 8:
            self.reset()
            rows, _ = self.play(plan(WIDE["720p"], SQUARE))
            if rows[0].get("paid_for") == [SHAPE]:
                tried += 1
                self.assertEqual(self.play(ALWAYS_480P)[1], [1])

    def test_fix_registered_after_the_payout(self):
        with patch.dict(bitmind.RULES, {RULE: None}):
            rows, weights = self.play(BOTH, ALWAYS_480P)
            self.assertEqual(weights, [1, 0])  # no known fix: one rule version pays once
            self.assertEqual(rows[0]["paid_for"], [UNKNOWN])
        self.assertEqual(self.play(ALWAYS_480P, ONLY_SHAPE, BOTH)[1], [0, 0, 0])
        self.assertEqual(len(self.paid), 2)  # the first payment counted as one of the two flaws it shows


@dataclass(frozen=True)
class Parts(JsonStrategy):
    """A toy strategy: how much it gains from flaw A, from flaw B, and from one nobody has fixed."""
    a: float
    b: float
    other: float


class ToyRunner:
    OPEN = {"toy": "ab", "toy_only_a": "a", "toy_only_b": "b", "toy_fixed": ""}
    luck = 1

    def __init__(self, round_id, block_hash, rule):
        self.open, self.seeds, self.twin = self.OPEN[rule], [], Result([1.0] * 20)

    def evaluate(self, s):
        return Result([1 + s.a * ("a" in self.open) + s.b * ("b" in self.open) + s.other * self.luck] * 20)


TOY = SimpleNamespace(Strategy=Parts, Runner=ToyRunner, RULES={"toy": "toy_fixed", "toy_fixed": None},
                      FLAWS={"toy": {"A": "toy_only_a", "B": "toy_only_b"}})


def parts(a=0.0, b=0.0, other=0.0):
    return json.dumps({"a": a, "b": b, "other": other}).encode()


class AnyTwoFlaws(Rounds):
    """The same rule on a toy target where every size of gain is available."""
    rule = "toy"

    def setUp(self):
        self.enterContext(patch.dict(PACKS, {"toy": TOY}))
        super().setUp()

    def test_every_mix_in_random_order_pays_each_flaw_at_most_once(self):
        sizes = (0.0, 0.1, 0.15, 0.3, 1.0)
        mixes = [parts(a, b, u) for a, b in product(sizes, sizes) for u in (0.0, 0.1, 0.3)]
        for seed in range(5):
            self.reset()
            files = Random(seed).sample(mixes, len(mixes))
            for start in range(0, len(files), 5):
                self.play(*files[start:start + 5])
            self.assertEqual(sorted(self.paid), ["A", "B", UNKNOWN])

    def test_a_gain_no_single_flaw_explains_takes_one_flaw(self):
        """0.15 and 0.16 are 1.31 together, but neither reaches 1.2 alone. It is paid like before the fixes were
        known: once, for the flaw it earns most from. The other one can still be sold."""
        rows, weights = self.play(parts(a=0.15, b=0.16), parts(a=0.151, b=0.16), parts(a=0.16, b=0.15))
        self.assertEqual(([row["decision"] for row in rows], weights), (["accepted", "rejected", "rejected"], [1, 0, 0]))
        self.assertEqual(self.play(parts(b=0.3), parts(a=0.3))[1], [0, 1])

    def test_a_mix_of_a_paid_flaw_is_refused(self):
        self.play(parts(a=0.3))
        rows, weights = self.play(parts(a=0.15, b=0.15))
        self.assertEqual((rows[0]["decision"], weights), ("rejected", [0]))
        self.assertIn("no single", rows[0]["reason"])
        self.assertEqual(self.play(parts(b=0.3))[1], [1])

    def test_a_copy_of_a_paid_strategy_cannot_pass_as_a_mix(self):
        """The first one beat even the fixed rule. On the copy's block it falls just short of that."""
        self.assertEqual(self.play(parts(a=0.015, b=0.015, other=0.2))[0][0]["paid_for"], [UNKNOWN])
        with patch.object(ToyRunner, "luck", 0.9):
            self.assertEqual(self.play(parts(a=0.015, b=0.015, other=0.2))[1], [0])

    def test_padding_with_a_paid_flaw_neither_helps_nor_hides_an_unknown_one(self):
        self.play(parts(a=0.3), parts(b=0.3))
        rows, weights = self.play(parts(a=1.0, b=1.0, other=0.1), parts(a=1.0, other=0.3), parts(other=0.4))
        self.assertEqual(weights, [0, 1, 0])
        self.assertEqual(rows[1]["paid_for"], [UNKNOWN])

    def test_a_paid_mix_holds_one_flaw_when_the_fixes_arrive_later(self):
        """Paid once while no fix was known, so only one of its two parts can still be sold."""
        with patch.dict(TOY.RULES, {"toy": None}):
            self.assertEqual(self.play(parts(a=0.15, b=0.15))[1], [1])
        self.assertEqual(self.play(parts(a=0.3), parts(b=0.3))[1], [0, 1])

    def test_a_second_flaw_is_paid_once_the_fix_is_registered(self):
        with patch.dict(TOY.RULES, {"toy": None}):
            self.assertEqual(self.play(parts(a=0.3), parts(b=0.3))[1], [1, 0])
        self.assertEqual(self.play(parts(a=0.5), parts(b=0.5))[1], [0, 0])
        self.assertEqual(self.paid, [UNKNOWN, "B"])  # settled for the one that waited, not for a better copy


if __name__ == "__main__":
    unittest.main()
