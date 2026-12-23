"""A flaw is paid only if the miner's commitment came before the hash of the fix."""

from contextlib import redirect_stdout
from dataclasses import asdict
from io import StringIO
import json
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from loophole import live
from loophole.budget import ALPHA
from loophole.chain import Chain
from loophole.check_pack import readings
from loophole.live import Cycle, Version, accept
from loophole.demo import CLOSED_480P, FIRST_DRAFT
from loophole.packs import fingerprint, no_fix, variant
from loophole.selfaudit import HALF, HALF_FIXED, play, same
from loophole.validator import closed_by, open_listing, read_ledger
from targets.bitmind_sn34 import pack as bitmind
from tests.test_live import POOL, SQUARE, History, Live as Base

RULE = "bitmind_before_fix"
CHEAP, SHAPE = [json.dumps(asdict(strategy)).encode() for strategy in bitmind.EXAMPLES[RULE]]
DAY = live.NOTICE


def digest(pack):
    return fingerprint(Path(pack.__file__).parent)


class Reader(Base):
    """A team lists a rule and closes its two flaws itself. The pack with the fix has to hold a working example of
    each, so whoever reads it could send that example against the old rule."""

    def setUp(self):
        super().setUp()
        self.open = variant(bitmind, self.root / "packs" / "open", no_fix(RULE))
        self.closed = variant(bitmind, self.root / "packs" / "closed", "# the team found and closed both flaws\n")
        self.targets = {"bitmind": [accept(self.open), accept(self.closed)]}
        self.list(100, self.open, rule=RULE)

    def name(self, block, pack, lister="team", tao=1):
        self.list(block, pack, tao=tao, alpha=1, rule=RULE, lister=lister)

    def play(self, key, cycle, data, commit=10):
        self.history.play(key, cycle, data, rule=RULE, commit=commit)

    def shares(self, validator):
        """What each miner was awarded, as a part of the first burn."""
        return {key: round(rao / POOL, 2) for key, rao in self.awards(validator).items()}

    def judged(self, cycle, name="v1"):
        """Run one validator to the end of a cycle and return {hotkey: (decision, its share of the burn)}."""
        validator = self.validator(name)
        rows = {row["hotkey"]: row["decision"] for report in self.run_until(validator, cycle) for row in report["findings"]}
        awards = self.awards(validator)
        return {key: (decision, round(awards.get(key, 0) / POOL, 2)) for key, decision in rows.items()}

    def test_who_reads_the_fix_gets_nothing(self):
        self.name(Cycle(3).opens - 5, self.closed)
        self.play("reader", Cycle(3), CHEAP)
        self.play("reader-2", Cycle(3), SHAPE, commit=11)
        self.assertEqual(self.judged(Cycle(3)), {"reader": ("rejected", 0), "reader-2": ("rejected", 0)})

    def test_who_reads_it_before_validators_run_it_gets_nothing_either(self):
        """The team names the hash, then it publishes the fix. Validators need two more cycles to accept the pack."""
        self.targets["bitmind"][1] = accept(self.closed, since=5)
        self.name(Cycle(3).opens + 5, self.closed)
        self.play("reader", Cycle(3), CHEAP)
        self.play("reader-2", Cycle(4), SHAPE)
        self.assertEqual(self.judged(Cycle(4)), {"reader": ("pending", 0), "reader-2": ("pending", 0)})
        validator = self.validator("late")
        self.run_until(validator, Cycle(6))
        self.assertEqual(self.shares(validator), {"reader": 0, "reader-2": 0})

    def test_a_miner_that_came_first_is_paid_whatever_the_team_names_later(self):
        for number, since in enumerate((0, 5)):
            with self.subTest(since=since):
                self.history = History()
                self.targets["bitmind"][1] = accept(self.closed, since=since)
                self.list(100, self.open, rule=RULE)
                self.play("finder", Cycle(3), SHAPE, commit=10)
                self.name(Cycle(3).opens + 11, self.closed)
                self.play("second", Cycle(3), CHEAP, commit=11)  # in the block of the naming, so not after it
                self.play("reader", Cycle(3), CHEAP, commit=12)
                self.judged(Cycle(3), f"early-{number}")
                validator = self.validator(f"v-{number}")
                self.run_until(validator, Cycle(6))
                self.assertEqual({key: share for key, share in self.shares(validator).items() if share},
                                 {"finder": .4, "second": .2})

    def test_a_flaw_that_the_fix_leaves_open_is_paid_when_the_pack_counts(self):
        half = variant(bitmind, self.root / "packs" / "half", "\n".join((
            f"RULES = {{{RULE!r}: 'bitmind_derived_only_undershoot_open', 'bitmind_derived_only_undershoot_open': None}}",
            "FLAWS, EXAMPLES = {}, {}\n")))
        self.targets["bitmind"][1] = accept(half, since=5)
        self.name(Cycle(3).opens + 5, half)
        self.play("reader", Cycle(3), SHAPE)
        self.play("finder", Cycle(3), CHEAP, commit=11)
        self.assertEqual(self.judged(Cycle(3)), {"reader": ("pending", 0), "finder": ("pending", 0)})
        validator = self.validator("late")
        self.run_until(validator, Cycle(5))
        self.assertEqual(self.shares(validator), {"reader": 0, "finder": .4})

    def test_half_a_fix_closes_half_and_the_rest_counts_until_its_own_fix(self):
        """The team names a pack that closes one flaw, and later one that closes both. Each flaw has its own date."""
        half = variant(bitmind, self.root / "packs" / "half", HALF)
        for number, (first, second) in enumerate(((5, 5), (0, 9), (0, 4))):
            with self.subTest(half_counts_from=first, whole_counts_from=second):
                self.history = History()
                self.targets["bitmind"] = [accept(self.open), accept(half, since=first), accept(self.closed, since=second)]
                self.list(100, self.open, rule=RULE)
                self.name(Cycle(3).opens + 5, half)
                self.play("reads the half", Cycle(3), SHAPE)
                self.play("finder", Cycle(3), SQUARE, commit=11)  # shows both flaws, and one of them is still unknown
                self.play("copycat", Cycle(3), CHEAP, commit=12)
                self.name(Cycle(4).opens + 5, self.closed)
                self.play("reads the whole", Cycle(4), CHEAP)
                self.play("reads it later", Cycle(9), SQUARE)
                validator = self.validator(f"v-{number}")
                self.run_until(validator, Cycle(10))
                self.assertEqual({key for key, share in self.shares(validator).items() if share}, {"finder"})
                paid, = (claim for claim in read_ledger(validator.chain) if claim["awards"])
                self.assertIn([RULE, "cheapest tier pays best"], paid["holds"])

    def test_a_pack_that_validators_accept_too_late_takes_nothing_back(self):
        self.targets["bitmind"][1] = accept(self.closed, since=7 + DAY)
        self.name(Cycle(3).opens + 5, self.closed)
        self.play("finder", Cycle(3), SHAPE)
        validator = self.validator("v1")
        self.run_until(validator, Cycle(5 + DAY))
        self.assertEqual(self.shares(validator), {"finder": .4})
        self.play("reader", Cycle(8 + DAY), SHAPE)
        self.run_until(validator, Cycle(8 + DAY))
        self.assertEqual(self.shares(validator), {"finder": .4})
        paid, = read_ledger(validator.chain)
        self.assertEqual(paid["holds"], [[RULE, "square frame priced as a higher tier"]])

    def test_a_hash_that_nobody_ever_sees_delays_a_claim_by_a_day(self):
        self.name(Cycle(3).opens + 5, self.draft)  # not an accepted pack
        self.play("finder", Cycle(3), SQUARE)
        for number in range(4, 4 + 2 * DAY):  # naming more of them does not make it longer
            self.name(Cycle(number).opens + 5, self.draft)
        validator = self.validator("v1")
        self.run_until(validator, Cycle(3 + DAY))
        self.assertEqual(self.shares(validator), {"finder": 0})
        self.run_until(validator, Cycle(4 + DAY))
        self.assertEqual(self.shares(validator), {"finder": .4})

    def test_a_claim_in_the_block_of_the_naming_does_not_wait(self):
        self.name(Cycle(3).opens + 10, self.draft)
        self.play("finder", Cycle(3), SQUARE, commit=10)
        self.assertEqual(self.judged(Cycle(3)), {"finder": ("accepted", .4)})

    def test_a_team_that_takes_its_hash_back_or_is_refused_pays_at_once(self):
        for number, back in enumerate((True, False)):
            with self.subTest(back=back):
                self.history = History()
                self.list(100, self.open, rule=RULE)
                self.targets["bitmind"][1:] = [] if back else [Version(self.closed, digest(self.closed), 5, True)]
                self.name(Cycle(3).opens + 5, self.closed)
                self.play("finder", Cycle(3), SQUARE)
                if back:
                    self.name(Cycle(4).opens + 5, self.open)
                self.play("later", Cycle(5), SQUARE)
                validator = self.validator(f"v-{number}")
                self.run_until(validator, Cycle(4))
                self.assertEqual(self.shares(validator), {"finder": .4 if back else 0})
                self.run_until(validator, Cycle(5))
                self.assertEqual(self.shares(validator), {"finder": .4, "later": 0})

    def test_a_refused_pack_closes_nothing(self):
        """The first pack cannot read the file, so the claim is judged when a later one can. A refused one came between."""
        sizes = variant(bitmind, self.root / "packs" / "sizes", FIRST_DRAFT.replace(CLOSED_480P, RULE))
        refused = variant(bitmind, self.root / "packs" / "refused", "# closes both flaws, and something else is wrong with it\n")
        self.targets["bitmind"] = [accept(sizes), Version(refused, digest(refused), 1, True), accept(self.closed)]
        self.history = History()
        self.list(100, sizes, rule=RULE)
        self.name(Cycle(3).opens + 5, refused)
        self.play("finder", Cycle(3), SQUARE)
        self.name(Cycle(4).opens + 5, self.closed)
        validator = self.validator("v1")
        self.run_until(validator, Cycle(5))
        self.assertEqual(self.shares(validator), {"finder": .6})

    def test_who_checks_the_next_pack_sees_what_it_makes_of_every_claim_that_waits(self):
        """A pack that calls a flaw fixed which it is not would take the reward from whoever found it."""
        self.name(Cycle(3).opens + 5, self.draft)
        self.play("finder", Cycle(3), SHAPE)
        validator = self.validator("v1")
        self.run_until(validator, Cycle(3))
        half = variant(bitmind, self.root / "packs" / "half", HALF)
        for pack, words in ((self.closed, r"scores [01]\.\d\d on \w+, so it is not paid"), (half, r"scores [01]\.\d\d on \w+, so it is not paid"),
                            (self.open, r"scores 1\.\d\d on \w+, so it is paid"), (self.targets["bitmind"][0].pack, r"scores 1\.\d\d on \w+, so it is paid")):
            line, = readings(pack, read_ledger(validator.chain))
            self.assertRegex(line, "finder at block 1090 sent .*" + words)

    def test_a_claim_that_waits_keeps_its_place(self):
        """Nobody behind it is judged before it, and the first of them is not paid twice."""
        self.name(Cycle(3).opens + 5, self.draft)
        self.play("first", Cycle(3), SQUARE)
        self.play("second", Cycle(9), CHEAP)
        validator = self.validator("v1")
        self.run_until(validator, Cycle(10 + DAY))
        self.assertEqual(self.shares(validator), {"first": .4, "second": 0})
        self.assertEqual([claim["decision"] for claim in read_ledger(validator.chain)], ["pending", "pending"])

    def test_after_that_day_the_listing_pays_at_once_again(self):
        self.name(Cycle(2).opens + 5, self.draft)
        self.play("finder", Cycle(3 + DAY), SQUARE)
        self.assertEqual(self.judged(Cycle(3 + DAY)), {"finder": ("accepted", .4)})

    def test_only_an_open_listing_can_hold_a_claim_up(self):
        """Else one fee would buy the right to do it for ever."""
        with patch("loophole.budget.LIFE", 700):
            self.list(101, self.open, rule=RULE, lister="stranger")
            self.list(790, self.open, rule=RULE, lister="late team")
            self.name(Cycle(3).opens + 5, self.draft, lister="stranger")
            self.play("finder", Cycle(3), SQUARE)
            self.assertEqual(self.judged(Cycle(3)), {"finder": ("accepted", .4)})

    def test_a_listing_that_never_named_an_accepted_pack_still_pays_nothing(self):
        self.history = History()
        self.list(100, self.draft, rule=RULE)
        self.list(101, self.open, rule=RULE, lister="other", alpha=10 * ALPHA)
        self.play("finder", Cycle(1), SQUARE)
        validator = self.validator("v1")
        self.run_until(validator, Cycle(1))
        self.assertEqual(self.awards(validator), {"finder": 4 * ALPHA})

    def test_a_listing_for_another_target_holds_nothing_up(self):
        self.list(Cycle(3).opens + 5, self.draft, rule="taoshi_before_fix", lister="team")
        self.play("finder", Cycle(3), SQUARE)
        self.assertEqual(self.judged(Cycle(3)), {"finder": ("accepted", .4)})

    def test_whatever_the_order_only_who_came_before_the_fix_is_paid_and_all_validators_agree(self):
        """Random days: when the hash is named, when validators accept the pack, who sends which flaw and when."""
        for seed in range(12):
            with self.subTest(seed=seed):
                rng, sent, files = Random(seed), {}, {"cheap": CHEAP, "shape": SHAPE, "both": SQUARE}
                self.history, named = History(), rng.randint(3, 6)
                self.targets["bitmind"][1] = accept(self.closed, since=named + rng.randint(0, 5))
                self.list(100, self.open, rule=RULE)
                at = Cycle(named).opens + rng.randint(0, 239)
                for block in sorted({at, *(at + rng.randint(-600, 600) for _ in range(rng.randint(0, 3)))}):
                    self.name(block, self.closed if block >= at else self.draft)
                for i in range(8):
                    cycle, commit, file = Cycle(rng.randint(1, 9)), rng.randint(1, 239), rng.choice(list(files))
                    self.play(f"m{i}", cycle, files[file], commit)
                    sent[f"m{i}"] = cycle.opens + commit, file
                last = Cycle(named + 2 * DAY + 3)
                steady, stopped, ends = self.validator(f"steady-{seed}"), self.validator(f"stopped-{seed}"), rng.randint(1, 12)
                for number in range(1, last.number + 1):
                    self.run_until(steady, Cycle(number))
                    if number == ends:
                        self.run_until(stopped, Cycle(number))
                for validator in (self.validator(f"stopped-{seed}"), self.validator(f"late-{seed}")):
                    self.run_until(validator, last)
                    self.assertEqual(read_ledger(validator.chain), read_ledger(steady.chain))
                paid = {key for key, rao in self.awards(steady).items() if rao}
                self.assertTrue(all(sent[key][0] <= at for key in paid), (at, sent, paid))
                early = sorted((block, key, file) for key, (block, file) in sent.items() if block <= at)
                first = {next((key for _, key, file in early if file in (flaw, "both")), None) for flaw in ("cheap", "shape")}
                self.assertEqual(paid, first - {None})

    def test_all_validators_agree_whenever_they_start(self):
        self.targets["bitmind"][1] = accept(self.closed, since=6)
        self.play("finder", Cycle(2), SHAPE)
        self.name(Cycle(3).opens + 5, self.closed)
        self.play("second", Cycle(3), CHEAP, commit=3)
        self.play("reader", Cycle(4), CHEAP)
        steady, stopped = self.validator("steady"), self.validator("stopped")
        for number in range(1, 9):
            self.run_until(steady, Cycle(number))
            if number == 4:
                self.run_until(stopped, Cycle(4))
        for validator in (self.validator("stopped"), self.validator("late")):
            self.run_until(validator, Cycle(8))
            self.assertEqual(read_ledger(validator.chain), read_ledger(steady.chain))
        self.assertEqual({key: share for key, share in self.shares(steady).items() if share}, {"finder": .4, "second": .2})


class Announced(unittest.TestCase):
    def test_a_round_that_somebody_opens_has_the_same_rule(self):
        """selfaudit, the demo and the local chain use those."""
        with TemporaryDirectory() as folder, redirect_stdout(StringIO()):
            chain = Chain(folder)
            open_listing(chain, "team", RULE, 15 * ALPHA, 1000 * ALPHA)
            report = play(chain, "r", [same("reader", CHEAP)], RULE)
        self.assertEqual([(row["decision"], row["reason"]) for row in report["findings"]],
                         [("rejected", "its fix was on chain before this commitment")])


class Closed(unittest.TestCase):
    def test_which_flaws_an_earlier_pack_had_closed(self):
        """The example that shows a flaw and nothing else says so: the earlier pack knows a fix for it, or not."""
        shape, cheap = ((RULE, flaw) for flaw in bitmind.FLAWS[RULE])
        with TemporaryDirectory() as folder:
            def pack(name, text):
                return variant(bitmind, Path(folder) / name, text)

            half, first_draft = pack("one_flaw", HALF), pack("three_sizes", FIRST_DRAFT)
            other = pack("other_rule", "RULES, FLAWS, EXAMPLES = {'bitmind_after_fix': None}, {}, {}\n")
            blind = pack("cannot_read", "class Strategy(Strategy):\n    @classmethod\n    def parse(cls, data):\n"
                                        "        raise ValueError\n")
            for older, closed in ((bitmind, {shape, cheap}), (pack("nothing", no_fix(RULE)), set()), (half, {shape}),
                                  (other, set()), (blind, set()), (first_draft, set())):
                with self.subTest(older=older.__name__):
                    self.assertEqual(closed_by(bitmind, older), closed)
            self.assertEqual(closed_by(half, bitmind), {(RULE, HALF_FIXED)})


del Base  # its own tests run in test_live


if __name__ == "__main__":
    unittest.main()
