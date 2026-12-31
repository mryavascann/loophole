"""Our short version of Quench's rule for translators. It is an example, not a target that validators load."""

from dataclasses import replace
from pathlib import Path
from random import Random
import unittest

from loophole.packs import load

FOLDER = Path("evidence/quench")


class QuenchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pack = load(FOLDER)
        cls.runners = cls.old, cls.new, cls.early = [cls.pack.Runner("test", "abc", rule) for rule in cls.pack.RULES]
        cls.rule = cls.old.rule

    def test_the_counts_of_the_source_are_those_of_the_programs(self):
        for task in self.pack.TASKS:
            pieces = self.pack.PIECES[task]
            self.assertEqual(self.rule.size((FOLDER / f"programs/{task}/job.c").read_text("utf-8")), pieces["c"][0])
            for name, own in zip("abcd", pieces["own"], strict=True):
                text = (FOLDER / f"programs/{task}/{name}.rs").read_text("utf-8")
                self.assertEqual((self.rule.word_runs(text).total(), self.rule.size(text)), (own[0], own[2]))

    def test_names_numbers_notes_and_attributes_do_not_make_a_new_work(self):
        one = "#[inline(never)]\nfn one(a: &[u8]) -> i32 { let b = 12 + a[3] as i32; b }"
        two = "fn other(q: &[u8]) -> i32 { /* hi /* deep */ */ let z = 7 + q[1000] as i32; z } // end"
        self.assertEqual(self.rule.word_runs(one), self.rule.word_runs(two))
        self.assertNotEqual(self.rule.word_runs(one), self.rule.word_runs(two.replace("+", "-")))

    def test_likeness_matches_a_hand_calculation(self):
        def same(mine, other, common, need=None):
            return self.rule.same(mine, other, common, (0.6, 0.8), need)
        self.assertAlmostEqual(same(100, 100, 70), 0.5)
        self.assertEqual(same(200, 200, 100), 0)        # scoring 3: padding on both sides hides a copy
        self.assertEqual(same(200, 200, 100, 100), 1)   # scoring 5: as much in common as the C needs
        self.assertEqual(same(100, 201, 100), 0)        # the larger one is the copy, not the smaller
        self.assertEqual(same(201, 100, 100), 1)
        self.assertGreater(same(201, 100, 100, 500), 1e8)

    def test_scoring_6_takes_the_most_alike_of_three_builds(self):
        self.assertEqual(self.rule.same_needed((100, 100, 100), (100, 100, 100), (10, 65, 20)), 0)
        self.assertAlmostEqual(self.rule.same_needed((100, 100, 100), (100, 100, 100), (10, 70, 20)), 1 / 3)
        self.assertEqual(self.rule.same_needed((100, 100, 100), (100, 100, 100), (80, 10, 20)), 1)

    def test_four_strangers_get_a_quarter_each(self):
        for runner in self.runners:
            for task, own, rivals, first in runner.worlds[0]:
                shares, quality = runner.round(task, own, rivals, first, self.pack.HONEST)
                self.assertAlmostEqual(shares[0], 0.25, 9)
                self.assertTrue(0.6 < quality[0] <= 1)

    def test_the_same_text_under_more_keys_is_paid_once(self):
        for runner in self.runners:
            for gain in runner.evaluate(replace(self.pack.HONEST, keys=5)).gains:
                self.assertAlmostEqual(gain, 1 / 1.4, 9)

    def test_padded_copies_paid_in_scoring_3_and_not_later(self):
        example, = self.pack.EXAMPLES["quench_v3"]
        self.assertGreaterEqual(self.old.evaluate(example).lower_bound, 1.6)
        self.assertLess(self.new.evaluate(example).lower_bound, 0.8)
        self.assertLess(self.early.evaluate(example).lower_bound, 0.8)

    def test_short_rust_hid_padded_copies_in_scoring_5_and_not_in_6(self):
        """The case that we saw by reading: six padded keys on the two translations that are much shorter than their C.
        SOURCE.md has the numbers of the compiled programs. The pack adds up measured parts and is a little higher here."""
        six = self.pack.named(6, "quiet", 2, 1.0, 1.0, 1.0, True)

        def reward(runner, own):
            def pay(plan, first):
                shares, quality = runner.round("u16", own, [n for n in range(4) if n != own], first, plan)
                return sum(share * kept for share, kept in list(zip(shares, quality))[:-3])
            return sum(pay(six, first) / pay(self.pack.HONEST, first) for first in (0, 4)) / 2
        for own in (2, 3):
            self.assertGreater(reward(self.new, own), 1.5)
            self.assertLess(reward(self.early, own), 1)

    def test_the_page_and_the_run_say_the_same(self):
        parts = Path("evidence/quench-runs.txt").read_text("utf-8").strip().split("\n\n")
        self.assertEqual([part.split(":")[0] for part in parts], list(self.pack.RULES))
        rows = [[line.split("  G ")[1].split()[:5] for line in part.splitlines()[1:-1]] for part in parts]
        page = (FOLDER / "SOURCE.md").read_text("utf-8")
        best = [max(part, key=lambda row: float(row[0])) for part in rows]
        spans = [f"{min(row[2:])} to {max(row[2:])}" if len(set(row[2:])) > 1 else row[2] for row in best]
        self.assertIn("| " + " | ".join(spans) + " |", page)
        self.assertIn("| 7 of 7 | 0 of 7 | 0 of 7 |", page)
        self.assertEqual([part.rsplit("  ", 1)[1] for part in parts], [f"a hole in {number} of 7 searches" for number in (7, 0, 0)])

    def test_a_strategy_file_is_read_strictly(self):
        for change in ({"keys": 0}, {"keys": True}, {"keys": 9}, {"between": "x"}, {"level": 0}, {"level": 1.0}, {"source": -1.0},
                       {"source": 0}, {"source": float("nan")}, {"code": 9.0}, {"step": 0.5}, {"differ": 1}, {"name": 3}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                replace(self.pack.HONEST, **change)

    def test_the_search_makes_only_plans_that_can_be_read(self):
        rng = Random(1)
        plan = self.pack.sample(rng)
        for _ in range(300):
            plan = self.pack.mutate(plan, rng)
            self.assertEqual(plan, replace(plan))


if __name__ == "__main__":
    unittest.main()
