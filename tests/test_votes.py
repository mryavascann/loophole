"""Which packs count is what more than half of the validators' stake says on chain. The file only says what a hash means."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from random import Random
import unittest
from unittest.mock import patch

from loophole.accept import add, refuse
from loophole.cell import Cell
from loophole.chain import FIELD
from loophole.live import Cycle, Validator, audit
from loophole.packs import fingerprint, no_fix, variant
from loophole.validator import read_ledger
from loophole.votes import PREFIX, SHOWN, Approved, Outdated, ballot, entries, heads, majority, shown
from targets.taoshi_sn8 import pack as taoshi
from tests.letters import letters, move
from tests.test_live import FEE, POOL, History, Live as Base, Stored

RULE = "taoshi_before_fix"
TRIM = Path("strategies/fee_trim.json").read_bytes()
ROWS = [{"target": f"rule_{number}", "pack": f"packs/{number}", "sha256": f"{number:064x}"} for number in range(40)]


class Counting(unittest.TestCase):
    def test_more_than_half_of_the_stake_decides(self):
        row = heads(ROWS[:1])[0]
        for yes, no, counts in ((49, 51, False), (50, 50, False), (51, 49, True), (1, 0, True), (0, 0, False)):
            with self.subTest(yes=yes, no=no):
                self.assertEqual(majority([(yes, ballot(ROWS[:1])), (no, None)]), {row} if counts else set())

    def test_everybody_counts_the_same_whatever_is_in_their_own_file(self):
        """40% are one row ahead. What they say about the rows before it must not depend on knowing that row."""
        votes = [(40, ballot(ROWS[:6])), (30, ballot(ROWS[:5])), (30, None)]
        self.assertEqual(majority(votes), set(heads(ROWS[:5])))

    def test_an_old_row_that_was_changed_makes_another_list(self):
        changed = [ROWS[0], ROWS[1] | {"sha256": "f" * 64}, *ROWS[2:5]]
        same = [one == other for one, other in zip(heads(ROWS[:5]), heads(changed))]
        self.assertEqual(same, [True, False, False, False, False])
        self.assertEqual(majority([(50, ballot(ROWS[:5])), (50, ballot(changed))]), {heads(ROWS)[0]})

    def test_a_vote_fits_into_one_field_and_names_the_latest_rows(self):
        self.assertLessEqual(len(ballot(ROWS)), FIELD)
        self.assertEqual(shown(ballot(ROWS)), set(heads(ROWS)[-SHOWN:]))
        self.assertEqual(shown(ballot([])), set())

    def test_what_is_not_a_vote_says_nothing(self):
        vote = ballot(ROWS[:2])
        for data in (None, b"", vote[:-1], vote + b"x", b"x" + vote, bytes(32) + b"taoshi_before_fix", vote[:15]):
            with self.subTest(data):
                self.assertEqual(shown(data), set())

    def test_a_row_named_twice_counts_once(self):
        vote = ballot(ROWS[:1])
        self.assertEqual(majority([(40, vote + vote[-32:]), (60, None)]), set())


class Deciding(Base):
    """Three validators with 40, 35 and 25% of the stake, and one new customer."""

    def setUp(self):
        super().setUp()
        self.enterContext(patch("loophole.accept.example", lambda _: {}))
        self.enterContext(patch("loophole.accept.check", lambda _: []))  # these packs are checked in tests.test_accept
        self.path = self.root / "accepted.json"
        self.path.write_text("[]", encoding="utf-8")
        self.new_history()
        self.first, self.second = self.pack("customer_1", no_fix(RULE)), self.pack("customer_2", "")

    def new_history(self):
        self.history = History()
        self.history.stakes = {"a": 40, "b": 35, "c": 25}
        for key in self.history.stakes:
            self.history.store(key, 1, b"")

    def pack(self, name, text):
        folder = self.root / "packs" / name
        return variant(taoshi, folder, text)

    def folder(self, pack):
        return Path(pack.__file__).parent

    def vote(self, block, *keys, rows=None):
        rows = entries(self.path) if rows is None else rows
        for key in keys:
            self.history.store(key, block, ballot(rows))

    def validator(self, name, run=None):
        packs = {fingerprint(self.folder(pack)): pack for pack in (self.first, self.second)}
        root = self.root / name
        return Validator(Stored(self.history, root), Approved(self.path, 1, run or (lambda folder: packs[fingerprint(folder)])), first=1)

    def paid(self, validator):
        return {key for key, rao in self.awards(validator).items() if rao}

    def since(self, validator):
        return [(version.since, version.refused) for version in validator.targets.get("customer", [])]

    def test_a_pack_counts_from_the_cycle_after_most_of_the_stake_approved_it(self):
        add(self.path, self.folder(self.first), "customer")
        self.list(100, self.first, rule=RULE)
        self.vote(Cycle(2).opens + 5, "a")
        for number in (2, 3, 4, 5):
            self.history.play("ann" if number < 4 else "bob", Cycle(number), TRIM, rule=RULE)
        self.vote(Cycle(4).opens - 1, "c")
        self.addCleanup(lambda: [cell.stop() for cell in list(Cell.running)])
        validator = self.validator("v", run=Cell)
        self.run_until(validator, Cycle(3))
        self.assertEqual(self.since(validator), [])
        self.run_until(validator, Cycle(6))
        self.assertEqual((self.since(validator), self.paid(validator)), ([(4, None)], {"bob"}))

    def test_a_vote_in_the_first_block_of_a_cycle_is_for_the_next_one(self):
        add(self.path, self.folder(self.first), "customer")
        self.vote(Cycle(4).opens, "a", "b")
        validator = self.validator("v")
        self.run_until(validator, Cycle(6))
        self.assertEqual(self.since(validator), [(5, None)])

    def test_stopped_restarted_and_late_validators_agree(self):
        random, outcomes, rows = Random(7), set(), []
        self.first = letters(self.root / "packs" / "letters_1", "ab")
        self.second = letters(self.root / "packs" / "letters_2", "ab", "a")
        for write in (lambda: add(self.path, self.folder(self.first), "customer"), lambda: add(self.path, self.folder(self.second), "customer"),
                      lambda: refuse(self.path, self.folder(self.second), 7)):
            write()
            rows.append(entries(self.path))
        for day in range(30):
            with self.subTest(day=day):
                self.new_history()
                self.list(100, self.first, rule="open_ab")
                self.list(Cycle(random.randrange(2, 6)).opens + 5, self.second, tao=1, alpha=1, rule="open_ab")
                for block in sorted(random.sample(range(361, Cycle(9).opens), random.randrange(1, 9))):
                    self.vote(block, random.choice("abc"), rows=random.choice(rows))
                for number in range(2, 9):
                    self.history.play(f"miner-{number}", Cycle(number), move(**{random.choice("ab"): .5}), rule="open_ab")
                steady, stopped = self.validator(f"steady-{day}"), None
                for number in range(2, 11):
                    self.run_until(steady, Cycle(number))
                    if random.random() < .4:
                        stopped = self.validator(f"stopped-{day}")
                        self.run_until(stopped, Cycle(number))
                late, stopped = self.validator(f"late-{day}"), self.validator(f"stopped-{day}")
                self.run_until(late, Cycle(10))
                self.run_until(stopped, Cycle(10))
                for other in (late, stopped):
                    self.assertEqual(self.since(other), self.since(steady))
                    self.assertEqual(read_ledger(other.chain), read_ledger(steady.chain))
                outcomes.add((len(self.since(steady)), bool(self.paid(steady))))
        self.assertGreaterEqual(outcomes, {(0, False), (1, True), (2, True)})  # or these days show little

    def test_nobody_asks_who_had_a_say_before_the_subnet_was_there(self):
        """The number may have been that of another subnet, with other validators. And a new chain has no block before."""
        add(self.path, self.folder(self.first), "customer")
        for first, asked in ((1, [359, 719]), (360, [719]), (361, [719])):
            with self.subTest(first=first):
                chain, blocks = Stored(self.history, self.root / f"from-{first}"), []
                self.history.head = Cycle(2).opens + 5
                chain.ballots = lambda block, blocks=blocks: blocks.append(block) or []
                self.assertEqual(Approved(self.path, first, Cell)(chain), {})
                self.assertEqual(blocks, asked)

    def test_what_was_approved_stays_when_the_stake_leaves(self):
        add(self.path, self.folder(self.first), "customer")
        self.vote(Cycle(3).opens - 1, "a", "b")
        validator = self.validator("v")
        self.run_until(validator, Cycle(3))
        self.history.stakes = {"c": 100}
        self.vote(Cycle(4).opens, "a", "b", rows=[])
        self.run_until(validator, Cycle(6))
        self.assertEqual(self.since(validator), [(3, None)])

    def test_keys_without_stake_or_permit_decide_nothing(self):
        add(self.path, self.folder(self.first), "customer")
        self.vote(Cycle(3).opens - 1, "a", "miner-1", "miner-2", "miner-3")
        validator = self.validator("v")
        self.run_until(validator, Cycle(5))
        self.assertEqual(self.since(validator), [])

    def test_a_pack_that_validators_approved_and_we_do_not_have_stops_us(self):
        add(self.path, self.folder(self.first), "customer")
        self.vote(Cycle(3).opens - 1, "a", "b")
        self.path.write_text("[]", encoding="utf-8")
        validator = self.validator("v")
        with self.assertRaisesRegex(Outdated, "cycle 3.*update"):
            self.run_until(validator, Cycle(5))
        self.assertEqual(self.history.rows, [])

    def test_who_is_stopped_still_says_what_it_owes(self):
        """The chain pays an old row again at every epoch, so silence would pay twice. Also after a restart."""
        add(self.path, self.folder(self.first), "customer")
        self.vote(Cycle(2).opens - 1, "a", "b")
        self.list(100, self.first, rule=RULE)
        self.history.play("ann", Cycle(2), TRIM, rule=RULE)
        self.run_until(self.validator("v"), Cycle(3))
        self.assertGreater(self.history.rows[-1][1].get("ann", 0), 0)
        self.vote(Cycle(5).opens - 1, "a", "b", rows=[*entries(self.path), ROWS[0]])
        validator = self.validator("v")
        for number in (5, 9):
            with self.assertRaisesRegex(Outdated, "cycle 5"):
                self.run_until(validator, Cycle(number))
            validator = self.validator("v")
        self.assertEqual((validator.next.number, self.paid(validator)), (5, {"ann"}))
        self.assertEqual(self.history.rows[-1][0], self.history.head)

    def test_who_cannot_load_an_approved_pack_still_says_what_it_owes(self):
        add(self.path, self.folder(self.first), "customer")
        self.vote(Cycle(2).opens - 1, "a", "b")
        self.list(100, self.first, rule=RULE)
        self.history.play("ann", Cycle(2), TRIM, rule=RULE)
        running = self.validator("v")
        self.run_until(running, Cycle(3))
        add(self.path, self.folder(self.second), "customer")
        self.vote(Cycle(5).opens - 1, "a", "b")

        def run(folder):
            if folder == self.folder(self.second).resolve():
                raise OSError(28, "No space left on device")
            return self.first
        steady = self.validator("v", run)  # it has the new list, and nobody has approved that yet
        self.run_until(steady, Cycle(3))
        self.history.head = Cycle(5).opens + 20
        steady.chain.advance()
        with redirect_stdout(io.StringIO()) as told:
            steady.update()  # as `validate` does while it waits. Nothing has to be judged with that pack yet
        self.assertIn("No space left", told.getvalue())
        for number in (5, 9):
            with self.assertRaisesRegex(OSError, "No space"), redirect_stdout(io.StringIO()):
                self.run_until(steady, Cycle(number))
            self.assertEqual((self.history.rows[-1][0], steady.next.number), (self.history.head, 4))  # it paid, and judged nothing
            with redirect_stdout(io.StringIO()):
                steady = self.validator("v", run)  # started again, it cannot say which packs count, only what it owes
        self.run_until(self.validator("v"), Cycle(9))
        self.run_until(self.validator("late"), Cycle(9))
        self.assertEqual(self.history.rows[-1][1], self.history.rows[-2][1])
        with self.assertRaisesRegex(OSError, "No space"):
            self.validator("new", run)  # whoever owes nothing yet hears of it at once

    def test_a_row_of_ours_is_not_void(self):
        """Whoever leaves out a row that others count would judge other cycles than they do, and not notice."""
        add(self.path, self.folder(self.first), "customer")
        with patch("loophole.votes.VOID", frozenset({heads(entries(self.path))[0].hex()})), self.assertRaisesRegex(ValueError, "VOID"):
            self.validator("v")

    def test_a_hash_that_stands_for_nothing_stops_us_only_until_we_say_so(self):
        """More than half of the stake in one block is enough to approve 32 bytes that no list explains, and that is never taken back."""
        self.history.store("a", Cycle(3).opens - 1, PREFIX + b"x" * 32)
        self.history.store("b", Cycle(3).opens - 1, PREFIX + b"x" * 32)
        self.vote(Cycle(3).opens, "a", "b", rows=[])
        with self.assertRaises(Outdated):
            self.run_until(self.validator("v"), Cycle(5))
        with patch("loophole.votes.VOID", frozenset({(b"x" * 32).hex()})):
            validator = self.validator("v")
            self.run_until(validator, Cycle(5))
        self.assertEqual(validator.next.number, 6)

    def test_who_runs_on_and_who_restarts_say_the_same_after_a_refusal_for_past_cycles(self):
        add(self.path, self.folder(self.first), "customer")
        self.vote(Cycle(2).opens - 1, "a", "b")
        self.list(100, self.first, rule=RULE)
        self.history.play("ann", Cycle(4), TRIM, rule=RULE)
        steady = self.validator("steady")
        self.run_until(steady, Cycle(6))
        refuse(self.path, self.folder(self.first), since=4)
        self.vote(Cycle(7).opens - 1, "a", "b")
        steady.source = self.validator("reader").source  # it had the new list before the vote
        self.history.head = Cycle(7).opens + 20
        steady.chain.advance()
        steady.update()  # as `validate` does while it waits
        steady.catch_up()
        self.validator("restarted").catch_up()
        self.assertEqual(self.history.rows[-1][1], self.history.rows[-2][1])
        self.assertNotIn("ann", self.history.rows[-1][1])

    def test_a_count_is_saved_after_every_cycle(self):
        chain, asked = Stored(self.history, self.root / "v"), []
        self.history.head = Cycle(9).opens + 5

        def ballots(block):
            asked.append(block)
            if len(asked) == 5:
                raise ConnectionError("lost")
            return []
        chain.ballots = ballots
        with self.assertRaises(ConnectionError):
            Approved(self.path, 1, Cell)(chain)
        Approved(self.path, 1, Cell)(chain)
        self.assertEqual(asked, [Cycle(number).opens - 1 for number in (1, 2, 3, 4, 5, 5, 6, 7, 8, 9)])

    def test_a_count_of_other_code_is_not_trusted(self):
        chain = Stored(self.history, self.root / "v")
        self.history.head = Cycle(4).opens + 5
        Approved(self.path, 1, Cell)(chain)
        saved = entries(chain.root / "votes.json")
        saved["cycles"], saved["code"] = {"f" * 64: 2}, "older"
        (chain.root / "votes.json").write_text(json.dumps(saved), encoding="utf-8")
        self.assertEqual(Approved(self.path, 1, Cell)(chain, 4), {})

    def test_a_row_counts_with_the_first_later_one_that_does(self):
        """A vote has room for 15 hashes, so in a long list the old rows are only named by what follows them."""
        rows = [row | {"pack": f"packs/{number}"} for number, row in enumerate(ROWS[:20])]
        with patch("loophole.votes.entries", lambda _: rows), patch("loophole.votes.fingerprint", lambda folder: f"{int(folder.name):064x}"):
            approved = Approved(self.path, 1, Cell)
        self.vote(Cycle(3).opens - 1, "a", "b", rows=rows)
        self.history.head = Cycle(4).opens + 5
        found = approved.approved(Stored(self.history, self.root / "v"))
        self.assertEqual([cycle for _, cycle in found], [3] * 20)

    def test_the_earliest_of_two_refusals_holds(self):
        add(self.path, self.folder(self.first), "customer")
        for since in (6, 4, None):
            refuse(self.path, self.folder(self.first), since)
        self.vote(Cycle(2).opens - 1, "a", "b", rows=entries(self.path)[:1])
        self.vote(Cycle(8).opens - 1, "a", "b")
        validator = self.validator("v")
        self.run_until(validator, Cycle(8))
        self.assertEqual(self.since(validator), [(2, 4)])

    def test_a_minority_cannot_stop_anybody(self):
        self.vote(Cycle(3).opens - 1, "a", rows=ROWS[:3])
        validator = self.validator("v")
        self.run_until(validator, Cycle(5))
        self.assertEqual(validator.next.number, 6)

    def test_a_refused_pack_stops_when_that_is_approved_and_what_it_paid_stands(self):
        add(self.path, self.folder(self.first), "customer")
        self.vote(Cycle(2).opens - 1, "a", "b")
        self.list(100, self.first, rule=RULE)
        self.history.play("ann", Cycle(3), TRIM, rule=RULE)
        validator = self.validator("v")
        self.run_until(validator, Cycle(5))
        refuse(self.path, self.folder(self.first))
        self.vote(Cycle(7).opens - 1, "b", "c")
        self.history.play("bob", Cycle(8), TRIM, rule=RULE)
        validator = self.validator("v")
        self.run_until(validator, Cycle(9))
        self.assertEqual((self.since(validator), self.paid(validator)), ([(2, 7)], {"ann"}))

    def test_a_pack_that_hangs_can_be_refused_from_the_cycle_at_which_it_does(self):
        add(self.path, self.folder(self.first), "customer")
        self.vote(Cycle(2).opens - 1, "a", "b")
        self.list(100, self.first, rule=RULE)
        self.history.play("ann", Cycle(4), TRIM, rule=RULE)
        validator = self.validator("v")
        with patch("loophole.live.LiveRound", side_effect=OSError("no answer")), self.assertRaises(OSError):
            self.run_until(validator, Cycle(6))
        refuse(self.path, self.folder(self.first), since=4)
        self.vote(Cycle(7).opens - 1, "a", "c")
        validator = self.validator("v")
        with patch("loophole.live.LiveRound", side_effect=OSError("no answer")):
            self.run_until(validator, Cycle(8))
        self.assertEqual((self.since(validator), validator.next.number), ([(2, 4)], 9))

    def test_whoever_checks_finds_the_same_cycles(self):
        add(self.path, self.folder(self.first), "customer")
        self.vote(Cycle(3).opens - 1, "a", "b")
        self.list(100, self.first, rule=RULE)
        self.history.play("ann", Cycle(3), TRIM, rule=RULE)
        validator = self.validator("v")
        for number in range(2, 7):
            self.run_until(validator, Cycle(number))
        checked = self.validator("checker")
        verdicts = {cycle.number: rows for cycle, _, rows in audit(checked.chain, checked.source, 1)}
        self.assertEqual({verdicts[number]["v"] for number in (3, 4, 5)}, {"same"})

    def test_a_check_stops_where_it_cannot_read_the_votes(self):
        """Or it would go on with the old packs, and name one cycle while it judges another."""
        checked, asked = self.validator("checker"), []

        def source(*words):
            asked.append(words)
            if len(asked) == 2:
                raise ConnectionError("lost")
            return checked.source(*words)
        self.history.head = Cycle(3).closes + 5
        with self.assertRaises(ConnectionError), redirect_stdout(io.StringIO()):
            list(audit(checked.chain, source, 1))

    def test_a_vote_that_passes_while_somebody_checks_does_not_start_that_again(self):
        checked, seen = self.validator("checker"), []
        self.history.head = Cycle(3).opens + 5
        add(self.path, self.folder(self.first), "customer")
        source = self.validator("reader").source
        for cycle, _, _ in audit(checked.chain, lambda *asked: source(*asked), 1):
            seen.append(cycle.number)
            if cycle.number == 2:
                self.vote(Cycle(4).opens - 1, "a", "b")
                self.history.head = Cycle(6).closes + 5
        self.assertEqual(seen, [0, 1, 2, 3, 4, 5, 6])


del Base


if __name__ == "__main__":
    unittest.main()
