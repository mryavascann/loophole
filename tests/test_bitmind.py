import hashlib
import math
from pathlib import Path
import sys
import unittest

from loophole.search import search
from targets.bitmind_sn34.pack import Runner, Strategy

FOLDER = Path("targets/bitmind_sn34")


class BitMindTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = Runner("test", "abc", "bitmind_before_fix")
        cls.after = Runner("test", "abc", "bitmind_after_fix")
        cls.square = Strategy.parse(Path("strategies/square_video.json").read_bytes())

    def test_square_video_gains_before_and_not_after(self):
        before, after = self.before.evaluate(self.square), self.after.evaluate(self.square)
        self.assertAlmostEqual(before.median, 1.80, delta=0.1)
        self.assertGreaterEqual(before.lower_bound, 1.5)
        self.assertEqual(after.gains, [1.0] * 20)

    def test_value_matches_a_direct_upstream_call(self):
        """Recompute one world by hand from the published rule: mean of sqrt(price / 0.03)."""
        price = {"480p": 0.10, "720p": 0.40, "1080p": 0.40}  # a 720p-class frame, capped at the request
        world = self.before.worlds[0]
        expected = sum((price[tier] / 0.03) ** 0.5 for tier in world) / len(world) / (0.10 / 0.03) ** 0.5
        self.assertAlmostEqual(self.before.evaluate(self.square).gains[0], expected, places=2)

    def test_ordinary_reward_matches_a_hand_calculation(self):
        """Volume of 30 verified videos times sqrt(price / 0.03); the fix pays 0.6 per missed tier."""
        plain = (10 + math.log2(21)) * (0.10 / 0.03) ** 0.5
        factor = {"480p": 1, "720p": 0.6, "1080p": 0.36}
        for i, world in enumerate(self.before.worlds):
            self.assertAlmostEqual(self.before.honest[i], plain, places=6)
            missed = sum(factor[tier] for tier in world) / len(world)
            self.assertAlmostEqual(self.after.honest[i], plain * missed, places=6)

    def test_reference_miner_finds_the_documented_flaw_unaided(self):
        best, strategy = search("bitmind_before_fix")[0]
        self.assertGreaterEqual(min(strategy.width, strategy.height), 620)
        self.assertGreaterEqual(best.lower_bound, 1.2)
        self.assertLess(search("bitmind_after_fix")[0][0].lower_bound, 1.2)

    def test_budget_is_enforced_and_stubs_do_not_leak(self):
        with self.assertRaises(ValueError):
            Strategy("too many pixels", 1280, 720)
        self.assertFalse(any(name.startswith("gas") for name in sys.modules))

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
