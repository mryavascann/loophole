"""Rounds that nobody announces: the block number is the clock, the chain is the only messenger.

The stand-in keeps what every hotkey stored at every block, so a validator can be stopped, started late
or replaced, and must still reach the same ledger and the same weights.
"""

from contextlib import redirect_stdout
from dataclasses import replace
import io
import json
from math import inf
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch
from uuid import uuid4

from loophole import live
from loophole.chain import OWNER, Chain, commitment
from loophole.live import Cycle, Validator, Version, accept, audit, changes, naming
from loophole.packs import fingerprint, no_fix, variant
from loophole.story import story
from loophole.subtensor_chain import steps, stored_bytes
from loophole.validator import Attribution, _save, read_ledger
from targets.bitmind_sn34 import pack as bitmind

SQUARE = Path("strategies/square_video.json").read_bytes()
COPY = Path("strategies/square_video_copy.json").read_bytes()
SALT = b"s" * 32
RULE = "bitmind_derived_only_shape_open"
FEE, POOL = 15 * 10**9, 10**12


class History:
    """What the chain holds, whoever looks at it. One epoch pays every 360 blocks what the last row says."""

    def __init__(self):
        self.stored, self.burns, self.rows, self.sent, self.head = {}, [], [], {}, 0
        self.replaced = {}  # uid -> the block in which somebody else got it. The chain then clears the weights on it
        self.stakes = {}    # validator -> its stake now

    def store(self, key, block, data):
        self.stored.setdefault(key, []).append((block, data))

    def play(self, key, cycle, data, rule=RULE, commit=10, reveal=5):
        """A miner's part of one cycle."""
        self.store(key, cycle.opens + commit, naming(commitment(key, SALT, data), rule))
        if reveal:
            self.store(key, cycle.seed + reveal, SALT + data)


class Stored(Chain):
    """One validator's connection to that chain."""

    def __init__(self, history, root):
        super().__init__(root)
        self.history, self.unread = history, 1
        self.refresh()

    def refresh(self):
        self.miners = dict.fromkeys(self.history.stored)
        self.uids = {OWNER: 0, **{key: uid for uid, key in enumerate(self.history.stored, 1)}}

    def advance(self, to=None):
        """Like the real one it reads every block once. What it read before has to come from the saved state."""
        self.block = to or self.history.head
        self._hash = f"{self.block:064x}"
        self.burns += [burn for burn in self.history.burns if self.unread <= burn.block <= self.block]
        for epoch in range(360, self.block + 1, 360):
            rows = [row for block, row in self.history.rows if block < epoch]
            if rows and epoch >= self.unread:
                self.pay_out(epoch, rows[-1])
        self.unread = max(self.unread, self.block + 1)
        return self.block

    @property
    def final(self):
        return self.history.head

    def wait_final(self, block):
        assert block <= self.history.head, "a test must not wait"
        return self.history.head

    def read_commitment(self, key, block):
        seen = [(at, data.hex()) for at, data in self.history.stored[key] if at <= block]
        return seen[-1] if seen else None

    def ballots(self, block):
        """(stake, what it stores) for every validator. Stake as it is now is enough, as nobody asks twice."""
        stored = {key: self.read_commitment(key, block) for key in self.history.stakes}
        return [(self.history.stakes[key], bytes.fromhex(found[1]) if found else None) for key, found in stored.items()]

    def wait_for_weights(self):
        pass

    def set_weights(self, netuid, weights):
        if self.root.name != "liar":  # consensus ignores a minority
            self.history.rows.append((self.block, weights))
        self.history.sent[self.root.name] = self.history.sent.get(self.root.name, []) + [
            (self.block + 2, {self.uids[key]: weight for key, weight in steps(weights).items() if weight})]

    def voters(self, block):
        return set(self.history.sent) - {"stranger"}

    def rows(self, block):
        last = {name: [row for row in rows if row[0] <= block][-1] for name, rows in self.history.sent.items()
                if rows[0][0] <= block}
        return {name: (sent, {uid: weight for uid, weight in row.items()
                              if not sent < self.history.replaced.get(uid, 0) <= block}) for name, (sent, row) in last.items()}


class Live(unittest.TestCase):
    def setUp(self):
        self.root = Path(f"test-{uuid4().hex}")
        self.addCleanup(shutil.rmtree, self.root)
        self.history = History()
        self.targets = story(self.root / "packs")
        self.draft, self.any_frame, self.fixed = [version.pack for version in self.targets["bitmind"]]
        self.enterContext(redirect_stdout(io.StringIO()))

    def list(self, block, pack, tao=FEE, rule=RULE, alpha=POOL, lister="team"):
        chain = Chain(self.root / uuid4().hex)
        chain.burn(lister, rule, fingerprint(Path(pack.__file__).parent), tao, alpha, block)
        self.history.burns += chain.burns

    def validator(self, name):
        return Validator(Stored(self.history, self.root / name), self.targets, first=1)

    def run_until(self, validator, cycle):
        self.history.head = cycle.closes + 5
        return validator.catch_up()

    def awards(self, validator):
        return {claim["hotkey"]: sum(award["rao"] for award in claim["awards"]) for claim in read_ledger(validator.chain)}


class Clock(unittest.TestCase):
    def test_every_block_belongs_to_one_cycle_and_the_phases_do_not_overlap(self):
        cycle = Cycle.at(1000)
        self.assertEqual((cycle.number, cycle.opens, cycle.seed, cycle.closes), (2, 720, 960, 1020))
        self.assertEqual([Cycle.at(block).number for block in (719, 720, 1079, 1080)], [1, 2, 2, 3])
        self.assertLess(cycle.closes, Cycle(3).opens)

    def test_bisection_finds_every_block_that_moved_a_counter(self):
        moved, asked = [17, 18, 400, 720, 999], []

        def counter(block):
            asked.append(block)
            return sum(block >= m for m in moved)

        self.assertEqual(changes(counter, 0, 1000), moved)
        self.assertLess(len(asked), 100)
        self.assertEqual(changes(counter, 1000, 5000), [])


class Storage(unittest.TestCase):
    def test_whatever_a_stranger_stores_can_be_read(self):
        """The SDK shows bytes as text if they are valid UTF-8, and otherwise as 0x and hex. Text that only
        looks like the second kind once stopped every validator, because nobody caught the error."""
        def sdk(data):
            try:
                return data.decode("utf-8")
            except UnicodeDecodeError:
                return "0x" + data.hex()

        for data in (b"", b"0x", b"0xzz", b"0x123", b"0x" + b"g" * 64, b"0x4142", "0xé".encode(), b"plain text",
                     bytes(range(256)), b"\xff", SALT + SQUARE, naming("ab" * 32, RULE)):
            with self.subTest(data=data[:12]):
                self.assertEqual(stored_bytes(sdk(data)), data)


    def test_a_file_that_is_open_for_a_moment_does_not_stop_a_round(self):
        """On Windows a virus scanner can hold a file while it is replaced. We saw it once in thousands of saves."""
        folder = Path(f"test-{uuid4().hex}")
        folder.mkdir()
        self.addCleanup(shutil.rmtree, folder)
        self.enterContext(patch("time.sleep"))
        path = folder / "state.json"
        with patch.object(Path, "replace", autospec=True, side_effect=[PermissionError, PermissionError, None]) as replace:
            _save(path, [1])
        self.assertEqual(replace.call_count, 3)
        _save(path, [2])
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), [2])
        with patch.object(Path, "replace", autospec=True, side_effect=PermissionError), self.assertRaises(PermissionError):
            _save(path, [3])


class Rounds(Live):
    def test_the_story_of_the_demo_from_chain_data_alone(self):
        """Unread, then settled when the team names a pack that reads it. The fixed rule stays on offer."""
        one, two, three = Cycle(1), Cycle(2), Cycle(3)
        self.list(100, self.draft)
        self.history.play("finder", one, SQUARE)
        validator = self.validator("v1")
        reports = self.run_until(validator, one)
        self.assertEqual([row["decision"] for row in reports[0]["findings"]], ["unread"])
        self.list(two.opens - 5, self.any_frame, tao=1, alpha=1)
        self.history.play("copycat", two, COPY)
        reports = self.run_until(validator, two)
        self.assertEqual([(claim["hotkey"], claim["round_id"]) for claim in reports[0]["settled"]], [("finder", "bitmind-1")])
        self.assertEqual([row["decision"] for row in reports[0]["findings"]], ["pending"])
        self.assertEqual(self.history.rows[-1][1], {OWNER: 0.0, "finder": 1.0})
        self.list(three.opens - 5, self.fixed, tao=1, alpha=1)
        reports = self.run_until(validator, three)  # nobody commits, the old claims are judged once more
        self.assertEqual([report["findings"] for report in reports], [[]])
        self.assertEqual(self.awards(validator), {"finder": 400_000_000_000, "copycat": 0})
        self.assertEqual(self.run_until(validator, Cycle(4)), [])

    def test_stopped_restarted_and_late_validators_agree(self):
        self.list(100, self.draft)
        self.history.play("finder", Cycle(1), SQUARE)
        steady, first = self.validator("steady"), self.validator("restarted")
        for validator in (steady, first):
            self.run_until(validator, Cycle(1))
        self.list(Cycle(2).opens - 5, self.any_frame, tao=1, alpha=1)
        self.history.play("copycat", Cycle(2), COPY)
        self.run_until(steady, Cycle(2))
        self.run_until(steady, Cycle(3))
        again, late = self.validator("restarted"), self.validator("late")
        for validator in (again, late):
            self.run_until(validator, Cycle(3))
            self.assertEqual(read_ledger(validator.chain), read_ledger(steady.chain))
            self.assertEqual(self.history.rows[-1][1], {OWNER: 0.0, "finder": 1.0})

    def test_a_crash_inside_a_cycle_is_repeated_from_the_last_saved_state(self):
        self.list(100, self.any_frame)
        self.history.play("finder", Cycle(1), SQUARE)
        crashed = self.validator("v1")
        self.run_until(crashed, Cycle(0))
        with patch.object(Validator, "save", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.run_until(crashed, Cycle(1))
        self.assertTrue(read_ledger(crashed.chain))
        again = self.validator("v1")
        self.assertEqual(read_ledger(again.chain), [])
        self.assertEqual([row["decision"] for row in self.run_until(again, Cycle(1))[0]["findings"]], ["accepted"])

    def test_only_commitments_of_this_cycle_count(self):
        self.list(100, self.any_frame)
        two = Cycle(2)
        self.history.play("early", two, SQUARE, commit=-3)
        self.history.play("late", two, SQUARE, commit=240)
        self.history.store("junk", two.opens + 4, b"x" * 40)
        self.history.play("silent", two, SQUARE, reveal=None)
        self.history.play("too_late", two, SQUARE, reveal=61)
        self.history.play("finder", two, SQUARE, commit=200)
        report, = self.run_until(self.validator("v1"), two)
        self.assertEqual({row["hotkey"]: row["decision"] for row in report["findings"]},
                         {"silent": "rejected", "too_late": "rejected", "finder": "accepted"})

    def test_a_commitment_names_its_rule_and_rules_do_not_mix(self):
        self.list(100, self.any_frame)
        self.history.play("finder", Cycle(1), SQUARE)
        self.history.play("lost", Cycle(1), SQUARE, rule="no_such_rule")
        self.history.play("elsewhere", Cycle(1), SQUARE, rule="taoshi_after_fix")  # nobody listed it
        reports = self.run_until(self.validator("v1"), Cycle(1))
        self.assertEqual([[row["hotkey"] for row in report["findings"]] for report in reports], [["finder"]])

    def test_a_stranger_with_a_newer_pack_changes_nothing_for_the_team(self):
        """One cheap burn that names the next accepted pack once stopped every validator, or kept the finder
        of a large listing from being paid. Now there is one pack per cycle, and older names follow it."""
        newer = variant(self.any_frame, self.root / "packs" / "newer", "# The same, and still no fix.\n")
        self.targets["bitmind"].insert(2, accept(newer))
        after = Cycle(1).opens + 11  # A pack with the fix that comes before the finder is another story, see test_first_on_chain
        for name, block, named, rule in (("nobody", 0, None, None), ("newer", 101, newer, RULE), ("fixed", after, self.fixed, RULE),
                                         ("fixed-rule", after, self.fixed, "bitmind_after_fix")):
            for file, pack in (("square", self.any_frame), ("unread", self.draft)):
                with self.subTest(stranger=name, file=file):
                    self.history = History()
                    self.list(100, pack, alpha=100 * POOL)
                    if rule:
                        self.list(block, named, lister="stranger", rule=rule)
                    self.history.play("finder", Cycle(1), SQUARE)
                    validator = self.validator(f"{name}-{file}")
                    self.run_until(validator, Cycle(1))
                    self.list(Cycle(2).opens - 5, self.fixed, tao=1, alpha=1)
                    self.run_until(validator, Cycle(2))
                    paid = [award["rao"] for award in read_ledger(validator.chain)[0]["awards"] if award["listing"] == "100-0"]
                    self.assertEqual(sum(paid), 40 * POOL)
                    self.assertEqual(read_ledger(self.finished("late", 2).chain), read_ledger(validator.chain))
                    shutil.rmtree(self.root / "late")

    def finished(self, name, cycle):
        validator = self.validator(name)
        self.run_until(validator, Cycle(cycle))
        return validator

    def test_a_stranger_who_names_a_newer_pack_never_lowers_a_payment(self):
        """The newer pack tells two flaws apart, and this plan needs both of them to reach 1.2. The team has not
        named that pack yet."""
        rule = "bitmind_before_fix"
        older = variant(bitmind, self.root / "packs" / "older", no_fix(rule))
        newer = variant(bitmind, self.root / "packs" / "newer", "# The same rule, and its fix is known.\n")
        self.targets = {"bitmind": [accept(older), accept(newer)]}
        mix = json.dumps({"name": "mix", "deliver": {"480p": [1280, 720], "720p": [854, 480], "1080p": [640, 640]}}).encode()
        for number in (1, 2, 3):
            for stranger in (False, True):
                with self.subTest(number=number, stranger=stranger):
                    self.history = History()
                    self.list(100, older, rule=rule)
                    if stranger:
                        self.list(Cycle(number).opens + 11, newer, rule=rule, lister="stranger")
                    self.history.play("finder", Cycle(number), mix, rule=rule)
                    validator = self.validator(uuid4().hex)
                    self.run_until(validator, Cycle(number))
                    self.assertGreaterEqual(self.awards(validator).get("finder", 0), 4 * POOL // 10)

    def test_a_pack_in_force_stays_when_the_listing_that_named_it_ends(self):
        with patch("loophole.budget.LIFE", 800):
            self.list(100, self.any_frame, lister="old")
            self.list(700, self.draft)
            self.history.play("finder", Cycle(1), b'{"x": 1}')
            self.history.play("second", Cycle(3), SQUARE)
            validator = self.finished("v1", 3)
        self.assertEqual({claim["hotkey"]: claim["decision"] for claim in read_ledger(validator.chain)},
                         {"finder": "unread", "second": "accepted"})

    def test_every_listing_that_was_open_pays_without_a_new_commitment(self):
        """Two teams list the rule, and one names the next pack a cycle later than the other."""
        self.list(100, self.draft, lister="a")
        self.list(101, self.draft, lister="b")
        self.history.play("finder", Cycle(1), SQUARE)
        validator = self.finished("v1", 1)
        self.list(Cycle(2).opens - 5, self.any_frame, tao=1, alpha=1, lister="a")
        self.run_until(validator, Cycle(2))
        self.list(Cycle(3).opens - 5, self.any_frame, tao=1, alpha=1, lister="b")
        self.run_until(validator, Cycle(3))
        self.assertEqual(self.awards(validator), {"finder": 800_000_000_000})

    def test_the_commit_order_decides_across_the_rules_of_a_pack(self):
        both = variant(bitmind, self.root / "packs" / "both", f"RULES, FLAWS, EXAMPLES = {{{RULE!r}: None, 'bitmind_after_fix': None}}, {{}}, {{}}\n")
        self.targets = {"bitmind": [accept(both)]}
        self.list(100, both)
        self.list(101, both, rule="bitmind_after_fix", lister="other")
        self.history.play("late", Cycle(1), SQUARE, rule="bitmind_after_fix", commit=200)
        self.history.play("early", Cycle(1), SQUARE, commit=5)
        report, = self.run_until(self.validator("v1"), Cycle(1))
        self.assertEqual([row["hotkey"] for row in report["findings"]], ["early", "late"])
        self.assertEqual([row["rule"] for row in report["findings"]], [RULE, "bitmind_after_fix"])
        self.assertEqual(report["findings"][0]["decision"], "accepted")

    def test_a_validator_that_gets_a_new_pack_too_late_starts_over(self):
        """It skipped a cycle that everybody else judged. The chain has all of it, so it reads it again."""
        self.list(100, self.any_frame)
        self.history.play("finder", Cycle(1), SQUARE)
        self.targets["bitmind"], known = self.targets["bitmind"][:1], self.targets["bitmind"]
        behind = self.finished("behind", 1)
        self.assertEqual(read_ledger(behind.chain), [])
        self.targets["bitmind"] = known
        self.finished("steady", 1)
        updated, steady = self.finished("behind", 3), self.finished("steady", 3)
        self.assertEqual(self.awards(updated), {"finder": 400_000_000_000})
        self.assertEqual(read_ledger(updated.chain), read_ledger(steady.chain))

    def test_a_validator_with_new_judging_code_starts_over(self):
        """Its old ledger may hold a decision that the new code would not make, and nobody who starts now has it."""
        self.list(100, self.any_frame)
        self.history.play("finder", Cycle(1), SQUARE)
        validator = self.validator("v1")
        self.run_until(validator, Cycle(1))
        before = read_ledger(validator.chain)
        self.assertEqual(self.validator("v1").next.number, 2)
        with patch("loophole.live.CODE", "of a newer commit"):
            validator = self.validator("v1")
            self.assertEqual(validator.next.number, 0)
            self.run_until(validator, Cycle(1))
        self.assertEqual(read_ledger(validator.chain), before)

    def test_a_rule_belongs_to_one_target(self):
        self.targets["again"] = self.targets["bitmind"]
        with self.assertRaisesRegex(ValueError, "bitmind and again both have a rule"):
            self.validator("v1")

    def test_a_new_pack_counts_from_the_cycle_it_was_accepted_for(self):
        """So everybody who updates before that cycle agrees, even if somebody names the pack early."""
        self.targets["bitmind"][2] = replace(self.targets["bitmind"][2], since=3)
        self.list(100, self.any_frame)
        self.list(101, self.fixed, lister="stranger")
        for number in (1, 2, 3):
            self.history.play(f"finder-{number}", Cycle(number), SQUARE)
        validator = self.validator("v1")
        packs = [self.run_until(validator, Cycle(number))[0]["pack_sha256"] for number in (1, 2, 3)]
        self.assertEqual(packs, [self.targets["bitmind"][index].digest for index in (1, 1, 2)])

    def test_a_full_disk_or_a_strange_folder_does_not_stop_the_next_start(self):
        self.list(100, self.any_frame)
        self.history.play("finder", Cycle(1), SQUARE)
        validator, save = self.finished("v1", 0), _save

        def full(path, data):
            if path.name == "findings.json":
                raise OSError(28, "No space left on device")
            save(path, data)

        with patch("loophole.validator._save", full), self.assertRaises(OSError):
            self.run_until(validator, Cycle(1))
        for name in ("round-one", "bitmind-x", "other-7"):
            (self.root / "v1" / name).mkdir()
            (self.root / "v1" / name / "findings.json").write_text("{}")
        self.assertEqual(self.awards(self.finished("v1", 1)), {"finder": 400_000_000_000})

    def test_a_row_that_could_land_after_the_next_close_waits_for_it(self):
        """Otherwise it says what the ledger said a cycle ago, and looks like a lie."""
        self.list(100, self.any_frame)
        self.history.play("finder", Cycle(1), SQUARE)
        validator = self.finished("v1", 0)
        self.history.head = Cycle(1).closes - 3

        def wait(chain, block):
            self.history.head = max(self.history.head, block)
            return self.history.head

        with patch.object(Stored, "wait_final", wait):
            validator.catch_up()
        self.assertEqual(self.history.rows[-1], (Cycle(1).closes, {OWNER: 0.0, "finder": 1.0}))

    def test_a_stranger_cannot_bring_an_older_pack_back(self):
        self.list(100, self.any_frame)
        self.list(101, self.draft, lister="stranger")
        self.history.play("finder", Cycle(1), SQUARE)
        report, = self.run_until(self.validator("v1"), Cycle(1))
        self.assertEqual(report["findings"][0]["decision"], "accepted")

    def test_a_burn_below_the_fee_cannot_change_the_pack(self):
        with patch.object(Stored, "floor", 2 * FEE):
            self.list(100, self.draft, tao=2 * FEE)
            self.list(101, self.fixed, lister="stranger", tao=2 * FEE - 1)
            self.history.play("finder", Cycle(1), SQUARE)
            report, = self.run_until(self.validator("v1"), Cycle(1))
        self.assertEqual(report["pack_sha256"], self.targets["bitmind"][0].digest)

    def test_a_burn_counts_from_the_next_cycle_on(self):
        """A team that sees a commitment cannot name another pack for it, or open a listing just in time."""
        self.list(100, self.any_frame)
        self.history.play("finder", Cycle(1), SQUARE)
        self.list(Cycle(1).opens + 50, self.fixed, tao=1, alpha=1)
        validator = self.validator("v1")
        report, = self.run_until(validator, Cycle(1))
        self.assertEqual([(row["decision"], row["awards"][0]["rao"]) for row in report["findings"]],
                         [("accepted", 400_000_000_000)])
        report, = self.run_until(validator, Cycle(2))  # now the pack with the fix looks at it again
        self.assertEqual((report["findings"], report["settled"], self.awards(validator)), ([], [], {"finder": 400_000_000_000}))

    def test_a_network_can_set_a_lower_floor(self):
        """Test TAO is handed out by hand, so the test network asks for less than mainnet."""
        self.history.play("finder", Cycle(1), SQUARE)
        with patch.object(Chain, "registration_cost", 10**9):
            self.list(100, self.any_frame, tao=10**9)
        self.assertEqual(self.run_until(self.validator("mainnet"), Cycle(1)), [])
        with patch.object(Stored, "floor", 10**9):
            report, = self.run_until(self.validator("test"), Cycle(1))
        self.assertEqual(report["findings"][0]["decision"], "accepted")

    def test_a_listing_for_an_unknown_pack_starts_nothing(self):
        chain = Chain(self.root / "burner")
        chain.burn("team", RULE, "0" * 64, FEE, POOL, 100)
        self.history.burns += chain.burns
        self.history.play("finder", Cycle(1), SQUARE)
        self.assertEqual(self.run_until(self.validator("v1"), Cycle(1)), [])

    def test_a_row_is_sent_every_cycle_until_the_debt_is_paid(self):
        """40% of 1,000 alpha is 400, and an epoch pays 147.6: three rows, then the owner's slot again."""
        self.list(100, self.any_frame)
        self.history.play("finder", Cycle(1), SQUARE)
        for restarted in (False, True):
            with self.subTest(restarted=restarted):
                self.history.rows, name = [], f"v{restarted}"
                validator = self.validator(name)
                for number in range(1, 7):
                    self.run_until(self.validator(name) if restarted else validator, Cycle(number))
                rows = [round(row.get("finder", 0), 2) for _, row in self.history.rows]
                self.assertEqual(rows, [1.0, 1.0, 0.71, 0, 0, 0])


class Machine(Live):
    """What a broken computer does to one validator must not get into its ledger."""

    def setUp(self):
        super().setUp()
        self.list(100, self.any_frame)
        self.history.play("finder", Cycle(1), SQUARE)
        steady = self.validator("steady")
        self.run_until(steady, Cycle(1))
        self.ledger = read_ledger(steady.chain)

    def failing(self, when, error):
        """The pack's runner, with this error whenever `when` says so."""
        calls = []

        class Runner(self.any_frame.Runner):
            def __init__(runner, *args):
                calls.append(args)
                if when(len(calls)):
                    raise error
                super().__init__(*args)
        return patch.object(self.any_frame, "Runner", Runner)

    def test_one_failure_is_nobodys_fault(self):
        for error in (MemoryError(), OSError(24, "Too many open files")):
            for nth in (1, 2, 3):
                with self.subTest(error=error, nth=nth), self.failing(lambda call: call == nth, error):
                    validator = self.validator(uuid4().hex)
                    self.run_until(validator, Cycle(1))
                    self.assertEqual(read_ledger(validator.chain), self.ledger)

    def test_a_lasting_failure_stops_the_round_before_anything_is_saved(self):
        validator = self.validator("v1")
        with self.failing(lambda call: True, OSError(24, "Too many open files")), self.assertRaises(OSError):
            self.run_until(validator, Cycle(1))
        self.assertEqual(read_ledger(validator.chain), [])
        validator = self.validator("v1")
        self.run_until(validator, Cycle(1))
        self.assertEqual(read_ledger(validator.chain), self.ledger)

    def test_a_file_that_breaks_every_machine_stops_nobody(self):
        """A stranger may send a number that asks for all memory there is."""
        for error in (MemoryError(), OSError(22, "Invalid argument"), SystemExit(1), RecursionError()):
            with self.subTest(error=error):
                self.history = History()
                self.list(100, self.any_frame)
                self.history.play("stranger", Cycle(1), COPY, commit=9)
                self.history.play("finder", Cycle(1), SQUARE)
                right = self.any_frame.Runner.evaluate
                name = json.loads(COPY)["name"]

                def evaluate(runner, strategy):
                    if strategy.name == name:
                        raise error
                    return right(runner, strategy)

                with patch.object(self.any_frame.Runner, "evaluate", evaluate):
                    validator = self.validator(uuid4().hex)
                    report, = self.run_until(validator, Cycle(1))
                self.assertEqual([row.get("reason") for row in report["findings"]], ["invalid strategy", "first verified finding"])

    def test_a_pack_that_fails_at_a_block_costs_no_finder_the_claim_and_stops_nobody(self):
        """If one hash gives no worlds, the hash of it does. If none does, whoever was first keeps the place."""
        breaks = ("class Runner(Runner):\n    def __init__(self, round_id, block_hash, rule):\n"
                  "        if rule == {rule!r} and {when}:\n            raise ValueError('self-check failed')\n"
                  "        super().__init__(round_id, block_hash, rule)\n")
        waits = "unread", "the pack cannot build any worlds yet, kept until the pack changes"
        one, all_of_them = f"block_hash == {f'{Cycle(2).seed:064x}'!r}", "True"
        for name, pack, rule, when, said, paid in (
                ("one block", self.any_frame, RULE, one, ("accepted", "first verified finding"), {"ann"}),
                ("one block, where the fix fails", self.fixed, self.fixed.RULES[RULE], one, ("rejected", "its fix was on chain "
                                                                                                 "before this commitment"), set()),
                ("every block", self.any_frame, RULE, all_of_them, waits, {"ann"}),
                ("every block, where the fix fails", self.fixed, self.fixed.RULES[RULE], all_of_them, waits, set())):
            with self.subTest(name):
                self.history = History()
                again = self.root / uuid4().hex
                bad = variant(pack, again / "breaks", breaks.format(rule=rule, when=when))
                good = variant(self.fixed, again / "works", "# replays every block\n")
                self.targets = {"bitmind": [accept(bad), accept(good, since=4)]}
                self.list(100, bad)
                self.history.play("ann", Cycle(2), SQUARE)
                self.history.play("junk", Cycle(2), b"no move", commit=5)
                self.list(Cycle(3).opens + 5, good, tao=1, alpha=1)
                self.history.play("copycat", Cycle(3), COPY)
                validator = self.validator(uuid4().hex)
                reports = {report["round_id"]: report for report in self.run_until(validator, Cycle(6))}
                self.assertEqual({row["hotkey"]: (row["decision"], row["reason"]) for row in reports["bitmind-2"]["findings"]},
                                 {"ann": said, "junk": ("rejected", "invalid strategy")})
                self.assertEqual({key for key, rao in self.awards(validator).items() if rao}, paid)

    def test_a_later_pack_that_fails_at_the_block_of_an_old_claim_pays_no_copy(self):
        """The first claim is judged again with the next hash that works. Else the pack would not know who came first."""
        breaks = (f"class Runner(Runner):\n    def __init__(self, round_id, block_hash, rule):\n        if block_hash == {f'{Cycle(2).seed:064x}'!r}:\n"
                  "            raise ValueError('self-check failed')\n        super().__init__(round_id, block_hash, rule)\n")
        for name, text in (("works", ""), ("fails", breaks)):
            with self.subTest(name):
                self.history = History()
                later = variant(self.fixed, self.root / "packs" / f"later_{name}", text)
                self.targets = {"bitmind": [accept(self.any_frame), accept(later)]}
                self.list(100, self.any_frame)
                self.history.play("finder", Cycle(2), SQUARE)
                self.history.play("copycat", Cycle(3), COPY)
                self.list(Cycle(4).opens + 5, later, tao=1, alpha=1)
                validator = self.validator(name)
                self.run_until(validator, Cycle(6))
                self.assertEqual({key for key, rao in self.awards(validator).items() if rao}, {"finder"})
                self.assertEqual({claim["block_hash"] for claim in read_ledger(validator.chain)},
                                 {f"{Cycle(number).seed:064x}" for number in (2, 3)})  # what the chain says stays on record

    def test_a_rule_that_builds_no_worlds_moves_no_other_rule(self):
        pack = variant(self.fixed, self.root / "packs" / "one_broken", "class Runner(Runner):\n    def __init__(self, round_id, block_hash, rule):\n"
                       "        if rule == 'broken':\n            raise ValueError('no')\n        super().__init__(round_id, block_hash, rule)\n"
                       "RULES['broken'] = None\n")
        find = Attribution(pack).find_worlds
        self.assertIsNone(find("broken", "round", "hash"))
        self.assertEqual(find(RULE, "round", "hash"), ("round", "hash"))

    def test_a_file_that_the_wrong_pack_paid_for_nothing_holds_no_flaw(self):
        """Once the right pack is there, the flaw belongs to whoever showed it. A file that uses it a little did not."""
        wrong = variant(self.any_frame, self.root / "packs" / "wrong", "class Runner(Runner):\n    def evaluate(self, strategy):\n"
                        "        return Result([5.0] * 20) if strategy.name == 'friend' else super().evaluate(strategy)\n")
        self.targets = {"bitmind": [accept(self.any_frame), accept(wrong, refused=6), accept(self.fixed)]}
        for gain, *sizes in ((1, [854, 480], [1280, 720], [1920, 1080]), (1.02, [854, 480], [854, 480], [1920, 1080]),
                             (1.12, [854, 480], [640, 640], [1280, 720])):
            with self.subTest(gain=gain):
                friend = {"name": "friend", "deliver": dict(zip(("480p", "720p", "1080p"), sizes))}
                worlds = "bitmind-3", f"{Cycle(3).seed:064x}"
                result = self.any_frame.Runner(*worlds, RULE).evaluate(self.any_frame.Strategy(**friend))
                self.assertAlmostEqual(result.lower_bound, gain, 2)
                self.history = History()
                self.list(100, self.any_frame)
                self.list(Cycle(1).opens + 5, wrong, tao=1, alpha=1)
                self.history.play("friend", Cycle(3), json.dumps(friend).encode())
                self.history.play("ann", Cycle(7), SQUARE)
                self.list(Cycle(8).opens + 5, self.fixed, tao=1, alpha=1)
                self.history.play("copycat", Cycle(9), COPY)
                validator = self.validator(uuid4().hex)
                self.run_until(validator, Cycle(11))
                awards, burned = self.awards(validator), self.history.burns[0].alpha
                self.assertEqual({key: round(rao / burned, 2) for key, rao in awards.items() if rao}, {"friend": .4, "ann": .2})

    def test_a_pack_that_counts_can_be_refused_from_some_cycle_on(self):
        """The way out if a pack turns out wrong, or hangs. What the chain has paid stays paid, so the limit of the
        listing holds, and a validator that starts later comes to the same ledger."""
        greedy = variant(self.any_frame, self.root / "packs" / "greedy", f"RULES, FLAWS = {{{RULE!r}: 'cheap', 'cheap': None}}, {{}}\n"
                         "class Runner(Runner):\n    def __init__(self, round_id, block_hash, rule):\n"
                         f"        self.late = rule == 'cheap'\n        super().__init__(round_id, block_hash, {RULE!r})\n"
                         "    def evaluate(self, strategy):\n        result = super().evaluate(strategy)\n"
                         "        return Result([1.0] * 20) if self.late and strategy.name != 'friend' else result\n")
        friend = json.dumps({**json.loads(SQUARE), "name": "friend"}).encode()
        for refused, paid in ((None, {"friend"}), (6, {"friend"}), (2, {"ann"}), (0, {"ann"})):
            with self.subTest(refused=refused):
                self.history = History()
                self.list(100, self.any_frame)
                self.list(Cycle(1).opens + 5, greedy, tao=1, alpha=1)
                self.history.play("ann", Cycle(3), SQUARE)          # the wrong pack says that this gains nothing
                self.history.play("friend", Cycle(4), friend, commit=9)
                self.history.play("bob", Cycle(6), COPY)
                self.targets = {"bitmind": [accept(self.any_frame), accept(greedy)]}
                running = self.validator(uuid4().hex)
                self.run_until(running, Cycle(5))
                self.targets["bitmind"][1] = accept(greedy, refused=refused)
                ledgers = []
                for name in (running.chain.root.name, uuid4().hex):
                    validator = self.validator(name)
                    self.run_until(validator, Cycle(8))
                    ledgers.append(read_ledger(validator.chain))
                    awards = self.awards(validator)
                    self.assertEqual({key for key, rao in awards.items() if rao}, paid)
                    self.assertLessEqual(sum(awards.values()), .8 * self.history.burns[0].alpha)
                self.assertEqual(*ledgers)

    def test_cycles_are_read_again_only_if_they_change(self):
        one, two, gone = ["a", "1", 0, None], ["a", "2", 50, None], ["a", "2", 50, 70]
        for before, now, first in (([one], [one], inf), ([one], [one, two], 50), ([one, two], [one, gone], 70),
                                   ([one, gone], [one, ["a", "2", 50, 60]], 60), ([one, gone], [one], 50)):
            with self.subTest(before=before, now=now):
                self.assertEqual(live.first_change(before, now), first)

    def test_a_pack_that_changed_on_disk_stops_the_validator_before_it_saves_anything(self):
        """Also an earlier one, which has a say too, and also while a round is judged. A pack may read its files as late as then."""
        edit = "open(__file__, 'a', encoding='utf-8').write('# edited\\n')\n"
        late = "class Runner(Runner):\n    def {}\n        " + edit
        for name, text, change in (("the one in force", "", self.fixed), ("an earlier one", "", self.any_frame),
                                   ("while it builds worlds", late.format("__init__(self, *world):") + "        raise ValueError('gone')\n", None),
                                   ("while it replays", late.format("evaluate(self, strategy):") + "        return super().evaluate(strategy)\n", None)):
            with self.subTest(name):
                self.history = History()
                pack = variant(self.fixed, self.root / "packs" / f"late_{uuid4().hex}", text) if text else self.fixed
                self.targets = {"bitmind": [accept(self.any_frame), accept(pack)]}
                self.list(100, self.any_frame)
                self.list(Cycle(1).opens + 5, pack, tao=1, alpha=1)
                self.history.play("ann", Cycle(3), SQUARE)
                validator = self.validator(uuid4().hex)
                self.run_until(validator, Cycle(1))
                if change:
                    path = Path(change.__file__)
                    before = path.read_bytes()
                    path.write_bytes(before + b"# edited\n")
                with self.assertRaisesRegex(SystemExit, "changed"):
                    self.run_until(validator, Cycle(3))
                self.assertEqual((read_ledger(validator.chain), (validator.chain.root / "bitmind-3").exists()), ([], False))
                if change:
                    path.write_bytes(before)


class Checking(Live):
    """Anybody can rebuild the rounds and compare the rows on chain with the ledger. No key is needed."""

    def check(self, last):
        self.history.head += 10  # the last rows are in
        chain = Stored(self.history, self.root / uuid4().hex)
        found = [verdicts for _, _, verdicts in audit(chain, self.targets, 1)]
        self.assertEqual(len(found), last + 1)
        return found

    def test_an_honest_row_matches_and_a_lie_does_not(self):
        self.list(100, self.any_frame)
        self.history.play("finder", Cycle(1), SQUARE)
        self.history.play("copycat", Cycle(1), COPY, commit=11)
        honest, liar = self.validator("honest"), self.validator("liar")
        for number in range(1, 5):
            self.run_until(honest, Cycle(number))
            with patch.object(liar.chain, "set_weights", lambda netuid, row: Stored.set_weights(
                    liar.chain, netuid, {**row, "finder": row.get("copycat", 0), "copycat": row.get("finder", 0)})):
                self.run_until(liar, Cycle(number))
        found = self.check(4)
        self.assertEqual([rows.get("honest") for rows in found], [None, "same", "same", "same", "same"])
        self.assertEqual([rows.get("liar") for rows in found], [None, "differs", "differs", "differs", "same"])

    def test_a_lie_that_was_replaced_before_the_next_close_still_shows(self):
        """An epoch had paid by it. Only the last row of a cycle used to be compared."""
        self.list(100, self.any_frame)
        self.history.play("finder", Cycle(1), SQUARE)
        self.history.play("copycat", Cycle(1), COPY, commit=11)
        validator = self.validator("v1")
        for number in (1, 2):
            self.history.head = Cycle(number).closes + 5
            with patch.object(validator.chain, "set_weights", lambda netuid, row: Stored.set_weights(
                    validator.chain, netuid, {OWNER: 0.0, "copycat": 1.0})):
                validator.catch_up()
            self.history.head = Cycle(number + 1).opens + 110
            validator.catch_up()
        self.assertEqual([rows.get("v1") for rows in self.check(2)], [None, "differs", "differs"])

    def test_a_validator_that_stopped_is_reported(self):
        self.list(100, self.any_frame)
        self.run_until(self.validator("v1"), Cycle(1))
        self.history.head = Cycle(3).closes + 5
        self.assertEqual([rows.get("v1") for rows in self.check(3)], [None, "same", "sent nothing", "nothing yet"])

    def test_an_epoch_between_reading_and_sending_is_no_lie(self):
        """The row was computed before an epoch paid, and landed after it."""
        self.list(100, self.any_frame)
        self.history.play("finder", Cycle(1), SQUARE)
        validator = self.validator("v1")
        for number in range(1, 4):
            self.history.head = Cycle(number + 1).opens - 1 if number == 3 else Cycle(number).closes + 5
            validator.catch_up()
        self.assertEqual([rows.get("v1") for rows in self.check(3)], [None, "same", "same", "same"])

    def test_a_row_is_read_as_it_landed(self):
        """Later the finder's UID went to somebody else, and the chain cleared the weights on it."""
        self.list(100, self.any_frame)
        self.history.play("finder", Cycle(1), SQUARE)
        self.run_until(self.validator("v1"), Cycle(1))
        self.history.replaced[1] = Cycle(1).closes + 40
        self.history.head = Cycle(1).closes + 60
        self.assertEqual([rows.get("v1") for rows in self.check(1)], [None, "same"])

    def test_a_row_without_a_permit_is_not_reported(self):
        self.list(100, self.any_frame)
        self.history.play("finder", Cycle(1), SQUARE)
        self.run_until(self.validator("v1"), Cycle(1))
        self.history.sent["stranger"] = [(Cycle(1).closes + 20, {2: 65535})]
        self.history.head = Cycle(1).closes + 30
        self.assertEqual(self.check(1)[1], {"v1": "same"})

    def test_an_old_row_sent_again_after_the_payment_differs(self):
        """It was right before the epoch that paid the debt. Sent long after that, it would pay twice."""
        self.list(100, self.any_frame, alpha=POOL // 10)
        self.history.play("finder", Cycle(1), SQUARE)
        self.run_until(self.validator("v1"), Cycle(1))
        rows = self.history.sent["v1"]
        rows.append((Cycle(2).opens + 100, rows[0][1]))
        self.history.head = Cycle(2).opens + 110
        self.assertEqual([rows.get("v1") for rows in self.check(1)], [None, "differs"])


if __name__ == "__main__":
    unittest.main()
