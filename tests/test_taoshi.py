import hashlib
import json
from math import prod
from pathlib import Path
import sys
import unittest

from loophole.search import search
from targets.taoshi_sn8.pack import EDGE, FULL, HONEST, SPACE, Runner, Strategy

FOLDER = Path("targets/taoshi_sn8")


class TaoshiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = Runner("test", "abc", "taoshi_before_fix")
        cls.after = Runner("test", "abc", "taoshi_after_fix")
        cls.trim = Strategy.parse(Path("strategies/fee_trim.json").read_bytes())

    def test_trimming_before_the_close_gains_before_and_not_after(self):
        before, after = self.before.evaluate(self.trim), self.after.evaluate(self.trim)
        self.assertGreaterEqual(before.lower_bound, 1.2)
        self.assertAlmostEqual(before.median, EDGE / (EDGE - 0.002), delta=0.1)
        self.assertLess(max(after.gains), 1.05)

    def test_ordinary_reward_matches_a_hand_calculation(self):
        """1x from first to last price, less BTC's 0.2% fee, compounded over 30 trades."""
        for runner in (self.before, self.after):
            for world, reward in zip(runner.worlds, runner.honest, strict=True):
                by_hand = prod(prices[-1] / prices[0] * (1 - 0.002) for prices in world) - 1
                self.assertAlmostEqual(reward, by_hand, places=9)

    def test_exploit_reward_matches_a_hand_calculation(self):
        """Before the fix, only the last leverage held was charged: 0.001x instead of 1x."""
        for world, gain, honest in zip(self.before.worlds, self.before.evaluate(self.trim).gains,
                                       self.before.honest, strict=True):
            by_hand = prod(
                (1 + (p[239] - p[0]) / p[0] + 0.001 * (p[240] - p[239]) / p[0]) * (1 - 0.002 * 0.001)
                for p in world) - 1
            self.assertAlmostEqual(gain, by_hand / honest, places=9)

    def test_loaded_rule_reproduces_the_maintainers_own_test_values(self):
        """test_three_orders_with_a_loss_and_then_a_gain, as it stood in each upstream commit."""
        for runner, expected in ((self.before, 1.0479), (self.after, 1.04769)):
            rule = runner.rule
            position = rule.Position(miner_hotkey="m", position_uuid="p", open_ms=1000,
                                     trade_pair=rule.TradePair.BTCUSD, orders=[])
            for kind, size, price in (("LONG", 1.0, 1000), ("LONG", 0.1, 500), ("SHORT", -0.1, 1000)):
                position.add_order(rule.Order(
                    trade_pair=rule.TradePair.BTCUSD, order_type=rule.OrderType[kind], leverage=size,
                    price=price, processed_ms=1000, order_uuid="o"))
            self.assertAlmostEqual(position.return_at_close, expected, places=9)

    def test_reference_miner_finds_the_documented_flaw_unaided(self):
        best, strategy = search("taoshi_before_fix")[0]
        self.assertGreaterEqual(best.lower_bound, 1.2)
        self.assertGreaterEqual(self.before.evaluate(strategy).lower_bound, 1.2)
        self.assertLess(strategy.orders[-1][1], FULL // 10)
        self.assertLess(self.after.evaluate(strategy).lower_bound, 1.2)

    def test_search_finds_nothing_after_the_fix(self):
        self.assertLess(search("taoshi_after_fix")[0][0].lower_bound, 1.2)

    def test_strategy_schema(self):
        self.assertGreater(SPACE, 10 ** 29)
        for orders in ([], [[0, FULL]] * 2, [[0, 0]], [[0, FULL + 1]], [[240, 5]], [[5, 1], [5, 2]],
                       [[0, 5], [1, 5]], [[0, 1.0]], [[True, 5]], [[0]], {}, [[i, i + 1] for i in range(7)]):
            with self.subTest(orders=orders), self.assertRaises(ValueError):
                Strategy.parse(json.dumps({"name": "x", "orders": orders}).encode())
        self.assertEqual(Strategy.parse(json.dumps(vars(HONEST)).encode()), HONEST)

    def test_stubs_do_not_leak(self):
        self.assertFalse(any(name.startswith(("vali_", "time_util")) for name in sys.modules))

    def test_upstream_files_are_unmodified(self):
        """Git blob hashes, comparable with the file listing on GitHub at each commit."""
        same = {
            "order.py": "3dd1c0163a3e2bcf1d6a13bcf299cb7cafbf8ad9",
            "order_type_enum.py": "c9d4a02da2a4ab3fcea62cb79f2364cdae043f31",
            "signal.py": "e7b95d1a5d3c99ea0b227e1fb4fe9d7df34b3057",
            "time_util.py": "911b6fa311d67854ade5aad27458844e213bda68",
        }
        changed = {
            "before": {"position.py": "215da4a1dfa1953341835572859557401a100728",
                       "vali_config.py": "4c77166202653bbbca8048032de8555859c52c64"},
            "after": {"position.py": "1317188f33df467f16705f308af31bf10aa3c86e",
                      "vali_config.py": "f515d47c1474f512a6dd12e0c3caa476cd8fdcff"},
        }
        for folder, files in changed.items():
            for name, digest in {**same, **files}.items():
                with self.subTest(folder=folder, name=name):
                    data = (FOLDER / folder / name).read_bytes().replace(b"\r\n", b"\n")
                    self.assertEqual(hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest(), digest)
