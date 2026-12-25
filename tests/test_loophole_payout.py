"""Tests for our own payout rule as a target: the baseline by hand, both flaws, and nothing cheap that beats the last version."""

from contextlib import redirect_stdout
from hashlib import sha256
import io
import json
from pathlib import Path
from random import Random
import shutil
import unittest
from uuid import uuid4

from loophole import burns, packs
from loophole.story import story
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


def paid(listing, flaws, steps, claims, last=9):
    """{hotkey: (alpha, how many flaws it was paid for)} by the rule that pays today, for a story that `listing` stands in for.
    A step is (cycle, block in it, flaws that this fix closes), a claim is (hotkey, cycle, block in it, flaws that it uses)."""
    live, salts = Runner("test", "abc", LAST).rule, Random(1)
    known = [listing.Listed(f"version-{number}", flaws, *(closed for _, _, closed in steps[:number])) for number in range(len(steps) + 1)]
    chain = listing.Blocks(live.Cycle(last).closes)
    blocks = [100, *(live.Cycle(cycle).opens + at for cycle, at, _ in steps)]
    for number, (block, each) in enumerate(zip(blocks, known)):
        chain.all_burns.append(live.Burn(block, number, "team", "listed", listing.digest(Path(each.__file__).parent),
                                         listing.UNIT * (1 if number else listing.FEE), listing.UNIT * (1 if number else BURNED), 0))
    for key, cycle, at, uses in claims:
        data, salt = json.dumps({"name": key, "uses": uses}).encode(), salts.randbytes(live.SALT_BYTES)
        seal = sha256(sha256(key.encode()).digest() + salt + data).digest()
        chain.stored[key] = [(live.Cycle(cycle).opens + at, seal + b"listed"), (live.Cycle(cycle).seed + 5, salt + data)]
    accepted = [live.Version(each, listing.digest(Path(each.__file__).parent)) for each in known]
    live.Validator(chain, {"listed": accepted}, first=1).catch_up(submit=False)
    return {claim["hotkey"]: (sum(award["rao"] for award in claim["awards"]) / listing.UNIT, len(claim["awards"]))
            for claim in json.loads(chain.root.disk["root/ledger.json"]) if claim["awards"]}


class ListedTests(unittest.TestCase):
    """The stand-in for a listed rule. In the pack that we listed first, a version that puts one flaw back closes those that no fix
    knows yet. Swift Bot Labs found that: https://github.com/mryavascann/loophole/issues/1"""

    @classmethod
    def setUpClass(cls):
        root = Path(f"test-{uuid4().hex}")
        cls.addClassCleanup(shutil.rmtree, root)
        cls.first, cls.second = (version.pack for version in story(root)["loophole"])

    def setUp(self):
        self.enterContext(redirect_stdout(io.StringIO()))

    def test_who_reads_a_file_cannot_take_one_of_its_flaws(self):
        flaws = {"price": 1.5, "limit": 1.2, "shape": 0.9, "timing": 0.5}
        steps = [(2, 10, ["price"]), (5, 10, ["limit", "shape", "timing"])]
        claims = [("first", 1, 105, ["limit", "shape"]), ("broad", 1, 165, ["limit", "price", "timing"]), ("cutter", 2, 5, ["price"])]
        for version, broad, cutter in ((self.first, 200.3, 800.4), (self.second, 1000.7, None)):
            with self.subTest(Path(version.__file__).parent.name):
                got = paid(version, flaws, steps, claims)
                self.assertAlmostEqual(got["first"][0], 2000.6, places=1)
                self.assertAlmostEqual(got["broad"][0], broad, places=1)
                self.assertAlmostEqual(got["cutter"][0], cutter, places=1) if cutter else self.assertNotIn("cutter", got)

    def test_each_flaw_goes_to_the_first_file_that_used_it_before_its_fix(self):
        """In 200 random stories with up to three fixes and seven files. By hand: no pack, no ledger, only the order of the blocks."""
        for seed in range(200):
            draw = Random(seed)
            flaws = {flaw: draw.uniform(0.3, 2) for flaw in ("limit", "price", "shape", "timing")}
            order, cuts = draw.sample(sorted(flaws), 4), [0, *sorted(draw.sample((1, 2, 3), draw.randint(0, 2))), 4]
            steps = [(2 * number, draw.randint(1, 230), order[low:high]) for number, (low, high) in enumerate(zip(cuts, cuts[1:]), 1)]
            free = [(cycle, at) for cycle in range(1, 7) for at in range(1, 231) if (cycle, at) not in {step[:2] for step in steps}]
            claims = [(f"miner-{number}", *when, draw.sample(sorted(flaws), draw.randint(1, 3)))
                      for number, when in enumerate(draw.sample(free, draw.randint(2, 7)))]
            fixed = {flaw: (cycle, at) for cycle, at, closed in steps for flaw in closed}
            owner = {}
            for key, cycle, at, uses in sorted(claims, key=lambda claim: claim[1:3]):
                for flaw in uses:
                    if (cycle, at) < fixed[flaw]:
                        owner.setdefault(flaw, key)
            with self.subTest(seed=seed):
                self.assertEqual({key: count for key, (_, count) in paid(self.second, flaws, steps, claims, last=11).items()},
                                 {key: [*owner.values()].count(key) for key in owner.values()})

    def test_the_second_pack_pays_every_plan_what_the_first_one_does(self):
        """So nobody who searched the listed pack has to search again."""
        first, second = (version.Runner("test", "abc", LAST) for version in (self.first, self.second))
        self.assertEqual(first.worlds, second.worlds)
        for strategy in [HONEST, *(strategy for group in EXAMPLES.values() for strategy in group), *Random(1).sample([*candidates()], 40)]:
            for world in first.worlds[:5]:
                self.assertEqual(first.per_cost(world, strategy), second.per_cost(world, strategy), strategy.name)

    def test_the_pack_that_a_listing_names_stays(self):
        """Every command stops if a pack that testnet.json names is missing in this checkout."""
        record = json.loads(Path("testnet.json").read_text(encoding="utf-8"))
        self.assertIn(packs.fingerprint(Path(self.first.__file__).parent), record["packs"])


if __name__ == "__main__":
    unittest.main()
