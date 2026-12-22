from contextlib import redirect_stdout
from hashlib import sha256
import io
import json
from pathlib import Path
import shutil
import unittest
from uuid import uuid4

from loophole.chain import Chain
from loophole.validator import Round, dominated, run_round, same_finding


FINDING = Path("strategies/square_video.json")
COPY = Path("strategies/square_video_copy.json")
RULE = "bitmind_before_fix"


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        # Inherit the checkout's permissions on Windows (Python 3.13 sets
        # a private ACL on TemporaryDirectory that can exclude a sandbox).
        self.root = Path(f"test-{uuid4().hex}")
        self.root.mkdir()
        self.addCleanup(shutil.rmtree, self.root)
        self.chain = Chain(self.root)
        self.output = io.StringIO()
        self.enterContext(redirect_stdout(self.output))

    def test_miners_and_persistent_ledger(self):
        report = run_round(self.chain, "first", RULE, {"A": FINDING, "B": COPY})
        first, second = report["findings"]
        self.assertEqual((first["hotkey"], first["decision"]), ("A", "accepted"))
        self.assertEqual(second["block"], first["block"] + 1)
        self.assertEqual(second["decision"], "duplicate")
        self.assertNotEqual(first["strategy_hash"], second["strategy_hash"])
        self.assertGreaterEqual(second["lower_bound"], 1.2)
        self.assertEqual(report["weights"], {"owner": 0.0, "A": 1.0, "B": 0.0})
        saved = json.loads((self.root / "first/findings.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, report)
        self.assertEqual(len(saved["seeds"]), 20)
        again = run_round(Chain(self.root), "second", RULE, {"A": FINDING})
        self.assertIn("ledger", again["findings"][0]["reason"])
        self.assertEqual(again["weights"], {"owner": 1.0, "A": 0.0})
        ledger = json.loads((self.root / "ledger.json").read_text(encoding="utf-8"))
        self.assertEqual(len(ledger), 1)
        lines = (self.root / "weights.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[0])["weights"], [0.0, 1.0, 0.0])

    def test_worlds_do_not_exist_until_commitments_close(self):
        audit = Round(self.chain, "late", RULE, 1)
        before = self.chain.block_hash
        audit.commit("A", sha256(b"{}").hexdigest())
        self.assertNotEqual(self.chain.block_hash, before)
        report = audit.finish()
        self.assertGreater(report["block"], report["findings"][0]["block"])

    def test_invalid_and_missing_reveals_do_not_earn_weight(self):
        audit = Round(self.chain, "invalid", RULE, 2)
        for key in ("A", "B"):
            audit.commit(key, sha256(b"{}").hexdigest())
        audit.reveal("A", b"{}")
        report = audit.finish()
        self.assertEqual([row["reason"] for row in report["findings"]],
                         ["invalid strategy", "missing reveal"])
        self.assertEqual(report["weights"], {"owner": 1.0, "A": 0, "B": 0})

    def test_deadline_and_hash_mismatch(self):
        audit = Round(self.chain, "bad", RULE, 2)
        data = FINDING.read_bytes()
        digest = sha256(data).hexdigest()
        audit.commit("A", digest)
        with self.assertRaises(ValueError):
            audit.reveal("A", data)
        audit.commit("B", digest)
        with self.assertRaises(ValueError):
            audit.commit("C", digest)
        audit.reveal("B", data)
        audit.reveal("A", data + b" ")
        result = audit.finish()
        self.assertIn("hash mismatch", result["findings"][0]["reason"])
        self.assertEqual(result["weights"], {"owner": 0.0, "A": 0.0, "B": 1.0})

    def test_variants_of_one_finding_pay_once(self):
        """Commit order decides, reveal order does not, and a tweaked copy earns nothing."""
        audit = Round(self.chain, "split", RULE, 3)
        data = FINDING.read_bytes()
        variant = json.dumps({**json.loads(data), "width": 656, "height": 624}).encode()
        files = {"Z": data, "A": COPY.read_bytes(), "C": variant}
        for key, body in files.items():
            audit.commit(key, sha256(body).hexdigest())
        for key, body in reversed(files.items()):
            audit.reveal(key, body)
        report = audit.finish()
        self.assertEqual(report["weights"], {"owner": 0.0, "Z": 1.0, "A": 0.0, "C": 0.0})

    def test_same_finding_rules(self):
        old = [2.0] * 20
        self.assertTrue(dominated([2.1] * 16 + [9.0] * 4, old))
        self.assertFalse(dominated([2.1] * 15 + [9.0] * 5, old))
        self.assertTrue(same_finding([9.0] * 20, True, old, True))
        self.assertFalse(same_finding(old, False, old, True))
        self.assertTrue(same_finding(old, False, old, False))
        self.assertTrue(same_finding(old, None, old, None))
        self.assertFalse(same_finding([3.0] * 20, None, old, None))
