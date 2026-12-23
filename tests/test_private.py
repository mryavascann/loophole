"""A finding on a live rule: its team reads it first, everybody else after the embargo, and the pay is the same."""

from contextlib import redirect_stdout
from dataclasses import replace
from importlib.util import module_from_spec, spec_from_file_location
import io
from pathlib import Path
import shutil
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from loophole.chain import FIELD, MAX_SEALED, Chain, commitment
from loophole.demo import ANY_FRAME, FIRST_DRAFT, WITH_FIX
from loophole.live import Cycle, Validator, accept, audit, in_force, naming
from loophole.packs import no_fix, variant
from loophole.story import OWN_RULE, story
from loophole.subtensor_chain import SubtensorChain
from loophole.validator import read_ledger
from targets.bitmind_sn34 import pack as bitmind
from targets.taoshi_sn8 import pack as taoshi
from tests.test_live import COPY, FEE, RULE, SALT, SQUARE, History, Live, Stored

try:
    from loophole.private import Lock, envelope, new_key, owner_copy, read_copy, round_at, seal, signature, time_of, unlock
    SECRET, PUBLIC = new_key()
except ModuleNotFoundError as error:
    if error.name != "nacl":
        raise
    raise unittest.SkipTest("needs PyNaCl") from error

EMBARGO, NOTICE = 3, 1
TRIM, TRIM_RULE = Path("strategies/fee_trim.json").read_bytes(), "taoshi_before_fix"


class PrivateHistory(History):
    """A block takes 12 seconds here, and locked bytes open when the head of the chain is late enough."""

    def play(self, key, cycle, data, rule=RULE, *, copy=None, locked=None, late=0, reveal=5):
        self.store(key, cycle.opens + 10, naming(commitment(key, SALT, data), rule))
        opens = round_at(1000 * 12 * (cycle.seed + EMBARGO * 360)) + late
        self.store(key, cycle.seed + reveal, Lock(owner_copy(PUBLIC, SALT, data) if copy is None else copy,
                                                  SALT + data if locked is None else locked, opens))


class PrivateStored(Stored):
    def read_commitment(self, key, block):
        seen = [(at, data) for at, data in self.history.stored[key] if at <= block]
        return (seen[-1][0], "" if isinstance(seen[-1][1], Lock) else seen[-1][1].hex()) if seen else None

    def read_lock(self, key, block):
        seen = [(at, data) for at, data in self.history.stored[key] if at <= block]
        return seen[-1] if seen and isinstance(seen[-1][1], Lock) else None

    def time_at(self, block):
        return 1000 * 12 * block

    block_time = 12_000

    def unlock(self, lock):
        if round_at(self.time_at(self.history.head)) < lock.round:
            raise ConnectionError("this round has no signature yet")
        return None if lock.locked == b"broken" else lock.locked


class Private(Live):
    def setUp(self):
        super().setUp()
        self.history = PrivateHistory()
        secret = f"\nOWNER_KEY = {PUBLIC.hex()!r}\nEMBARGO = {EMBARGO}\n"
        self.draft, self.any_frame, self.fixed = packs = [
            variant(bitmind, self.root / "packs" / name, text + secret) for name, text in
            (("private_first_draft", FIRST_DRAFT), ("private_any_frame", ANY_FRAME), ("private_with_fix", WITH_FIX))]
        self.targets = {"bitmind": [accept(pack) for pack in packs]}
        self.enterContext(patch("loophole.live.NOTICE", NOTICE))

    def validator(self, name, first=1):
        return Validator(PrivateStored(self.history, self.root / name), self.targets, first)

    def with_an_open_rule(self):
        """BitMind's rule in the open, where ann wins 400 alpha, and Taoshi's as a private one, where bob does."""
        any_frame = story(self.root / "open")["bitmind"][1]
        private = variant(taoshi, self.root / "packs" / "private_taoshi",
                          no_fix(TRIM_RULE) + f"OWNER_KEY = {PUBLIC.hex()!r}\nEMBARGO = {EMBARGO}\n")
        self.targets = {"bitmind": [any_frame], "taoshi": [accept(private)]}
        self.list(50, any_frame.pack)
        self.list(60, private, rule=TRIM_RULE, lister="another team")

    def paid(self, validator):
        validator.chain.advance()
        return {key: sum(paid.get(key, 0) for _, paid in validator.chain.payouts) for key in ("ann", "bob")}

    def test_nothing_is_judged_before_the_embargo_ends_and_then_it_is_paid(self):
        self.list(100, self.any_frame)
        self.history.play("ann", Cycle(1), SQUARE)
        watcher = self.validator("watcher")
        self.run_until(watcher, Cycle(EMBARGO))
        self.assertEqual(self.awards(watcher), {})
        self.run_until(watcher, Cycle(1 + EMBARGO))
        self.assertGreater(self.awards(watcher)["ann"], 0)

    def test_the_rehearsal_on_a_node_expects_what_the_rules_say(self):
        """It takes 18 minutes there, so a wrong file or a wrong expectation should show here."""
        spec = spec_from_file_location("rehearse_testnet", "scripts/localnet/rehearse_testnet.py")
        script = module_from_spec(spec)
        spec.loader.exec_module(script)
        self.targets = story(self.root / "packs", PUBLIC.hex(), EMBARGO)
        packs = dict(zip(("first_draft", "any_frame", "with_fix"), (version.pack for version in self.targets["bitmind"])))
        self.list(Cycle(1).opens - 20, packs["first_draft"])
        self.list(Cycle(1).opens - 10, self.targets["taoshi"][0].pack, rule=TRIM_RULE)
        self.list(Cycle(1).opens - 5, self.targets["loophole"][0].pack, rule=OWN_RULE)
        for number, (key, rule, file, _) in enumerate(script.SENT):
            history = PrivateHistory if rule == TRIM_RULE else History
            history.play(self.history, key, Cycle(1 + number), Path(f"strategies/{file}.json").read_bytes(), rule)
            if number < len(script.NAMED):
                self.list(Cycle(1 + number).opens + 60, packs[script.NAMED[number]], tao=1, alpha=1)
        validator = self.validator("one")
        reports = self.run_until(validator, Cycle(len(script.SENT) + EMBARGO))
        self.assertEqual({(row["hotkey"], row["rule"]): row["decision"] for report in reports for row in report["findings"]},
                         {(key, rule): decision for key, rule, _, decision in script.SENT})
        self.assertEqual({(claim["hotkey"], claim["rule"]) for claim in read_ledger(validator.chain) if claim["awards"]},
                         {("finder-1", RULE), ("finder-2", TRIM_RULE)})

    def test_the_team_reads_it_at_once_and_nobody_else_can(self):
        self.history.play("ann", Cycle(1), SQUARE)
        _, lock = self.history.stored["ann"][-1]
        self.assertEqual(read_copy(SECRET, lock.copy), (SALT, SQUARE))
        self.assertIsNone(read_copy(new_key()[0], lock.copy))
        self.assertNotIn(SQUARE[:16], lock.copy)

    def test_a_miner_that_sends_the_team_something_else_is_not_paid(self):
        """Everybody can make the team's copy again from the opened file, so a wrong one shows."""
        other = new_key()[1]
        for name, wrong in (("garbage", b"x" * 200), ("another file", owner_copy(PUBLIC, SALT, COPY)),
                            ("another key", owner_copy(other, SALT, SQUARE)), ("nothing", b"")):
            with self.subTest(name):
                self.history = PrivateHistory()
                self.list(100, self.any_frame)
                self.history.play("bob", Cycle(1), SQUARE, copy=wrong)
                self.history.play("cat", Cycle(1), SQUARE)
                watcher = self.validator(name.replace(" ", "-"))
                self.run_until(watcher, Cycle(1 + EMBARGO))
                self.assertEqual(set(self.awards(watcher)), {"cat"})

    def test_a_lock_that_is_broken_or_opens_at_another_time_does_not_count_and_stops_nobody(self):
        for name, change in (("broken", {"locked": b"broken"}), ("early", {"late": -1}), ("late", {"late": 10**6}),
                             ("short", {"locked": b"x"}), ("empty", {"locked": b""})):
            with self.subTest(name):
                self.history = PrivateHistory()
                self.list(100, self.any_frame)
                self.history.play("bob", Cycle(1), SQUARE, **change)
                self.history.play("cat", Cycle(1), SQUARE)
                watcher = self.validator(name)
                self.run_until(watcher, Cycle(1 + EMBARGO))
                self.assertEqual(set(self.awards(watcher)), {"cat"})

    def test_an_open_reveal_does_not_count_on_a_private_rule(self):
        self.list(100, self.any_frame)
        History.play(self.history, "ann", Cycle(1), SQUARE)
        watcher = self.validator("watcher")
        self.run_until(watcher, Cycle(1 + EMBARGO))
        self.assertEqual(self.awards(watcher), {})

    def test_the_order_of_commitments_decides_and_not_when_a_lock_opens(self):
        self.list(100, self.any_frame)
        self.history.play("ann", Cycle(1), SQUARE)
        self.history.play("copycat", Cycle(2), COPY)
        self.list(3 * 360 + 1, self.fixed, tao=10**7, alpha=1)
        watcher = self.validator("watcher")
        self.run_until(watcher, Cycle(5 + EMBARGO + NOTICE + EMBARGO))
        awards = self.awards(watcher)
        self.assertGreater(awards["ann"], 0)
        self.assertFalse(awards.get("copycat"))

    def test_a_late_or_restarted_validator_reaches_the_same_ledger(self):
        self.list(100, self.any_frame)
        self.history.play("ann", Cycle(1), SQUARE)
        self.history.play("copycat", Cycle(2), COPY)
        steady, stopped = self.validator("steady"), "stopped"
        for number in range(1, 5 + EMBARGO):
            self.run_until(steady, Cycle(number))
            if number in (2, 1 + EMBARGO):
                self.run_until(self.validator(stopped), Cycle(number))
        self.run_until(self.validator(stopped), Cycle(4 + EMBARGO))
        late = self.validator("late")
        self.run_until(late, Cycle(4 + EMBARGO))
        self.assertTrue(read_ledger(steady.chain))
        self.assertEqual(read_ledger(steady.chain), read_ledger(late.chain))
        self.assertEqual(read_ledger(steady.chain), read_ledger(self.validator(stopped).chain))

    def test_a_new_pack_starts_nothing_over_that_is_still_locked(self):
        """All targets would be read again from the first cycle, for a pack that changes no cycle judged so far."""
        self.list(100, self.any_frame)
        self.history.play("ann", Cycle(1), SQUARE)
        *known, new = self.targets["bitmind"]
        self.targets["bitmind"] = known
        self.run_until(self.validator("v1"), Cycle(1 + EMBARGO))
        for since, goes_on_with in ((2, 2 + EMBARGO), (1, 0)):
            with self.subTest(since=since):
                self.targets["bitmind"] = [*known, replace(new, since=since)]
                self.assertEqual(self.validator("v1").next.number, goes_on_with)

    def test_a_crash_after_the_judging_is_repeated_from_the_last_saved_state(self):
        self.list(100, self.any_frame)
        self.history.play("ann", Cycle(1), SQUARE)
        crashing, steady = self.validator("crashing"), self.validator("steady")
        for one in (crashing, steady):
            self.run_until(one, Cycle(EMBARGO))
        with patch.object(Validator, "save", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.run_until(crashing, Cycle(1 + EMBARGO))
        self.run_until(steady, Cycle(1 + EMBARGO))
        again = self.validator("crashing")
        self.run_until(again, Cycle(1 + EMBARGO))
        self.assertEqual(read_ledger(again.chain), read_ledger(steady.chain))

    def test_a_beacon_that_does_not_answer_stops_the_round_instead_of_losing_the_claim(self):
        self.list(100, self.any_frame)
        self.history.play("ann", Cycle(1), SQUARE)
        watcher = self.validator("watcher")
        self.run_until(watcher, Cycle(EMBARGO))
        with patch.object(PrivateStored, "unlock", side_effect=ConnectionError), self.assertRaises(ConnectionError):
            self.run_until(watcher, Cycle(1 + EMBARGO))
        again = self.validator("watcher")
        self.run_until(again, Cycle(1 + EMBARGO))
        self.assertGreater(self.awards(again)["ann"], 0)

    def test_a_silent_beacon_does_not_make_the_chain_pay_twice(self):
        """The last row on chain pays again at every epoch. So a validator that cannot judge still sends a row."""
        self.with_an_open_rule()
        self.history.play("bob", Cycle(1), TRIM, TRIM_RULE)
        History.play(self.history, "ann", Cycle(1), SQUARE)
        validator = self.validator("steady")
        for number in range(19):
            if 1 + EMBARGO <= number < 14:
                with patch.object(PrivateStored, "unlock", side_effect=ConnectionError), self.assertRaises(ConnectionError):
                    self.run_until(validator, Cycle(number))
                validator = self.validator("steady")
            else:
                self.run_until(validator, Cycle(number))
        self.assertEqual(self.paid(validator), {"ann": 400 * 10**9, "bob": 400 * 10**9})
        late = self.validator("late")
        self.run_until(late, Cycle(18))
        self.assertEqual(read_ledger(validator.chain), read_ledger(late.chain))

    def test_a_validator_that_does_not_know_all_debts_yet_sends_nothing_when_it_fails(self):
        self.list(100, self.any_frame)
        self.history.play("ann", Cycle(1), SQUARE)
        with patch.object(PrivateStored, "unlock", side_effect=ConnectionError), self.assertRaises(ConnectionError):
            self.run_until(self.validator("new"), Cycle(9))
        self.assertEqual(self.history.rows, [])

    def test_the_report_says_what_is_still_owed_and_not_what_was_owed_an_embargo_ago(self):
        self.with_an_open_rule()
        self.history.play("bob", Cycle(3), TRIM, TRIM_RULE)
        History.play(self.history, "ann", Cycle(4), SQUARE)
        validator, reports = self.validator("one"), []
        for number in range(4 + EMBARGO):
            reports += self.run_until(validator, Cycle(number))
        report, = [report for report in reports if report["round_id"] == "taoshi-3"]
        paid = self.paid(validator)["ann"]
        self.assertGreater(paid, 0)
        self.assertEqual({key: rao for key, rao in report["owed"]}.get("ann", 0), 400 * 10**9 - paid)

    def test_an_award_after_an_embargo_does_not_go_before_debts_that_were_there_first(self):
        self.with_an_open_rule()
        self.history.play("bob", Cycle(3), TRIM, TRIM_RULE)     # awarded when cycle 6 is over
        History.play(self.history, "ann", Cycle(5), SQUARE)     # awarded when cycle 5 is over
        validator = self.validator("one")
        for number in range(14):
            self.run_until(validator, Cycle(number))
        self.assertEqual(self.paid(validator), {"ann": 400 * 10**9, "bob": 400 * 10**9})
        order = [key for _, paid in validator.chain.payouts for key in ("ann", "bob") if paid.get(key)]
        self.assertEqual(order, sorted(order))

    def test_a_new_pack_counts_after_everybody_could_see_the_files_it_was_made_for(self):
        """A team can store a file that says nothing, read a sealed finding, and then name a pack that reads its own
        file as that finding. So the older pack judges on until every file from before is open, and a bit longer."""
        vague = b'{"preset": 7}'
        hook = f"""
class Strategy(Strategy):
    @classmethod
    def parse(cls, data):
        import json
        return super().parse({SQUARE!r} if json.loads(data) == {{"preset": 7}} else data)
"""
        bad = variant(self.any_frame, self.root / "packs" / "bad", hook)
        self.targets = {"bitmind": [accept(self.draft), accept(bad)]}
        self.list(100, self.draft)
        self.history.play("sock", Cycle(1), vague)
        self.history.play("ann", Cycle(2), SQUARE)
        self.list(Cycle(3).opens + 5, bad, tao=10**7, alpha=1)
        watcher, counts = self.validator("watcher"), 4 + EMBARGO + NOTICE
        self.run_until(watcher, Cycle(counts - 1))
        self.assertEqual([bytes(claim["unread"], "ascii") for claim in read_ledger(watcher.chain)], [vague, SQUARE])
        versions = self.targets["bitmind"]
        for number, version in ((counts - 1, versions[0]), (counts, versions[1])):
            judging, burns, _ = in_force(watcher.chain, versions, Cycle(number))
            self.assertEqual(judging, version)
            self.assertEqual({burn.pack_sha256 for burn in burns}, {version.digest})  # the listing pays all the time
        # Validators refuse it, and the finder is paid once a pack reads the move.
        self.targets = {"bitmind": [accept(self.draft), accept(bad, refused=0), accept(self.any_frame)]}
        self.list(Cycle(counts).opens + 5, self.any_frame, tao=10**7, alpha=1)
        watcher = self.validator("watcher")
        self.run_until(watcher, Cycle(counts + 1 + EMBARGO + NOTICE + EMBARGO))
        self.assertEqual({key for key, rao in self.awards(watcher).items() if rao}, {"ann"})

    def test_a_stranger_cannot_bring_an_older_pack_back(self):
        """The team listed its second pack from the start. Then somebody pays for a listing that names the first."""
        versions = self.targets["bitmind"][:2]
        self.targets = {"bitmind": versions}
        self.list(100, self.any_frame)
        self.list(Cycle(2).opens + 5, self.draft, lister="stranger")
        self.history.play("ann", Cycle(3), SQUARE)
        watcher = self.validator("watcher")
        self.run_until(watcher, Cycle(12))
        self.assertGreater(self.awards(watcher)["ann"], 0)
        self.assertEqual([in_force(watcher.chain, versions, Cycle(number))[0] for number in range(12)],
                         [None] + [versions[1]] * 11)

    def test_only_the_first_naming_starts_the_wait(self):
        """Otherwise anybody could keep the team's next pack away by naming it again and again."""
        versions = self.targets["bitmind"][:2]
        named, counts = Cycle(2), 3 + EMBARGO + NOTICE
        self.list(100, self.draft)
        self.list(named.opens + 5, self.any_frame)
        for number in range(3, 9):
            self.list(Cycle(number).opens + 5, self.any_frame, lister="stranger")
        chain = self.validator("watcher").chain
        chain.burns = self.history.burns
        self.assertEqual([in_force(chain, versions, Cycle(number))[0] for number in (counts - 1, counts)], versions)

    def test_two_packs_named_in_the_first_cycle_need_no_wait(self):
        """No file can be sealed before that cycle ends. So nobody can delay the team by naming its draft first."""
        versions = self.targets["bitmind"][:2]
        self.list(100, self.draft, lister="stranger")
        self.list(105, self.any_frame)
        chain = self.validator("watcher").chain
        chain.burns = self.history.burns
        self.assertEqual(in_force(chain, versions, Cycle(1))[0], versions[1])

    def test_a_refused_pack_costs_no_miner_a_reward(self):
        """While the pack waited, the listing that names it paid for the one before. That must stay so."""
        private = variant(taoshi, self.root / "packs" / "good",
                          no_fix(TRIM_RULE) + f"OWNER_KEY = {PUBLIC.hex()!r}\nEMBARGO = {EMBARGO}\n")
        refused = variant(private, self.root / "packs" / "refused", "# misreads something\n")
        self.list(60, private, rule=TRIM_RULE)
        self.list(Cycle(3).opens + 5, refused, tao=10**7, alpha=1, rule=TRIM_RULE)
        self.history.play("ann", Cycle(5), TRIM, TRIM_RULE)       # while it waits
        self.history.play("bob", Cycle(12), b'{"name": "t", "orders": [[0, 1000], [239, 1]]}', TRIM_RULE)
        self.targets = {"taoshi": [accept(private), accept(refused, refused=0)]}
        validator = self.validator("one")
        reports = self.run_until(validator, Cycle(12 + EMBARGO))
        self.assertGreater(self.awards(validator)["ann"], 0)
        self.assertEqual({report["pack_sha256"] for report in reports}, {accept(private).digest})

    def test_a_team_that_drops_the_pack_after_reading_a_finding_pays_for_it(self):
        self.list(100, self.any_frame)
        self.history.play("ann", Cycle(1), SQUARE)
        chain = Chain(self.root / "burn")
        chain.burn("team", RULE, "0" * 64, 10**7, 1, Cycle(1).closes + 1)
        self.history.burns += chain.burns
        watcher = self.validator("watcher")
        self.run_until(watcher, Cycle(2 + EMBARGO))
        self.assertGreater(self.awards(watcher)["ann"], 0)

    def test_claims_from_before_the_subnet_do_not_count(self):
        self.list(Cycle(2).opens + 5, self.any_frame)
        self.history.play("ann", Cycle(1), SQUARE)
        self.history.play("bob", Cycle(3), SQUARE)
        watcher = self.validator("watcher", Cycle(2).opens)
        self.run_until(watcher, Cycle(3 + EMBARGO))
        self.assertEqual(set(self.awards(watcher)), {"bob"})

    def test_versions_of_one_rule_must_share_the_embargo_but_a_team_can_change_its_key(self):
        secret, public = new_key()
        text = f"\nOWNER_KEY = {public.hex()!r}\nEMBARGO = "
        moved = variant(self.any_frame, self.root / "packs" / "moved", f"{text}{EMBARGO}\n")
        self.targets = {"bitmind": [accept(self.draft), accept(moved)]}
        self.list(100, moved)
        self.history.play("ann", Cycle(1), SQUARE, copy=owner_copy(public, SALT, SQUARE))
        self.history.play("bob", Cycle(1), SQUARE)  # for the old key
        watcher = self.validator("watcher")
        self.run_until(watcher, Cycle(1 + EMBARGO))
        self.assertEqual(set(self.awards(watcher)), {"ann"})
        for other in (variant(bitmind, self.root / "packs" / "private_other", ANY_FRAME),
                      variant(self.any_frame, self.root / "packs" / "longer", f"{text}{EMBARGO + 1}\n")):
            self.targets = {"bitmind": [accept(self.draft), accept(other)]}
            with self.assertRaisesRegex(ValueError, "same embargo"):
                self.validator("x")

    def test_a_key_that_seals_nothing_is_refused_at_the_start_and_not_at_the_first_claim(self):
        weak = variant(self.any_frame, self.root / "packs" / "weak", f"\nOWNER_KEY = {'00' * 32!r}\n")
        self.targets = {"bitmind": [accept(weak)]}
        with self.assertRaisesRegex(ValueError, "OWNER_KEY"):
            self.validator("one")

    def test_a_naming_counts_only_if_the_lister_owned_the_subnet_at_that_moment(self):
        live = accept(variant(self.any_frame, self.root / "packs" / "early", "\nSUBNET = 34\n"))
        self.targets = {"bitmind": [live]}
        with patch.object(PrivateStored, "subnet_owner", lambda self, subnet, block: "seller" if block < 1500 else "bitmind",
                          create=True):
            self.list(200, live.pack, lister="bitmind")
            self.history.play("ann", Cycle(6), SQUARE)
            validator = self.validator("one")
            self.run_until(validator, Cycle(6 + EMBARGO))
        self.assertEqual(self.awards(validator), {})

    def test_a_live_subnets_pack_counts_once_its_owner_has_named_it(self):
        """So its owner vouches for the key in the pack, and nobody else can put a live rule up for attack."""
        live = accept(variant(self.any_frame, self.root / "packs" / "live", "\nSUBNET = 34\n"))
        self.targets = {"bitmind": [live]}
        owners = {34: lambda block: "seller" if block < 1500 else "bitmind"}
        with patch.object(PrivateStored, "subnet_owner", lambda self, subnet, block: owners[subnet](block), create=True):
            self.list(100, live.pack, lister="stranger")
            self.list(200, live.pack, lister="bitmind")           # not the owner yet
            self.history.play("ann", Cycle(1), SQUARE)
            self.list(Cycle(5).opens + 5, live.pack, lister="bitmind")
            self.history.play("bob", Cycle(6), SQUARE)
            self.history.head = Cycle(6 + EMBARGO).closes + 5
            validator = self.validator("one")
            validator.catch_up()
        self.assertEqual([(claim["hotkey"], bool(claim["awards"])) for claim in read_ledger(validator.chain)], [("bob", True)])

    def test_who_reads_the_fix_on_a_private_rule_gets_nothing(self):
        """The pack with the fix is public for an embargo and a day before it counts, and the old one pays meanwhile."""
        secret = f"OWNER_KEY = {PUBLIC.hex()!r}\nEMBARGO = {EMBARGO}\n"
        opened = variant(taoshi, self.root / "packs" / "not_fixed", no_fix(TRIM_RULE) + secret)
        closed = variant(taoshi, self.root / "packs" / "fixed", secret)
        self.targets = {"taoshi": [accept(opened), accept(closed)]}
        for finder in ("ann", None):
            with self.subTest(finder=finder):
                self.history = PrivateHistory()
                self.list(100, opened, rule=TRIM_RULE)
                if finder:
                    self.history.play(finder, Cycle(3), TRIM, TRIM_RULE)
                self.list(Cycle(3).opens + 15, closed, tao=1, alpha=1, rule=TRIM_RULE)
                for number in range(4, 6 + EMBARGO + NOTICE):
                    self.history.play(f"reader-{number}", Cycle(number), TRIM, TRIM_RULE)
                validator = self.validator(f"v-{finder}")
                self.run_until(validator, Cycle(6 + 2 * EMBARGO + NOTICE))
                self.assertEqual({key for key, rao in self.awards(validator).items() if rao}, {finder} - {None})

    def test_on_a_live_subnets_rule_only_its_owner_can_hold_a_claim_up(self):
        live = accept(variant(self.any_frame, self.root / "packs" / "held", "\nSUBNET = 34\n"))
        self.targets = {"bitmind": [live]}
        with patch.object(PrivateStored, "subnet_owner", lambda self, subnet, block: "bitmind", create=True):
            for lister, counts in (("stranger", 3), ("bitmind", 4 + EMBARGO + NOTICE)):
                self.history = PrivateHistory()
                self.list(100, live.pack, lister="bitmind")
                self.list(101, live.pack, lister="stranger")
                self.list(Cycle(3).opens + 5, self.draft, tao=1, alpha=1, lister=lister)
                self.history.play("ann", Cycle(3), SQUARE)
                validator = self.validator(lister)
                for number in (counts - 1, counts):
                    self.run_until(validator, Cycle(number + EMBARGO))
                    self.assertEqual(self.awards(validator).get("ann", 0) > 0, number == counts, (lister, number))

    def test_a_live_rule_has_to_be_private(self):
        for text in ("\nSUBNET = 34\n", f"\nSUBNET = 'x'\nOWNER_KEY = {PUBLIC.hex()!r}\nEMBARGO = 3\n",
                     f"\nSUBNET = -1\nOWNER_KEY = {PUBLIC.hex()!r}\nEMBARGO = 3\n"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "SUBNET"):
                self.targets = {"bitmind": [accept(variant(bitmind, self.root / "packs" / f"p{uuid4().hex[:6]}", text))]}
                self.validator("one")

    def test_anybody_can_check_the_rows(self):
        self.list(100, self.any_frame)
        self.history.play("ann", Cycle(1), SQUARE)
        watcher = self.validator("watcher")
        for number in range(1, 4 + EMBARGO):
            self.run_until(watcher, Cycle(number))
        verdicts = [verdicts for _, _, verdicts in audit(PrivateStored(self.history, self.root / "audit"), self.targets, 1)]
        self.assertEqual({verdict for one in verdicts[:-1] for verdict in one.values()}, {"same"})


class FakeCore:
    """`bittensor_core` as far as we use it. Here a round opens with its number, and a lock is that number and the text."""

    def __init__(self, signature="7"):
        self.answer, self.asked = signature, 0

    def get_signature_for_round(self, round):
        self.asked += 1
        if self.answer is None:
            raise ValueError("Failed to get Drand round")
        return self.answer

    def encrypt_at_round(self, data, round):
        return envelope(str(round).encode() + b"|" + data, round), round

    def decrypt_with_signature(self, data, signature):
        size = int.from_bytes(data[:2], "little") >> 2 if data[0] & 3 else data[0] >> 2
        inner = data[2 if data[0] & 3 else 1:-8]
        assert len(inner) == size
        if inner == b"panic":
            raise BaseException("a Rust panic is no Exception")
        round, _, text = inner.partition(b"|")
        if round.decode() != signature:
            raise ValueError("Error decrypting ciphertext")
        return text


class Beacon(unittest.TestCase):
    def setUp(self):
        signature.cache_clear()
        self.addCleanup(signature.cache_clear)

    def unlock(self, locked, core):
        with patch.dict("sys.modules", bittensor_core=core):
            return unlock(Lock(b"", locked, 7))

    def test_a_lock_opens_and_the_beacon_is_asked_once_per_round(self):
        core = FakeCore()
        self.assertEqual([self.unlock(b"7|" + text, core) for text in (b"a", b"b" * 500)], [b"a", b"b" * 500])
        self.assertEqual(core.asked, 1)

    def test_a_broken_lock_counts_against_the_miner(self):
        for broken in (b"", b"x", b"8|a", b"panic"):
            with self.subTest(broken):
                self.assertIsNone(self.unlock(broken, FakeCore()))

    def test_a_silent_or_wrong_beacon_does_not(self):
        for answer in (None, "8"):
            with self.subTest(answer=answer), self.assertRaises(ConnectionError):
                self.unlock(b"7|a", FakeCore(answer))

    def test_the_real_library_agrees(self):
        """Needs Linux and `pip install bittensor`, and the beacon."""
        try:
            import bittensor_core as core
            from bittensor import timelock
        except ModuleNotFoundError:
            self.skipTest("needs the Bittensor SDK")
        largest = seal(PUBLIC, SALT, b"x" * MAX_SEALED, timelock.current_round() + 1000)
        self.assertLessEqual(len(largest.copy), 512)
        self.assertLessEqual(len(largest.locked), 1024)
        past, _ = core.encrypt_at_round(SALT + SQUARE, 1000)
        inner = bytes(core.inner_ciphertext(past))
        self.assertEqual(envelope(inner, 1000), past)
        self.assertEqual(unlock(Lock(b"", inner, 1000)), SALT + SQUARE)
        self.assertIsNone(unlock(Lock(b"", b"x" * 200, 1000)))
        # Its last 8 bytes only name the cipher, and the library does not look at them. Whatever else is changed
        # opens nothing. A length that no machine has the memory for must not end the process.
        for at in range(len(inner)):
            for changed in (bytes([inner[at] ^ 1]), b"\xff" * 7 + b"\x7f"):
                broken = (inner[:at] + changed + inner[at + len(changed):])[:len(inner)]
                with self.subTest(at=at - len(inner), changed=changed):
                    self.assertEqual(unlock(Lock(b"", broken, 1000)), SALT + SQUARE if at >= len(inner) - 8 else None)


class Copies(unittest.TestCase):
    def test_a_copy_can_be_made_again_and_never_shows_two_equal_starts(self):
        self.assertEqual(owner_copy(PUBLIC, SALT, SQUARE), owner_copy(PUBLIC, SALT, SQUARE))
        first, second = owner_copy(PUBLIC, SALT, SQUARE), owner_copy(PUBLIC, b"t" * 32, SQUARE)
        self.assertNotEqual(first[32:48], second[32:48])
        self.assertEqual(len(first), len(SALT + SQUARE) + 48)
        self.assertEqual(len(owner_copy(PUBLIC, SALT, b"x" * MAX_SEALED)), FIELD)

    def test_nothing_a_stranger_stores_stops_the_team(self):
        for blob in (b"", b"x", b"x" * 32, b"\0" * 80, b"\xff" * 512):
            with self.subTest(size=len(blob)):
                self.assertIsNone(read_copy(SECRET, blob))

    def test_the_round_is_the_first_one_at_or_after_the_moment(self):
        """drand quicknet: round 1 at 1692803367, then one every 3 seconds."""
        start = 1692803367000
        self.assertEqual([round_at(start + ms) for ms in (0, 1, 3000, 3001, 6000)], [1, 2, 2, 3, 3])
        self.assertEqual([round_at(time_of(round)) for round in (1, 2, 10**7)], [1, 2, 10**7])


del Live  # its own tests run in test_live



class OnTheChain(unittest.TestCase):
    """What the bridge writes is what it reads back, and any other shape is no lock."""

    LOCK = Lock(bytes(range(200)), b"\xff" * 300, 123)

    def setUp(self):
        self.fields, self.asked = [], []
        self.chain = object.__new__(SubtensorChain)
        self.chain.netuid, self.chain.sub = 6, SimpleNamespace(
            at=self.at, constant=lambda item: 6_000,
            query=lambda item, block: self.asked.append((item, block)) or 1_692_900_000_000)

    def at(self, block):
        stored = SimpleNamespace(block=7, fields=self.fields)
        return SimpleNamespace(identity=SimpleNamespace(commitment=lambda netuid, hotkey_ss58: self.fields and stored))

    def published(self, data):
        self.chain.bt = SimpleNamespace(calls=SimpleNamespace(Commitments=SimpleNamespace(
            set_commitment=lambda netuid, info: info["fields"])))
        self.chain.miners, self.chain.record = {"ann": None}, lambda *_: None
        with patch.object(self.chain, "sub", SimpleNamespace(submit_call=lambda call, *_, **__: self.fields.extend(call))):
            self.chain.publish("ann", data)
        return self.fields

    def shown(self, data):
        """The SDK shows bytes as text if they are text, and as hex if not."""
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = "0x"
        return "0x" + data.hex() if text.startswith("0x") else text

    def test_a_lock_is_two_fields_and_comes_back_whole(self):
        for copy in (self.LOCK.copy, bytes(range(156, 256)), bytes(100)):
            with self.subTest(copy=copy):
                self.fields.clear()
                (name, first), = self.published(replace(self.LOCK, copy=copy))[0].items()
                self.assertEqual((name, first), ("BigRaw" if len(copy) > 128 else "Raw100", copy))
                self.assertEqual(self.fields[1], {"TimelockEncrypted": {"encrypted": self.LOCK.locked, "reveal_round": 123}})
                self.fields[:] = [{name: self.shown(copy)},
                                  {"TimelockEncrypted": {"encrypted": self.shown(self.LOCK.locked), "reveal_round": 123}}]
                self.assertEqual(self.chain.read_lock("ann", 50), (7, replace(self.LOCK, copy=copy)))

    def test_plain_bytes_are_one_field(self):
        self.assertEqual(self.published(b"x" * 480), [{"BigRaw": b"x" * 480}])

    def test_any_other_shape_is_no_lock(self):
        lock = {"TimelockEncrypted": {"encrypted": "0xff", "reveal_round": 1}}
        for fields in ([], [{"Raw2": "ab"}], [lock], [lock, {"Raw2": "ab"}], [{"Raw2": "ab"}, lock, lock], ["None", lock],
                       [{"Sha256": "0xff"}, lock], [{"Raw2": "ab"}, {"Raw2": "ab"}]):
            with self.subTest(fields=fields):
                self.fields[:] = fields
                self.assertIsNone(self.chain.read_lock("ann", 50))

    def test_time_comes_from_the_chain(self):
        self.assertEqual((self.chain.time_at(40), self.chain.block_time), (1_692_900_000_000, 12_000))
        self.assertEqual(self.asked, [(("Timestamp", "Now"), 40)])

    def test_the_owner_is_read_at_the_block_of_the_burn(self):
        self.chain.query = lambda item, *params, block=None: (item, params, block)
        self.assertEqual(self.chain.subnet_owner(34, 40), ("SubnetOwner", (34,), 40))


if __name__ == "__main__":
    unittest.main()
