from dataclasses import replace
from pathlib import Path
import unittest

from loophole.packs import load
from loophole.search import search

FOLDER = Path("evidence/clearance")


class ClearanceTests(unittest.TestCase):
    """Our short version of another subnet's rule. It is an example, not a target that validators load."""

    @classmethod
    def setUpClass(cls):
        cls.pack = load(FOLDER)
        cls.before, cls.after = (cls.pack.Runner("test", "abc", rule) for rule in cls.pack.RULES)

    def plays(self, hotkeys):
        return [self.pack.play(self.before.rule, world, self.pack.Strategy("test", hotkeys)) for world in self.before.worlds]

    def test_passing_the_crown_paid_before_the_fix_and_not_after(self):
        for example in self.pack.EXAMPLES["clearance_before_fix"]:
            self.assertGreaterEqual(self.before.evaluate(example).lower_bound, 1.2, example.name)
            self.assertLess(self.after.evaluate(example).lower_bound, 1.2, example.name)

    def test_the_gain_comes_from_crowns_that_the_team_wins_from_itself(self):
        turns = self.plays(self.pack.EXAMPLES["clearance_before_fix"][0].hotkeys)
        for play in turns:
            own = [crown for crown in play.crowns[1:] if crown[0] != "rival"]
            self.assertGreaterEqual(len(own), 5)
            self.assertTrue(all(size >= self.before.rule.CAP for _, _, size in own))

    def test_a_second_hotkey_that_does_the_same_work_never_wins_the_crown(self):
        for play in self.plays([["a", "a", "a"]] * 2):
            self.assertEqual({crown[0] for crown in play.crowns[1:]}, {"rival"})

    def test_no_gain_without_closing_the_gap(self):
        """The old leader has to come back close to the rival. Else it is not paid under either rule."""
        behind, self.pack.BEHIND = self.pack.BEHIND, 0.045
        self.addCleanup(setattr, self.pack, "BEHIND", behind)
        runner = self.pack.Runner("test", "abc", "clearance_before_fix")
        self.assertLess(runner.evaluate(self.pack.EXAMPLES["clearance_before_fix"][0]).lower_bound, 1.2)

    def test_our_search_finds_it_before_the_fix_and_nothing_after(self):
        self.assertGreaterEqual(search("clearance_before_fix", pack=self.pack)[0][0].lower_bound, 1.2)
        self.assertLess(search("clearance_after_fix", pack=self.pack)[0][0].lower_bound, 1.2)

    def test_a_strategy_file_is_read_strictly(self):
        for hotkeys in ([], None, "a", [["a", "a"]], [["a", "a", "x"]], [["a", "a", ""]], [["aaaaa", "a", "a"]], [["a", "a", 1]],
                        [["a", "a", "a"]] * 7):
            with self.assertRaises(ValueError):
                replace(self.pack.HONEST, hotkeys=hotkeys)


if __name__ == "__main__":
    unittest.main()
