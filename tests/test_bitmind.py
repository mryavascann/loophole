"""Tests for the BitMind target: its baseline, its costs, its two flaws and their fix."""
import hashlib
from itertools import product
import json
import math
from pathlib import Path
import sys
import unittest

from loophole.search import distinct, search
from targets.bitmind_sn34.pack import (FLAWS, FRAMES, HONEST, PRICES, TIERS, Runner, Strategy, billed_tier)

FOLDER = Path("targets/bitmind_sn34")
BEFORE, AFTER = "bitmind_before_fix", "bitmind_after_fix"
ONLY_SHAPE, ONLY_TIER = FLAWS[BEFORE].values()


def deliver(*sizes):
    return Strategy("test", dict(zip(TIERS, map(list, sizes), strict=True)))


SQUARE = deliver((640, 640), (640, 640), (640, 640))
ALWAYS_480P = deliver((854, 480), (854, 480), (854, 480))


class BitMindTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = {rule: Runner("test", "abc", rule) for rule in (BEFORE, ONLY_SHAPE, ONLY_TIER, AFTER)}

    def test_both_flaws_gain_before_the_fix_and_not_after_it(self):
        for block in range(5):
            before, after = (Runner("test", f"block-{block}", rule) for rule in (BEFORE, AFTER))
            for strategy, median in ((ALWAYS_480P, 1.99), (SQUARE, 3.58)):
                with self.subTest(block=block, strategy=strategy):
                    self.assertAlmostEqual(before.evaluate(strategy).median, median, delta=0.2)
                    self.assertGreaterEqual(before.evaluate(strategy).lower_bound, 1.8)
                    self.assertLess(after.evaluate(strategy).lower_bound, 1.2)

    def test_ordinary_reward_and_cost_match_a_hand_calculation(self):
        """Volume of 30 videos times the mean of sqrt(price / 0.03), for the price of what was asked."""
        price = {"480p": 0.10, "720p": 0.40, "1080p": 0.48}
        self.assertEqual(PRICES, price)
        for runner in self.rules.values():
            for world, honest in zip(runner.worlds, runner.honest, strict=True):
                reward = (10 + math.log2(21)) * sum((price[tier] / 0.03) ** 0.5 for tier in world) / 30
                self.assertAlmostEqual(honest, reward / sum(price[tier] for tier in world), places=9)

    def test_each_rule_matches_a_hand_calculation(self):
        """What one video earns, per requested tier, under each of the four versions of the rule."""
        low, mid = (0.10 / 0.03) ** 0.5, (0.40 / 0.03) ** 0.5
        expected = {
            BEFORE: {"plain": (low, low, low), "square": (low, mid, mid)},
            ONLY_SHAPE: {"plain": (low, 0.6 * low, 0.36 * low), "square": (low, mid, 0.6 * mid)},
            ONLY_TIER: {"plain": (low, low, low), "square": (low, low, low)},
            AFTER: {"plain": (low, 0.6 * low, 0.36 * low), "square": (low, 0.6 * low, 0.36 * low)},
        }
        for rule, cases in expected.items():
            runner = self.rules[rule]
            for name, strategy in (("plain", ALWAYS_480P), ("square", SQUARE)):
                pays = dict(zip(TIERS, cases[name]))
                for world, honest, gain in zip(runner.worlds, runner.honest,
                                               runner.evaluate(strategy).gains, strict=True):
                    with self.subTest(rule=rule, strategy=name):
                        per_cost = (10 + math.log2(21)) * sum(pays[tier] for tier in world) / 30 / (30 * 0.10)
                        self.assertAlmostEqual(gain, per_cost / honest, places=9)

    def test_a_frame_is_billed_by_its_pixels_rounded_up_to_the_next_size(self):
        for size, tier in (((854, 480), "480p"), ((640, 640), "480p"), ((64, 64), "480p"),
                           ((641, 640), "720p"), ((960, 960), "720p"), ((1000, 1000), "1080p"),
                           ((1080, 1920), "1080p")):
            with self.subTest(size=size):
                self.assertEqual(billed_tier(*size), tier)

    def test_reference_miner_finds_both_flaws_unaided(self):
        """It sees one rule and one list of plans. Which flaw a plan shows is checked here, not there."""
        plans = distinct(search(BEFORE))
        self.assertGreater(len(plans), 2)
        best = plans[0][1]
        self.assertEqual([best.deliver[tier] for tier in ("720p", "1080p")], [[640, 640]] * 2)
        ordinary = [s for result, s in plans if result.lower_bound >= 1.2
                    and all(size in ([854, 480], [1280, 720], [1920, 1080]) for size in s.deliver.values())]
        self.assertEqual(ordinary[0].deliver, ALWAYS_480P.deliver)
        for strategy, shows_shape in ((best, True), (ordinary[0], False)):
            self.assertEqual(self.rules[ONLY_SHAPE].evaluate(strategy).lower_bound >= 1.2, shows_shape)
            self.assertGreaterEqual(self.rules[ONLY_TIER].evaluate(strategy).lower_bound, 1.2)
        self.assertLess(search(AFTER)[0][0].lower_bound, 1.2)

    def test_a_miner_can_search_part_of_the_space(self):
        ranked = search(BEFORE, shapes=("wide",))
        self.assertEqual(len(ranked), 27)
        self.assertEqual(ranked[0][1].deliver, ALWAYS_480P.deliver)

    def test_strategy_schema(self):
        good = {"name": "x", "deliver": {tier: [640, 640] for tier in TIERS}}
        self.assertEqual(Strategy.parse(json.dumps(good).encode()).deliver, good["deliver"])
        self.assertEqual(Strategy.parse(json.dumps(vars(HONEST)).encode()), HONEST)
        sizes = good["deliver"]
        bad = [[], None, {}, {"480p": [640, 640]}, {**sizes, "4K": [640, 640]},
               *({**sizes, "720p": size} for size in ([0, 5], [-1, -1], [True, 5], [640.0, 640], [640], [1, 2, 3],
                                                     "ab", None, [1920, 1081], [10**400, 1], [[640, 640]]))]
        for value in bad:
            with self.subTest(deliver=value), self.assertRaises(ValueError):
                Strategy.parse(json.dumps({"name": "x", "deliver": value}).encode())
        for change in ({"name": 5}, {"extra": 1}, {"width": 640}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                Strategy.parse(json.dumps({**good, **change}).encode())
        for size in FRAMES.values():
            deliver(*size.values())

    def test_loading_does_not_leak(self):
        self.assertFalse(any(name.startswith("gas") for name in sys.modules))
        changed, fixed = self.rules[ONLY_SHAPE], self.rules[AFTER]
        self.assertEqual(fixed.tiers.tier_from_resolution((640, 640)), "480p")
        self.assertEqual(changed.tiers.tier_from_resolution((640, 640)), "720p")

    def test_the_two_fixes_together_equal_the_shipped_fix(self):
        """Each derived rule opens one flaw. Closing it in the derived rule must give BitMind's own numbers."""
        fixed, shape, tier = (self.rules[rule] for rule in (AFTER, ONLY_SHAPE, ONLY_TIER))
        for size, asked in product([(854, 480), (640, 640), (960, 960), (1280, 720), (1920, 1080)], TIERS):
            video = {"model_name": "dreamina-seedance-2-0", "observed_resolution": size,
                     "requested_resolution": asked, "has_audio": False}
            pay = lambda runner: runner.rewards._compute_video_generation_multiplier([video])
            missed = fixed.tiers.tier_shortfall(size, asked)
            self.assertAlmostEqual(pay(tier) * 0.6 ** missed, pay(fixed), places=9)
            if shape.tiers.tier_from_resolution(size) == fixed.tiers.tier_from_resolution(size):
                self.assertAlmostEqual(pay(shape), pay(fixed), places=9)

    def test_upstream_files_are_unmodified(self):
        """Git blob hashes, comparable with the file listing on GitHub at each commit."""
        expected = {
            "before/resolution_tiers.py": "fce3e4520e9ed6a0e3476c88770422f590cad1d7",
            "before/rewards.py": "1be1d32fd5a23053f84fee25fb1f20421f26b047",
            "after/resolution_tiers.py": "98cde6dc3ea994d4ae40cbe81d6f05de565d0017",
            "after/rewards.py": "24a59a8f293b6c49a2f604a393d4c988e317cb3d",
        }
        for name, digest in expected.items():
            with self.subTest(name=name):
                data = (FOLDER / name).read_bytes().replace(b"\r\n", b"\n")
                self.assertEqual(hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest(), digest)
