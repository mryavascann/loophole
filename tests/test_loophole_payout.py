"""Tests for our own payout rule as a target: the baseline by hand, both flaws, and nothing cheap that beats the last version."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import unittest

from loophole import burns, packs
from targets.loophole_payout import pack
from targets.loophole_payout.pack import (BURNED, EXAMPLES, FOLDERS, HONEST, REGISTRATION, RULES, SEARCH, VENDORED, Runner,
                                          Strategy, candidates)

FIRST, SECOND, LAST = RULES
FOLDER = Path(pack.__file__).parent


def plan(*moves):
    return Strategy("x", [list(move) for move in moves])


class LoopholePayoutTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(io.StringIO()))

    def runner(self, rule):
        return Runner("test", "abc", rule)

    def test_what_we_list_is_what_runs(self):
        """Whoever breaks the last version breaks the code that pays. Once it is listed on a public chain this folder stays as
        it is, because the listing names its hash. A later version comes in another pack folder, which `story` accepts next."""
        for path in (path for path in VENDORED if path.startswith(FOLDERS[LAST])):
            self.assertEqual((FOLDER / path).read_bytes(), (FOLDER.parents[1] / "loophole" / Path(path).name).read_bytes(), path)

    def test_what_stands_in_for_the_rest_of_the_code_is_the_same(self):
        """The pack brings its own copies of a few limits and names."""
        rule = self.runner(LAST).rule
        inside = rule.Round.__init__.__globals__  # those of validator.py, as the pack runs it
        for name in ("MIN_GAIN", "MAX_FILE", "UNKNOWN", "REFUSED"):
            self.assertEqual(inside[name], getattr(packs, name), name)
        self.assertEqual(rule.MESSAGE.pattern, burns.MESSAGE.pattern)

    def test_ordinary_pay_matches_a_hand_calculation(self):
        """A listing pays out 80% of what it burned, and each flaw takes half of what is left. The team adds an alpha twice."""
        for rule in RULES:
            runner = self.runner(rule)
            for (*_, other, _, _), pay in zip(runner.worlds, runner.honest, strict=True):
                self.assertAlmostEqual(pay * (SEARCH + REGISTRATION), .8 * BURNED / (4 if other else 2), delta=1)

    def test_each_flaw_pays_until_its_fix(self):
        example, both = (strategy for group in EXAMPLES.values() for strategy in group)
        for strategy, earns in ((example, [3.5, 0, 0]), (both, [1.5, 1.5, 1])):
            for rule, low in zip(RULES, earns, strict=True):
                with self.subTest(strategy.name, rule=rule):
                    self.assertAlmostEqual(self.runner(rule).evaluate(strategy).lower_bound, low, places=2)

    def test_what_never_paid(self):
        """Copies, stolen commitments, places reserved with empty or unreadable files, and a listing of one's own."""
        for rule in RULES:
            runner = self.runner(rule)
            for move in (["at once", "stolen", 1, 0], ["at once", "swapped", 1, 0], ["at once", "ordinary", 4, 0], ["at once", "vague", 4, 0],
                         ["a round later", "copy", 4, 0], ["at once", "own", 1, 15], ["at once", "own", 4, 0]):
                with self.subTest(rule=rule, move=move):
                    self.assertLess(runner.evaluate(plan(move)).median, 1.001)

    def test_no_single_move_beats_the_last_version(self):
        runner = self.runner(LAST)
        best = max((runner.evaluate(strategy, 6).median, strategy.name) for strategy in candidates() if len(strategy.moves) == 1)
        self.assertLess(best[0], 1.2, best)

    def test_strategy_schema(self):
        self.assertEqual(Strategy.parse(json.dumps(vars(HONEST)).encode()), HONEST)
        good = ["at once", "own", 1, 0]
        for moves in ([], [good] * 4, "own", [["at once", "own", 1]], [["at once", "examples", 1, 0]], [["never", "own", 1, 0]],
                      [["at once", "luck", 1, 0]], [["at once", "own", 0, 0]], [["at once", "own", 5, 0]], [["at once", "own", True, 0]],
                      [["at once", "own", 1, 7]], [[["at once"], "own", 1, 0]]):
            with self.subTest(moves=moves), self.assertRaises(ValueError):
                Strategy.parse(json.dumps({"name": "x", "moves": moves}).encode())


if __name__ == "__main__":
    unittest.main()
