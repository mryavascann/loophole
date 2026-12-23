"""A flaw is paid only if the miner's commitment came before the hash of the fix."""

from collections import Counter
from contextlib import redirect_stdout
from dataclasses import asdict, replace
from io import StringIO
from itertools import product
import json
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

from loophole import live
from loophole.budget import ALPHA, TAO
from loophole.chain import Burn, Chain
from loophole.check_pack import readings
from loophole.live import Cycle, Version, accept, in_force
from loophole.demo import CLOSED_480P, FIRST_DRAFT
from loophole.packs import fingerprint, no_fix, variant
from loophole.selfaudit import HALF, HALF_FIXED, plan, play, same
from loophole.validator import closed_by, covered_by, open_listing, read_ledger
from targets.bitmind_sn34 import pack as bitmind
from tests.letters import letters, move, rule
from tests.test_live import POOL, SQUARE, History, Live as Base

RULE = "bitmind_before_fix"
CHEAP, SHAPE = [json.dumps(asdict(strategy)).encode() for strategy in bitmind.EXAMPLES[RULE]]
DAY = live.NOTICE
WHOLE = f"RULES[{HALF_FIXED!r}] = 'bitmind_after_fix'\n"  # a later pack keeps every rule of the one before
NARROW = f'''
RULES = {{{CLOSED_480P!r}: "narrow", "narrow": None}}
_Whole = Runner


class Runner(_Whole):
    """The team's first fix: it pays exactly 640x640 like ordinary work, and forgets every other square frame."""
    def __init__(self, round_id, block_hash, rule):
        self.narrow = rule == "narrow"
        super().__init__(round_id, block_hash, {CLOSED_480P!r} if self.narrow else rule)

    def _per_dollar(self, requests, strategy):
        if self.narrow and [640, 640] in strategy.deliver.values():
            strategy = HONEST
        return super()._per_dollar(requests, strategy)
'''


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
        half, whole = variant(bitmind, self.root / "packs" / "half", HALF), variant(bitmind, self.root / "packs" / "whole", WHOLE)
        for number, (first, second) in enumerate(((5, 5), (0, 9), (0, 4))):
            with self.subTest(half_counts_from=first, whole_counts_from=second):
                self.history = History()
                self.targets["bitmind"] = [accept(self.open), accept(half, since=first), accept(whole, since=second)]
                self.list(100, self.open, rule=RULE)
                self.name(Cycle(3).opens + 5, half)
                self.play("reads the half", Cycle(3), SHAPE)
                self.play("finder", Cycle(3), SQUARE, commit=11)  # shows both flaws, and one of them is still unknown
                self.play("copycat", Cycle(3), CHEAP, commit=12)
                self.name(Cycle(4).opens + 5, whole)
                self.play("reads the whole", Cycle(4), CHEAP)
                self.play("reads it later", Cycle(9), SQUARE)
                validator = self.validator(f"v-{number}")
                self.run_until(validator, Cycle(10))
                self.assertEqual({key for key, share in self.shares(validator).items() if share}, {"finder"})
                paid, = (claim for claim in read_ledger(validator.chain) if claim["awards"])
                self.assertIn([RULE, "cheapest tier pays best"], paid["holds"])

    def test_two_flaws_closed_one_after_the_other_are_paid_once_each(self):
        """The first file uses both. Then somebody sends a stronger use of the flaw that the team closes first."""
        whole = variant(bitmind, self.root / "packs" / "whole", WHOLE)
        half = variant(bitmind, self.root / "packs" / "cheap_first", "\n".join((
            f"RULES, FLAWS = {{{RULE!r}: {CLOSED_480P!r}, {CLOSED_480P!r}: None}}, {{}}", f"EXAMPLES = {{{RULE!r}: [EXAMPLES[{RULE!r}][0]]}}\n")))
        last = variant(bitmind, self.root / "packs" / "then_shape", "\n".join((
            f"RULES = {{{RULE!r}: 'bitmind_after_fix', {CLOSED_480P!r}: 'bitmind_after_fix', 'bitmind_after_fix': None}}",
            f"FLAWS = {{{RULE!r}: FLAWS[{RULE!r}], {CLOSED_480P!r}: {{'square frame priced as a higher tier': {CLOSED_480P!r}}}}}",
            f"EXAMPLES = {{{RULE!r}: EXAMPLES[{RULE!r}], {CLOSED_480P!r}: [EXAMPLES[{RULE!r}][1]]}}\n")))
        both = plan("both, and weak", (854, 480), (1280, 720), (640, 640))
        for start in range(2, 14):
            totals = []
            for packs in ([whole], [half, last]):
                self.history, self.targets = History(), {"bitmind": [accept(self.open), *map(accept, packs)]}
                self.list(100, self.open, rule=RULE)
                self.play("first", Cycle(start), both)
                self.play("second", Cycle(start + 1), CHEAP)
                for number, pack in enumerate(packs):
                    self.name(Cycle(start + 3 + 3 * number).opens + 5, pack)
                validator = self.validator(f"v-{start}-{len(packs)}")
                self.run_until(validator, Cycle(start + 9))
                totals.append(self.shares(validator))
            with self.subTest(start=start):
                self.assertEqual([round(sum(shares.values()), 2) for shares in totals], [.6, .6])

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

    def test_and_it_adds_nothing_either(self):
        """The file uses both flaws of that pack, and it was paid once before validators had the pack."""
        self.targets["bitmind"][1] = accept(self.closed, since=7 + DAY)
        self.name(Cycle(3).opens + 5, self.closed)
        self.play("finder", Cycle(3), SQUARE)
        validator = self.validator("v1")
        self.run_until(validator, Cycle(9 + DAY))
        self.assertEqual(self.shares(validator), {"finder": .4})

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
                self.targets["bitmind"][1:] = [] if back else [Version(self.closed, digest(self.closed), 5, 5)]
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
        self.targets["bitmind"] = [accept(sizes), Version(refused, digest(refused), 1, 1), accept(self.closed)]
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

    def test_a_fix_can_be_named_by_opening_a_listing(self):
        self.targets["bitmind"][1] = accept(self.closed, since=6)
        self.list(Cycle(3).opens + 5, self.closed, rule=RULE, lister="other")
        self.play("reader", Cycle(3), CHEAP)
        validator = self.validator("v1")
        self.run_until(validator, Cycle(8))
        self.assertEqual(self.shares(validator), {"reader": 0})

    def test_a_listing_that_never_named_an_accepted_pack_still_pays_nothing(self):
        self.history = History()
        self.list(100, self.draft, rule=RULE)
        self.list(101, self.open, rule=RULE, lister="other", alpha=10 * ALPHA)
        self.play("finder", Cycle(1), SQUARE)
        validator = self.validator("v1")
        self.run_until(validator, Cycle(1 + DAY))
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


class Named(Base):
    """A pack counts for what is committed after its hash, and it takes nothing from what came before."""

    RULE = rule("abc")
    names = {}  # miner -> the version of the rule under whose name it commits, if that is another one

    def pack(self, name, *steps, **options):
        return letters(self.root / "packs" / name, "abc", *steps, **options)

    def paid(self, versions, story, last=12, first=100):
        """{key: its awards as parts of the first burn}. `story` has (cycle, pack) for a hash that the team names, and
        (cycle, key, file) for a claim, in the order in which they reach the chain."""
        self.history, self.targets = History(), {"bitmind": versions}
        self.list(first, versions[0].pack, rule=self.RULE)
        for place, (cycle, *rest) in enumerate(story, 1):
            if len(rest) == 1:
                self.list(Cycle(cycle).opens + place, *rest, tao=1, alpha=1, rule=self.RULE)
            else:
                self.history.play(rest[0], Cycle(cycle), rest[1], rule=self.names.get(rest[0], self.RULE), commit=place)
        self.count = getattr(self, "count", 0) + 1
        validator = self.validator(f"v{self.count}")
        self.run_until(validator, Cycle(last))
        self.ledger = read_ledger(validator.chain)
        self.assertEqual([claim["hotkey"] for claim in self.ledger if claim.get("waits")], [])
        return {claim["hotkey"]: [round(award["rao"] / POOL, 2) for award in claim["awards"]] for claim in self.ledger}

    def test_a_flaw_read_in_a_pack_adds_nothing_to_a_finding(self):
        plain, some, whole = self.pack("plain"), self.pack("some", "ab"), self.pack("whole", "abc", keeps=["c"])
        for since in ((4, 8), (0, 8), (8, 8), (0, 0)):
            versions = [accept(plain), accept(some, since=since[0]), accept(whole, since=since[1])]
            for file, awards in ((move(c=.5), [.4]), (move(a=.5, b=.5, c=.5), [.4]), (move(a=.5, c=.5), [.4]), (move(a=.5, b=.5), [])):
                with self.subTest(since=since, file=file):
                    self.assertEqual(self.paid(versions, [(3, some), (5, "miner", file), (7, whole)]).get("miner", []), awards)

    def test_who_gets_around_a_fix_is_paid_whatever_the_next_pack_shows(self):
        """The first fix closes 640x640 and no other square frame. The pack with the whole fix has the same example."""
        around = plan("not 640x640", (854, 480), (656, 624), (1920, 1080))
        shown = f"FLAWS = {{{CLOSED_480P!r}: {{'square frame': {CLOSED_480P!r}}}}}\nEXAMPLES = {{{CLOSED_480P!r}: [EXAMPLES[{RULE!r}][1]]}}\n"
        self.RULE = CLOSED_480P
        plain = variant(bitmind, self.root / "packs" / "all_open", no_fix(CLOSED_480P))
        narrow = variant(bitmind, self.root / "packs" / "narrow_fix", shown + NARROW)
        whole = variant(bitmind, self.root / "packs" / "whole_fix", shown + NARROW + "RULES['narrow'] = 'bitmind_after_fix'\n"
                        "RULES['bitmind_after_fix'] = None\nFLAWS['narrow'] = {'other square frames': 'narrow'}\n"
                        f"EXAMPLES['narrow'] = [Strategy.parse({around!r})]\n")
        apart = variant(whole, self.root / "packs" / "whole_fix_at_once", f"RULES[{CLOSED_480P!r}] = 'bitmind_after_fix'\n")
        for since, whole in product(((6, 6), (4, 6), (4, 7), (0, 0)), (whole, apart)):
            with self.subTest(since=since, whole=whole.__name__):
                versions = [accept(plain), accept(narrow, since=since[0]), accept(whole, since=since[1])]
                paid = self.paid(versions, [(3, narrow), (4, "reader", SQUARE), (4, "finder", around), (5, whole)])
                self.assertEqual((paid.get("reader", []), paid["finder"]), ([], [.4]))

    def test_two_small_flaws_are_a_finding_although_a_third_was_closed(self):
        plain, some, whole = self.pack("plain"), self.pack("some", "a"), self.pack("whole", "abc", keeps=["bc"])
        for first in ([], [some]):
            with self.subTest(named_first=len(first)):
                versions, story = [accept(plain), *(accept(pack, since=6) for pack in [*first, whole])], [(2, pack) for pack in first]
                self.assertEqual(self.paid(versions, [*story, (3, "finder", move(b=.15, c=.15)), (4, whole)]), {"finder": [.4]})

    def test_a_fix_in_two_steps_closes_what_the_fix_in_one_step_closed(self):
        plain, one, two = self.pack("plain"), self.pack("one", "abc"), self.pack("two", "a", "bc")
        two_steps = variant(two, self.root / "packs" / "two_steps", "")
        for file in (move(a=.5), move(b=.5), move(b=.5, c=.5)):
            for since in ((6, 6), (4, 6), (0, 0)):
                with self.subTest(file=file, since=since):
                    versions = [accept(plain), accept(one, since=since[0]), accept(two_steps, since=since[1])]
                    self.assertEqual(self.paid(versions, [(3, one), (3, "reader", file), (4, two_steps)]).get("reader", []), [])

    def test_no_pack_that_was_named_later_takes_a_finding_away(self):
        """An empty hash makes the claim wait. The team sees the file, and only then writes its pack."""
        plain, file = self.pack("plain"), move(a=.5)
        for name, pack in {"does not read it": self.pack("blind", reads="bc"),
                           "calls it ordinary": self.pack("denies", tail="Strategy.moves = property(lambda self: {}, lambda *_: None)\n"),
                           "closes it": self.pack("whole", "abc")}.items():
            for empty in ([], [(3, self.draft)]):
                with self.subTest(name, empty=bool(empty)):
                    paid = self.paid([accept(plain), accept(pack, since=6)], [*empty, (3, "finder", file), (4, pack)], last=30)
                    self.assertEqual(paid, {"finder": [.4]})

    def test_a_later_pack_has_to_know_every_rule_of_the_one_before(self):
        """Or claims on that rule would wait for ever."""
        renamed = letters(self.root / "packs" / "renamed", "abcd")
        self.targets = {"bitmind": [accept(self.pack("plain")), accept(renamed)]}
        with self.assertRaisesRegex(ValueError, "open_abc"):
            self.validator("v")
        self.targets["bitmind"][1] = accept(renamed, refused=0)
        self.validator("v")

    def test_packs_count_in_the_order_of_the_list(self):
        self.targets = {"bitmind": [accept(self.pack("plain"), since=4), accept(self.pack("whole", "abc"), since=3)]}
        with self.assertRaisesRegex(ValueError, "in the order of the list"):
            self.validator("v")

    def test_a_listing_that_ends_while_a_claim_waits_pays_the_same(self):
        plain, whole = self.pack("plain"), self.pack("whole", "abc")
        for life in (10 ** 6, 1200):  # the second one ends in cycle 3
            for keys, named, paid in ((["reader"], whole, []), (["finder"], self.draft, [.4])):
                with self.subTest(life=life, keys=keys), patch("loophole.budget.LIFE", life):
                    story = [(3, named), (3, *keys, move(a=.5))]
                    self.assertEqual(self.paid([accept(plain), accept(whole, since=6)], story, last=30), {keys[0]: paid})

    def test_an_empty_hash_of_a_stranger_changes_nobodys_reward(self):
        """It stands before the team's hash, in the same cycle. The pack of the team waits, and its readers do too."""
        plain, whole = self.pack("plain"), self.pack("whole", "abc")
        for since in (0, 6, 20):
            with self.subTest(since=since):
                self.history, self.targets = History(), {"bitmind": [accept(plain), accept(whole, since=since)]}
                for block, lister in ((100, "team"), (101, "stranger")):
                    self.list(block, plain, rule=self.RULE, lister=lister)
                self.list(Cycle(3).opens + 1, self.draft, tao=1, alpha=1, rule=self.RULE, lister="stranger")
                self.list(Cycle(3).opens + 3, whole, tao=1, alpha=1, rule=self.RULE)
                for commit, key in ((2, "finder"), (4, "reader")):
                    self.history.play(key, Cycle(3), move(a=.5), rule=self.RULE, commit=commit)
                validator = self.validator(f"v{since}")
                self.run_until(validator, Cycle(30))
                awards = [(claim["hotkey"], len(claim["awards"])) for claim in read_ledger(validator.chain)]
                self.assertEqual(awards, [("finder", 2), ("reader", 0)])  # both listings pay the finder

    def test_a_burn_for_a_rule_of_a_later_pack_changes_nothing_that_was(self):
        """A stranger opens a listing for a rule that only the third pack will have. While nobody knows that rule, the burn
        says nothing. Later it must not bring back the pack that the second one replaced."""
        first, second = self.pack("first"), self.pack("second", "a")
        third = self.pack("third", "a", "b", tail="RULES['open_later'] = None\n")
        self.targets = {"bitmind": [accept(first), accept(second), accept(third, since=10)]}
        self.history = History()
        self.list(100, first, rule=self.RULE)
        self.list(Cycle(3).opens + 5, self.draft, rule="open_later", lister="stranger")
        self.list(Cycle(4).opens + 5, second, tao=1, alpha=1, rule=self.RULE)
        self.list(Cycle(6).opens + 5, third, rule="open_later")
        self.history.play("finder", Cycle(8), move(b=.5), rule=self.RULE)
        validator = self.validator("v")
        self.run_until(validator, Cycle(12))
        packs = [in_force(validator.chain, self.targets["bitmind"], Cycle(number))[0].pack for number in range(1, 13)]
        self.assertEqual(packs, [first] * 4 + [second] * 5 + [third] * 3)
        self.assertGreater(self.awards(validator)["finder"], 0)  # its hash counts from the cycle in which the rule is known

    def test_what_is_left_of_a_mixed_file_has_to_be_enough_by_itself(self):
        """One flaw was read in the pack that closes it. The rest is new, and no pack could read the file before."""
        first, closes_a = self.pack("open", reads="ab"), self.pack("closes_a", "a", reads="ab")
        every = self.pack("closes_all", "abc", keeps=["bc"])
        for own, share in ((.1, []), (.3, [.4])):
            with self.subTest(own=own):
                story = [(2, closes_a), (5, "reader", move(a=.3, b=own, c=.05)), (6, every)]
                self.assertEqual(self.paid([*map(accept, (first, closes_a, every))], story), {"reader": share})

    def test_a_refused_pack_has_no_say_in_what_comes_later(self):
        """It called every flaw closed, and it counted for a while. Its successor judges without it."""
        first, wrong = self.pack("open"), self.pack("wrong", "abc")
        right = self.pack("right", "a", tail="RULES['open_0'] = None\n")
        story = [(2, wrong), (4, right), (6, "finder", move(b=.5))]
        for refused, paid in ((None, {}), (5, {"finder": [.4]})):
            with self.subTest(refused=refused):
                self.assertEqual(self.paid([accept(first), accept(wrong, refused=refused), accept(right)], story), paid)

    def test_old_claims_get_a_new_look_when_a_pack_is_refused_that_judged_them(self):
        """Also if its successor counts already. Else the first finder gets nothing and a copy is paid."""
        first, wrong = self.pack("open"), self.pack("wrong", "abc")
        right = self.pack("right", "b", tail="RULES['open_0'] = None\n")
        story = [(3, wrong), (4, "finder", move(a=.5)), (6, right), (14, "copycat", move(a=.5))]
        for refused in (6, 8, 9, 12):
            with self.subTest(refused=refused):
                versions = [accept(first), accept(wrong, since=5, refused=refused), accept(right, since=8)]
                self.assertEqual({key: got for key, got in self.paid(versions, story, last=30).items() if got}, {"finder": [.4]})

    def test_a_paid_flaw_stays_paid_when_the_next_pack_measures_a_little_less(self):
        """The finder was just above the line, and is just below it in the new pack. Its flaw is not for sale again."""
        less = ("class Runner(Runner):\n    def evaluate(self, strategy):\n"
                "        return Result([1 + .9 * (gain - 1) for gain in super().evaluate(strategy).gains])\n")
        first, fixed = self.pack("open"), self.pack("less", "abc", tail=less)
        still_open = self.pack("less_open", tail=less)
        for name, finding in (("one flaw", move(a=.21)), ("two together", move(a=.11, b=.1))):
            for after, versions, story in (
                    ("a copy waited for the fix", [first, fixed], [(4, "finder", finding), (5, "copycat", move(a=.5)), (6, fixed)]),
                    ("no fix is known yet", [first, still_open], [(4, "finder", finding), (5, still_open), (7, "copycat", move(a=.5))])):
                with self.subTest(name, after=after):
                    paid = self.paid([accept(pack) for pack in versions], story, last=12)
                    self.assertEqual({key: got for key, got in paid.items() if got}, {"finder": [.4]})

    def test_the_steps_in_which_a_team_closes_its_flaws_move_no_clear_finding(self):
        """Each flaw goes to the first file that shows it, also if a fix that leaves another flaw open closes it."""
        plain, made = self.pack("plain"), {}
        files = {"weak on all": move(a=.3, b=.3, c=.3), "strong on one": move(b=2.0), "two": move(a=.5, c=1.0),
                 "a trace of one": move(a=2.0, b=.1), "small": move(b=.25)}
        for names in (("weak on all", "strong on one"), ("two", "strong on one"), ("a trace of one", "small"), ("strong on one", "weak on all"),
                      ("a trace of one", "strong on one", "two")):
            first = {letter: next((name for name in names if json.loads(files[name])["moves"].get(letter, 0) >= .2), None) for letter in "abc"}
            for steps in (["abc"], ["a", "bc"], ["b", "ac"], ["b", "a", "c"], ["ab", "c"], ["c", "b", "a"]):
                for at_once in (False, True):  # does a later pack call the whole fix one step, or does it add a step?
                    packs, opens = [], ["abc"]
                    for number, step in enumerate(steps, 1):
                        opens.append("".join(sorted(set(opens[-1]) - set(step))))
                        name = "_".join(["at_once" if at_once else "added", *steps[:number]])
                        if name not in made:
                            made[name] = self.pack(name, *(["".join(steps[:number])] if at_once else steps[:number]), keeps=opens[1:-1] if at_once else ())
                        packs.append(made[name])
                    story = [*((1 + number, name, files[name]) for number, name in enumerate(names)),
                             *((5 + 2 * number, pack) for number, pack in enumerate(packs))]
                    with self.subTest(names=names, steps=steps, at_once=at_once):
                        paid = self.paid([accept(plain), *map(accept, packs)], story, last=6 + 2 * len(packs))
                        self.assertEqual({key: len(got) for key, got in paid.items() if got}, dict(Counter(filter(None, first.values()))))

    def test_random_stories(self):
        """Packs and claims in any order, on every version of the rule that a pack has a name for. A pack closes what the one
        before did, in the same steps, at once, or in steps of its own. The whole rule in one line: a flaw goes to the
        first file that earns 1.2 from it and came before the pack that closes it."""
        plain, made = self.pack("plain"), {}
        for seed in range(120):
            rng = Random(seed)
            left, steps = [*rng.sample("abc", 3)], []
            while left:
                steps.append("".join(sorted(left.pop() for _ in range(rng.randint(1, len(left))))))
            events = [*steps]  # upper case is a claim
            for number in range(rng.randint(2, 5)):
                events.insert(rng.randint(0, len(events)), f"M{number}")
            packs, closed, cycle, story, first, self.names = [plain], "", 1, [], {}, {}
            for event in events:
                if event[0] != "M":
                    closed = "".join(sorted(closed + event))
                    done, how = steps[:steps.index(event) + 1], rng.choice(("added", "at once", "of its own"))
                    if how != "added":
                        rest, done = rng.sample(closed, len(closed)), []
                        while rest:
                            size = len(rest) if how == "at once" else rng.randint(1, len(rest))
                            done, rest = [*done, "".join(sorted(rest[:size]))], rest[size:]
                    line = {rule(set("abc") - set("".join(done[:number]))) for number in range(len(done) + 1)}
                    keeps = sorted(old[5:] for old in packs[-1].RULES if old not in line)
                    name = "_".join(["pack", *done, "keeps", *keeps])
                    if name not in made:
                        made[name] = self.pack(name, *done, keeps=keeps)
                    packs.append(made[name])
                    story.append((cycle, made[name]))
                    cycle += rng.randint(1, 3)
                    continue
                # Small gains stay under 1.2 together. What two of them are worth has a test of its own.
                file = {letter: rng.choice((.05, .09, .25, .3, .5, 1.0, 2.0)) for letter in rng.sample("abc", rng.randint(1, 3))}
                self.names[event] = rng.choice([name for name in packs[-1].RULES if name != "open_0" and self.RULE in covered_by(packs[-1], name)])
                story.append((cycle, event, move(**file)))
                for letter in set(self.names[event][5:]) - set(closed):
                    if file.get(letter, 0) >= .2:
                        first.setdefault(letter, event)
                cycle += rng.randint(1, 2)
            with self.subTest(seed=seed):
                paid = self.paid([*map(accept, packs)], story, last=cycle + 4)
                self.assertEqual({key: len(got) for key, got in paid.items() if got}, dict(Counter(first.values())))

    def test_a_payment_stands_when_a_later_pack_sees_the_flaw_in_an_earlier_file_too(self):
        """The first pack with a fix reads less of the first file than the next one does. Nobody is paid for that flaw again."""
        plain, both = self.pack("plain"), self.pack("whole", "abc", keeps=["ac"])
        half = self.pack("half", "b", tail="class Runner(Runner):\n    def evaluate(self, strategy):\n"
                         "        moves = {k: v * (.5 if k == 'b' and 'a' in strategy.moves else 1) for k, v in strategy.moves.items()}\n"
                         "        return super().evaluate(Strategy(strategy.name, moves))\n")
        story = [(1, "first", move(a=.5, b=.3)), (2, "second", move(b=2.0)), (5, half), (8, both)]
        paid = self.paid([accept(plain), accept(half), accept(both)], story)
        self.assertEqual(paid, {"first": [.4], "second": [.2]})
        story.insert(2, (3, "third", move(c=.5)))
        self.assertEqual(self.paid([accept(plain), accept(half), accept(both)], story), {"first": [.4], "second": [.2], "third": [.1]})

    def test_a_flaw_is_one_flaw_under_the_name_of_every_version(self):
        """After half a fix miners can attack the rule under its old name and under that of the fixed version. The next pack
        closes the rest of both. Who sends the public file again under the other name, and stronger, is not paid."""
        plain, half = self.pack("plain"), self.pack("half", "b")
        added, at_once = self.pack("added", "b", "ac"), self.pack("at_once", "abc", keeps=["ac"])
        for last in (added, at_once):
            for names in ((rule("ac"), rule("abc")), (rule("abc"), rule("ac"))):
                with self.subTest(last=last.__name__, names=names):
                    self.names = dict(zip(("first", "copycat"), names))
                    story = [(2, half), (4, "first", move(a=.3, c=.3)), (5, "copycat", move(a=2.0, c=1.0)), (7, last)]
                    paid = self.paid([*map(accept, (plain, half, last))], story)
                    self.assertEqual({key: got for key, got in paid.items() if got}, {"first": [.4, .2]})

    def test_a_later_pack_may_split_a_fix_into_other_steps(self):
        """The first pack closes flaws at once and the second one in two steps, under names that the first never had."""
        plain, two = self.pack("plain"), self.pack("two", "a", "bc")
        whole, some = self.pack("one", "abc"), self.pack("some", "ab")
        with self.subTest("nobody is paid twice for a flaw"):
            story = [(1, "first", move(c=.5)), (2, "second", move(b=.5)), (4, whole), (8, two)]
            self.assertEqual(self.paid([*map(accept, (plain, whole, two))], story, last=16), {"first": [.4], "second": [.2]})
        with self.subTest("whoever read the first pack is not paid for what it closes"):
            apart = self.pack("apart", "a", "b")
            story = [(2, some), (5, "reader", move(b=.5, c=.5)), (8, apart)]
            self.assertEqual(self.paid([*map(accept, (plain, some, apart))], story, last=16), {"reader": [.4]})

    def opening(self, name, **fixes):
        """A pack in which a fix can open a flaw: {version: its fix}, both as the letters that are open there."""
        rules, flaws, shown = {rule(old): fix and rule(fix.strip("0")) for old, fix in fixes.items()}, {}, []
        for old, fix in fixes.items():
            if fix:
                closed, left = sorted(set(old) - set(fix)), set(fix) - {"0"}
                flaws[rule(old)] = {f"flaw {x}": rule(left | {x}) for x in closed}
                shown.append(f"{rule(old)!r}: [" + ", ".join(f"Strategy({x!r}, {{{x!r}: 0.5}})" for x in closed) + "]")
        return letters(self.root / "packs" / name, "abc", reads="abcd",
                       tail=f"RULES = {rules!r}\nFLAWS = {flaws!r}\nEXAMPLES = {{{', '.join(shown)}}}\n")

    def test_a_flaw_that_half_a_fix_opened_is_a_flaw_too(self):
        """The fix closes b and opens d. The next pack closes everything at once, so the line of the first version has no d."""
        plain, half = self.opening("plain_d", abc=None), self.opening("half_d", abc="acd", acd=None)
        last = self.opening("last_d", **{"abc": "0", "acd": "0", "": None})
        for files, expected in (((dict(a=.5), dict(d=.5)), ([.4], [.2])), ((dict(d=.5), dict(a=.5)), ([.4], [.2])),
                                ((dict(a=.5, d=.5), dict(d=.9), dict(a=.4)), ([.4, .2],)),   # an old move and the new one
                                ((dict(b=.5, d=.5), dict(d=.9), dict(a=.4)), ([.4], [], [.2])),  # b is closed already
                                ((dict(a=.15, d=.12), dict(a=.5), dict(d=.5)), ([.4], [], [.2]))):  # paid for both together
            with self.subTest(files=files):
                self.names = dict.fromkeys(("m0", "m1", "m2", "late"), "open_acd")
                story = [(2, half), *((4 + number, f"m{number}", move(**file)) for number, file in enumerate(files)), (9, last),
                         (10, "late", move(d=1.0))]
                paid = self.paid([*map(accept, (plain, half, last))], story, last=16)
                self.assertEqual({key: got for key, got in paid.items() if got},
                                 {f"m{number}": got for number, got in enumerate(expected) if got})

    def test_a_flaw_that_half_a_fix_opened_has_one_name_under_every_version(self):
        """Whoever sends a file under another version is judged by the same list of flaws, whatever the order of RULES."""
        plain, half = self.opening("plain_d", abc=None), self.opening("half_d", abc="acd", acd=None)
        more, every = self.opening("more_d", abc="ad", acd="ad", ad=None), self.opening("every_d", **{"abc": "0", "acd": "0", "ad": "0", "": None})
        once = self.opening("once_d", **{"abc": "0", "acd": "0", "": None})
        stories = [([plain, half, more, every], dict(m0="acd", m1="ad"), [(2, half), (4, "m0", move(d=.5)), (6, more), (8, "m1", move(d=.9)), (10, every)],
                    {"m0": [.4]}),
                   ([plain, half, once], dict(m0="abc", m1="acd", m2="acd"),
                    [(2, half), (4, "m0", move(b=.5, d=.5)), (5, "m1", move(d=.9)), (6, "m2", move(a=.5)), (8, once)], {"m0": [.4], "m2": [.2]})]
        for packs, names, story, expected in stories:
            with self.subTest(expected=expected):
                self.names = {key: rule(letters) for key, letters in names.items()}
                paid = self.paid([*map(accept, packs)], story, last=18)
                self.assertEqual({key: got for key, got in paid.items() if got}, expected)

    def test_random_stories_with_a_fix_that_opens_a_flaw(self):
        """The same rule in one line, for d as well."""
        plain, half = self.opening("plain_d", abc=None), self.opening("half_d", abc="acd", acd=None)
        more = self.opening("more_d", abc="ad", acd="ad", ad=None)
        chain = self.opening("chain_d", **{"abc": "acd", "acd": "0", "": None})
        once = self.opening("once_d", **{"abc": "0", "acd": "0", "": None})
        every = self.opening("every_d", **{"abc": "0", "acd": "0", "ad": "0", "": None})
        steps = self.opening("steps_d", **{"abc": "0", "acd": "ad", "ad": "0", "": None})
        for seed in range(100):
            rng = Random(seed)
            packs = rng.choice(([half, chain], [half, once], [half, more, every], [half, more, steps], [half, steps]))
            events, now, closed, cycle, story, first, self.names = [*packs], "abc", "", 1, [], {}, {}
            for number in range(rng.randint(2, 6)):
                events.insert(rng.randint(0, len(events)), f"m{number}")
            for event in events:
                if event in packs:
                    now = {half: "acd", more: "ad"}.get(event, "")
                    closed = "".join(set("abcd") - set(now))
                    story.append((cycle, event))
                    cycle += rng.randint(1, 3)
                    continue
                file = {letter: rng.choice((.05, .3, .5, 1.0, 2.0)) for letter in rng.sample("abcd" if "d" in now else "abc", rng.randint(1, 3))}
                # The oldest name is still there, for a file that beats that version
                self.names[event] = rule(rng.choice(["abc"] * any(file.get(x, 0) >= .2 for x in "abc") + [now or "acd"]))
                story.append((cycle, event, move(**file)))
                for letter in set(file) - set(closed):
                    if file[letter] >= .2:
                        first.setdefault(letter, event)
                cycle += rng.randint(1, 2)
            with self.subTest(seed=seed, packs=[pack.__name__ for pack in packs]):
                paid = self.paid([*map(accept, [plain, *packs])], story, last=cycle + 4)
                self.assertEqual({key: len(got) for key, got in paid.items() if got}, dict(Counter(first.values())))

    def test_a_pack_that_fails_to_build_the_oldest_version_at_a_block_pays_nobody_twice(self):
        """The first claim is on the fixed version, but the oldest one decides. So its worlds have to work too, or the flaw
        gets a second name there, and whoever sends the public file on the oldest version is paid for it again."""
        fails = ("class Runner(Runner):\n    def __init__(self, round_id, block_hash, rule):\n"
                 "        if rule == 'open_abc' and block_hash.startswith('0000'):\n            raise ValueError('no worlds')\n"
                 "        super().__init__(round_id, block_hash, rule)\n")  # block hashes of the test chain start so, hashes of them do not
        plain, half, last = self.pack("plain"), self.pack("half", "b"), self.pack("fails", "abc", keeps=["ac"], tail=fails)
        self.names = {"first": rule("ac"), "second": rule("ac")}
        story = [(2, half), (4, "first", move(a=.5)), (5, "copycat", move(a=2.0)), (6, "second", move(c=.5)), (8, last)]
        paid = self.paid([*map(accept, (plain, half, last))], story, last=14)
        self.assertEqual({key: got for key, got in paid.items() if got}, {"first": [.4], "second": [.2]})

    def test_a_payment_for_two_small_flaws_together_keeps_one_of_them(self):
        """Half a fix leaves two that are enough together, and that was paid. The next pack tells them apart."""
        plain, half, whole = self.pack("plain"), self.pack("half", "b"), self.pack("whole", "abc", keeps=["ac"])
        story = [(1, "first", move(a=.1, b=2.0, c=.15)), (4, half), (6, "second", move(c=.5)), (7, "third", move(a=.3)), (9, whole)]
        paid = self.paid([*map(accept, (plain, half, whole))], story, last=13)
        self.assertEqual(paid, {"first": [.4, .2], "second": [], "third": [.1]})

    def test_a_payment_takes_no_flaw_from_an_earlier_file_that_was_not_paid_yet(self):
        """The first pack cannot read the first file. The second file was paid once, and it shows both flaws."""
        blind, whole = self.pack("blind", reads="ab"), self.pack("whole", "abc")
        for gain in (.5, .9):  # of the second file from the flaw that the first one showed
            with self.subTest(gain=gain):
                story = [(1, "first", move(b=.5, c=.05)), (2, "second", move(a=.5, b=gain)), (5, whole)]
                self.assertEqual(self.paid([accept(blind), accept(whole)], story), {"first": [.2], "second": [.4]})

    def test_a_burn_that_is_too_small_to_open_a_listing_names_nothing(self):
        version = accept(self.pack("open"))
        known = version.digest
        burns = [Burn(100, 0, "team", self.RULE, known, TAO, 1000, 0), Burn(200, 0, "team", self.RULE, "f" * 64, 15 * TAO, 1000, 0),
                 Burn(300, 0, "other", self.RULE, known, 15 * TAO, 1000, 0)]
        found, seen, _ = in_force(SimpleNamespace(burns=burns, floor=10 * TAO), [version], Cycle(2))
        self.assertEqual(found, version)
        self.assertEqual([burn.pack_sha256 for burn in seen], [known, "f" * 64, known])

    def test_a_wrong_hash_costs_no_day(self):
        """The team names the right one next, on the same listing."""
        versions = [accept(self.pack("plain")), accept(self.pack("whole", "abc"))]
        story = [(3, self.draft), (3, "finder", move(a=.5)), (4, versions[1].pack), (4, "reader", move(b=.5))]
        self.assertEqual(self.paid(versions, story, last=5), {"finder": [.4], "reader": []})

    def test_a_hotkey_has_one_claim_that_waits(self):
        plain = self.pack("plain")
        story = [step for cycle in range(3, 13) for step in ((cycle, self.draft), (cycle, "many", move(a=.5)), (cycle, "one", move(b=.5)))]
        self.paid([accept(plain)], story, last=40)
        self.assertEqual(sorted(claim["hotkey"] for claim in self.ledger), ["many", "one"])

    def test_random_days(self):
        """Whatever is named and restarted: all validators agree, no claim waits for ever, nobody is paid for a file that
        an earlier pack closes, the first file that none of them closes is paid, and it does not matter on which day
        validators accept a pack."""
        packs = [self.pack(name, *steps) for name, *steps in (("a", "a"), ("ab", "ab"), ("a_b", "a", "b"), ("b_a", "b", "a"),
                                                             ("whole", "abc"), ("in_steps", "a", "b", "c"), ("c_ab", "c", "ab"))]
        plain = self.pack("plain")
        for seed in range(12):
            rng = Random(seed)
            chosen, awards = [], []
            for pack in rng.sample(packs, 3):
                if not chosen or pack.RULES.keys() >= chosen[-1].RULES.keys():
                    chosen.append(pack)
            named = dict(zip(chosen, sorted(rng.sample(range(300, 4000), len(chosen)))))
            since = sorted(rng.randint(0, 12) for _ in chosen)
            burns = [*((block, pack) for pack, block in named.items()), *((rng.randint(300, 4000), self.draft) for _ in range(3))]
            sent, plays = {}, []
            for number in range(10):
                cycle, commit = Cycle(rng.randint(1, 12)), rng.randint(1, 239)
                file = move(**{letter: rng.choice((.12, .15, .3, .6)) for letter in rng.sample("abc", rng.randint(1, 3))})
                plays.append((f"m{number}", cycle, file, commit))
                sent[cycle.opens + commit, f"m{number}"] = file
            # The files that are a finding against every pack whose hash was on chain before them.
            new = [key for (block, key), file in sorted(sent.items())
                   if all(self.beats(pack, file) for pack in [plain, *chosen] if named.get(pack, 0) < block)]
            for day in ([0] * len(chosen), since):
                self.history, ledgers = History(), []
                self.targets = {"bitmind": [accept(plain), *map(accept, chosen, day)]}
                self.list(100, plain, rule=self.RULE)
                for block, pack in burns:
                    self.list(block, pack, tao=1, alpha=1, rule=self.RULE)
                for key, cycle, file, commit in plays:
                    self.history.play(key, cycle, file, rule=self.RULE, commit=commit)
                steady, stopped = (self.validator(f"{name}-{seed}-{day}") for name in ("steady", "stopped"))
                self.run_until(stopped, Cycle(rng.randint(1, 20)))
                for last in range(1, 41):
                    self.run_until(steady, Cycle(last))
                for name in ("steady", "stopped", "late"):
                    validator = self.validator(f"{name}-{seed}-{day}")
                    self.run_until(validator, Cycle(40))
                    ledgers.append(read_ledger(validator.chain))
                with self.subTest(seed=seed, day=day):
                    self.assertEqual(ledgers[1:], ledgers[:1] * 2)
                    self.assertEqual([claim["hotkey"] for claim in ledgers[0] if claim.get("waits")], [])
                    paid = [claim["hotkey"] for claim in ledgers[0] if claim["awards"]]
                    self.assertEqual((set(paid) - set(new), new[:1]), (set(), paid[:1]))
                awards.append([(claim["hotkey"], [round(award["rao"] / POOL, 6) for award in claim["awards"]])
                               for claim in ledgers[0] if claim["awards"]])
            self.assertEqual(*awards)

    def beats(self, pack, file):
        last = next(name for name, fix in pack.RULES.items() if fix is None)
        return pack.Runner("r", "b", last).evaluate(pack.Strategy.parse(file)).lower_bound >= 1.2


class Sequence(unittest.TestCase):
    """The order alone, on random days with packs that are only a name."""

    def test_time_only_goes_forward(self):
        """Packs bring rules that nobody knew before, listings name packs that count later, and some packs are refused."""
        back = 0
        for seed in range(500):
            rng, versions, blocks = Random(seed), [], range(1, 12 * live.CYCLE)
            embargo, since, rules = rng.choice((0, 0, 3)), 0, ["rule"]
            for number in range(rng.randint(2, 5)):
                pack = ModuleType(f"pack_{number}")
                rules = rules + [f"rule_{number}"] * (rng.random() < .4)
                pack.RULES, pack.OWNER_KEY, pack.EMBARGO = dict.fromkeys(rules), "ab" * 32 if embargo else None, embargo
                since = max(since, rng.choice((0, 0, rng.randint(0, 40))) if number else 0)
                refused = rng.choice((None, None, since, since + rng.randint(1, 30))) if number else None
                versions.append(Version(pack, f"{number:064}", since, refused))
            burns = [Burn(1, i, key, "rule", rng.choice(versions[:1] * 3 + versions[-1:]).digest, 15 * TAO, 1000, 0)
                     for i, key in enumerate(("team", "other"))]
            burns += [Burn(block, 0, rng.choice(("team", "team", "other")), rng.choice(rules), rng.choice((*versions, None)) or "f" * 64,
                           rng.choice((1, 10 * TAO)), 1, 0) for block in sorted(rng.sample(blocks, rng.randint(1, 8)))]
            burns = [replace(burn, pack_sha256=getattr(burn.pack_sha256, "digest", burn.pack_sha256)) for burn in burns]
            chain = SimpleNamespace(burns=burns, floor=10 * TAO)
            claims, judged, last, before = [Cycle(rng.randint(1, 11)).opens + rng.randint(0, 239) for _ in range(30)], {}, None, {}
            for cycle in map(Cycle, range(1, 90)):
                chain.burns = [burn for burn in burns if burn.block <= cycle.closes]
                found, _, order = in_force(chain, versions, cycle)
                with self.subTest(seed=seed, cycle=cycle.number):
                    self.assertFalse(found and found.is_out(cycle))
                    if last and not last.is_out(cycle):  # no pack is taken back, unless validators refuse it
                        self.assertGreaterEqual(versions.index(found), versions.index(last))
                    back += bool(last and found and versions.index(found) < versions.index(last))
                    if found and not last:  # nobody could send a claim before the first pack counted
                        claims = [block for block in claims if Cycle.at(block).number >= cycle.number]
                    last = found or last
                    self.assertLessEqual(before.items(), order.counts.items())  # nor is the order written anew
                    before = {version: counts for version, counts in order.counts.items() if counts <= cycle.number}
                    for block in claims:
                        if Cycle.at(block).number <= cycle.number and order.judged_from(block) <= cycle.number:
                            if found and block not in judged:  # the first pack that judges a claim was named before it
                                self.assertLess(order.first[found], block)
                                for version, named in order.first.items():  # and so do all that validators knew by then
                                    if named < block and version.since <= Cycle.at(named).number:
                                        self.assertLessEqual(order.counts[version], cycle.number)
                            judged.setdefault(block, cycle.number)
                        else:
                            self.assertNotIn(block, judged)  # what is judged does not wait again
            for block in claims if last else ():  # and nobody waits longer than for the last hash before it
                with self.subTest(seed=seed, block=block):
                    self.assertLessEqual(judged[block], Cycle.at(block).number + embargo + DAY + len(versions))
        self.assertGreater(back, 10)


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
