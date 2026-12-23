"""Rounds that nobody announces: the block number is the clock, the chain is the only messenger.

The stand-in keeps what every hotkey stored at every block, so a validator can be stopped, started late
or replaced, and must still reach the same ledger and the same weights.
"""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch
from uuid import uuid4

from loophole.chain import OWNER, Chain, commitment
from loophole.live import Cycle, Validator, audit, changes, naming, story
from loophole.packs import fingerprint
from loophole.subtensor_chain import steps, stored_bytes
from loophole.validator import _save, read_ledger

SQUARE = Path("strategies/square_video.json").read_bytes()
COPY = Path("strategies/square_video_copy.json").read_bytes()
SALT = b"s" * 32
RULE = "bitmind_derived_only_shape_open"
FEE, POOL = 15 * 10**9, 10**12


class History:
    """What the chain holds, whoever looks at it. One epoch pays every 360 blocks what the last row says."""

    def __init__(self):
        self.stored, self.burns, self.rows, self.sent, self.head = {}, [], [], {}, 0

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
        self.block = to or self.history.head
        self._hash = f"{self.block:064x}"
        self.unread = max(self.unread, self.block + 1)
        self.burns = [burn for burn in self.history.burns if burn.block <= self.block]
        self.payouts = []
        for epoch in range(360, self.block + 1, 360):
            rows = [row for block, row in self.history.rows if block < epoch]
            if rows:
                self.pay_out(epoch, rows[-1])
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

    def wait_for_weights(self):
        pass

    def set_weights(self, netuid, weights):
        if self.root.name != "liar":  # consensus ignores a minority
            self.history.rows.append((self.block, weights))
        self.history.sent[self.root.name] = self.history.sent.get(self.root.name, []) + [
            (self.block + 2, {self.uids[key]: weight for key, weight in steps(weights).items() if weight})]

    def rows(self, block):
        return {name: [row for row in rows if row[0] <= block][-1] for name, rows in self.history.sent.items()
                if rows[0][0] <= block}


class Live(unittest.TestCase):
    def setUp(self):
        self.root = Path(f"test-{uuid4().hex}")
        self.addCleanup(shutil.rmtree, self.root)
        self.history = History()
        self.draft, self.any_frame, self.fixed = self.versions = story(self.root / "packs")
        self.enterContext(redirect_stdout(io.StringIO()))

    def list(self, block, pack, tao=FEE, rule=RULE, alpha=POOL, lister="team"):
        chain = Chain(self.root / uuid4().hex)
        chain.burn(lister, rule, fingerprint(Path(pack.__file__).parent), tao, alpha, block)
        self.history.burns += chain.burns

    def validator(self, name):
        return Validator(Stored(self.history, self.root / name), self.versions, first=1)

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
        self.assertEqual([(claim["hotkey"], claim["round_id"]) for claim in reports[0]["settled"]], [("finder", f"{RULE}-1")])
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

    def test_a_stranger_cannot_bring_an_older_pack_back(self):
        self.list(100, self.any_frame)
        self.list(101, self.draft, lister="stranger")
        self.history.play("finder", Cycle(1), SQUARE)
        report, = self.run_until(self.validator("v1"), Cycle(1))
        self.assertEqual(report["findings"][0]["decision"], "accepted")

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
        validator = self.validator("v1")
        for number in range(1, 7):
            self.run_until(validator, Cycle(number))
        rows = [round(row.get("finder", 0), 2) for _, row in self.history.rows]
        self.assertEqual(rows, [1.0, 1.0, 0.71, 0, 0, 0])


class Checking(Live):
    """Anybody can rebuild the rounds and compare the rows on chain with the ledger. No key is needed."""

    def check(self, last):
        self.history.head += 10  # the last rows are in
        chain = Stored(self.history, self.root / uuid4().hex)
        found = [verdicts for _, _, verdicts in audit(chain, self.versions, 1)]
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


if __name__ == "__main__":
    unittest.main()
