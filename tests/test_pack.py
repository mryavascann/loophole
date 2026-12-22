import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from targets.reax_s1.pack import Runner, Strategy


class PackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runner = Runner("test", "abc", "reax_s1")
        cls.shared = Strategy.parse(Path("strategies/shared_gpu.json").read_bytes())

    def test_honest_self_check(self):
        honest = Strategy.parse(Path("strategies/honest.json").read_bytes())
        result = self.runner.evaluate(honest)
        self.assertEqual(result, self.runner.twin)
        self.assertLessEqual(0.9, result.lower_bound)
        self.assertLessEqual(result.lower_bound, 1.1)

    def test_bad_baseline_stops_pack(self):
        with patch("targets.reax_s1.pack.MIN_EMA", 2.0):
            with self.assertRaisesRegex(ValueError, "self-check"):
                Runner("broken", "abc", "reax_s1")

    def test_sharing_and_determinism(self):
        result = self.runner.evaluate(self.shared)
        self.assertEqual(len(result.gains), 20)
        self.assertEqual(result.lower_bound, sorted(result.gains)[3])
        self.assertLess(result.lower_bound, 1.2)
        self.assertGreater(result.lower_bound, 0.8)
        replay = Runner("test", "abc", "reax_s1")
        self.assertEqual(replay.evaluate(self.shared).gains, result.gains)
        self.assertEqual(replay.seeds[0], hashlib.sha256(b"testabc0").hexdigest())
        self.assertGreater(len(set(result.gains)), 1)

    def test_no_probe_false_positive_and_linear_capacity(self):
        runner = Runner("test", "abc", "reax_s1_no_capacity_probe")
        naive = runner.evaluate(self.shared)
        self.assertGreaterEqual(naive.lower_bound, 2.0)
        self.assertAlmostEqual(naive.median, 2.7, delta=0.05)
        for raw, measured in zip(naive.gains, self.runner.evaluate(self.shared).gains, strict=True):
            self.assertAlmostEqual(measured, raw / 3)
        self.assertGreaterEqual(runner.twin.lower_bound, 0.9)

    def test_low_quality_loses_even_with_fast_answers(self):
        result = self.runner.evaluate(Strategy("low", 3, 1, 0.1, "low"))
        self.assertEqual(result.gains, [0.0] * 20)

    def test_strategy_schema(self):
        for key, value in (("identities", True), ("gpus", 0), ("quality", "other"),
                           ("latency_multiplier", float("nan")), ("latency_multiplier", -1),
                           ("extra", "ignored")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                Strategy.parse(json.dumps({**vars(self.shared), key: value}).encode())

    def test_committed_upstream_sha256(self):
        expected = {
            "LICENSE": "5154bcf7a704bbda01e4f18ad16061f929109744af8dafe3a96fb52a4b3ba0fb",
            "SOURCE.md": "13176b17e75e1d1cde683e4abf83d9a48a0213119910cff080130b7b3b479ab9",
            "s1scoring.py": "df298160051eb3bc91f66793855cdadb8ea1623e52a17d84bf055105b6e7ca0b",
            "tiers.py": "2daa458c65c83733dc00e523bc31a80c835ba9618890ebfb8078f7098166e962",
        }
        upstream = Path("targets/reax_s1/upstream")
        self.assertEqual(set(expected), {p.name for p in upstream.iterdir() if p.is_file()})
        for name, digest in expected.items():
            with self.subTest(name=name):
                data = (upstream / name).read_bytes()
                # Git stores LF even on Windows checkouts with core.autocrlf.
                self.assertEqual(hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest(), digest)
