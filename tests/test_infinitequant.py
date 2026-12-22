"""Tests for the InfiniteQuant target: its baseline, its costs, the flaw and the maintainers' fix."""

import json
import os
import sys
import unittest
from unittest.mock import patch

from loophole.search import distinct, search
from targets.infinitequant_sn89.pack import EXAMPLES, HONEST, MAX_LAG, SLOT, Runner, Strategy

BEFORE, AFTER = "infinitequant_before_fix", "infinitequant_after_fix"


def wins(calls):
    return sum(won for *_, won in calls[-16:])


class InfiniteQuantTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before, cls.after = Runner("test", "abc", BEFORE), Runner("test", "abc", AFTER)

    def test_ordinary_pay_matches_a_hand_calculation(self):
        """Own wins over everybody's wins in the last 8 days, for a cost of 1, before and after the fix."""
        for runner in (self.before, self.after):
            for world, honest in zip(runner.worlds, runner.honest, strict=True):
                self.assertAlmostEqual(honest, wins(world[0]) / sum(map(wins, world)), places=9)

    def test_copied_slots_match_a_hand_calculation(self):
        """Before the fix every slot is paid. After it only the slot that always goes first."""
        strategy, = EXAMPLES[BEFORE]
        cost = SLOT * strategy.slots + 1 - SLOT
        for runner, paid in ((self.before, strategy.slots), (self.after, 1)):
            for world, honest, gain in zip(runner.worlds, runner.honest, runner.evaluate(strategy).gains, strict=True):
                own, others = paid * wins(world[0]), sum(map(wins, world[1:]))
                self.assertAlmostEqual(gain, own / (own + others) / cost / honest, places=9)

    def test_the_maintainers_own_predictions_hold(self):
        """From their commit message and README: taking turns de-qualifies every slot."""
        turns = Strategy("x", 5, 16, True)
        self.assertGreaterEqual(self.before.evaluate(turns).lower_bound, 1.2)
        self.assertEqual(self.after.evaluate(turns).gains, [0.0] * 20)

    def test_the_old_cooldown_stopped_only_fast_copies(self):
        fast, slow = (self.before.evaluate(Strategy("x", 5, gap, False), 5).median for gap in (0, 16))
        self.assertLess(fast, 1)
        self.assertGreater(slow, 1.2)

    def test_loaded_rule_reproduces_the_maintainers_own_test_values(self):
        """From TestHabitualCopier in tests/test_protocol.py at the fix commit."""
        habitual = self.after.rule.scoring.is_habitual_copier
        self.assertEqual([habitual(*case) for case in ((9, 12), (3, 20), (2, 2), (5, 10), (0, 0))],
                         [True, False, False, True, False])

    def test_reference_miner_finds_the_flaw_unaided(self):
        with patch("targets.infinitequant_sn89.pack.product", return_value=[(1, 0, False), (2, 0, False), (2, 16, False)]):
            before, after = distinct(search(BEFORE)), search(AFTER)
        self.assertEqual((before[0][1].slots, before[0][1].gap), (2, 16))
        self.assertGreaterEqual(before[0][0].lower_bound, 1.2)
        self.assertLess(after[0][0].lower_bound, 1.2)

    def test_settings_of_this_machine_do_not_change_the_rule(self):
        with patch.dict(os.environ, {"SN89_COPY_PENALTY": "off"}):
            runner = Runner("test", "abc", AFTER)
        self.assertEqual(runner.rule.config.COPY_PENALTY, "loss")

    def test_strategy_schema(self):
        self.assertEqual(Strategy.parse(json.dumps(vars(HONEST)).encode()), HONEST)
        for change in ({"slots": 0}, {"slots": 17}, {"slots": True}, {"gap": -1}, {"gap": MAX_LAG + 1}, {"gap": 1.0},
                       {"slots": 16, "gap": 17}, {"rotate": 1}, {"name": None}, {"extra": 1}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                Strategy.parse(json.dumps({**vars(HONEST), **change}).encode())

    def test_loading_does_not_leak(self):
        self.assertFalse(any(name.startswith(("sn89", "timelock", "bittensor")) for name in sys.modules))
