from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch
from uuid import uuid4

from loophole import demo, selfaudit


class DemoTests(unittest.TestCase):
    def test_demo_story(self):
        root = Path(f"test-{uuid4().hex}")
        self.addCleanup(shutil.rmtree, root)
        output = io.StringIO()
        with patch.object(demo, "demo_root", return_value=root), redirect_stdout(output):
            demo.main()
        reports = [json.loads((root / f"round-{n}/findings.json").read_text(encoding="utf-8"))
                   for n in range(1, 5)]
        self.assertEqual([[f["decision"] for f in r["findings"]] for r in reports],
                         [["accepted", "accepted", "duplicate", "duplicate"], ["rejected"] * 2,
                          ["rejected"] * 2, ["rejected"]])
        self.assertEqual(reports[0]["weights"], {"owner": 0.0, "miner-1": 0.5, "miner-2": 0.5,
                                                 "copycat-1": 0.0, "copycat-2": 0.0})
        first, second = (f["paid_for"] for f in reports[0]["findings"][:2])
        self.assertEqual((len(first), len(second), first == second), (1, 1, False))
        self.assertEqual([r["weights"]["owner"] for r in reports[1:]], [1.0] * 3)
        for finding in reports[2]["findings"]:
            self.assertGreaterEqual(finding["lower_bound"], 1.2)
            self.assertIn("ledger", finding["reason"])

    def test_no_known_attempt_earns_from_our_own_rule(self):
        rows = selfaudit.run()
        self.assertEqual(len(rows), 9)
        for row in rows:
            with self.subTest(attempt=row["attempt"]):
                self.assertEqual(row["share"], 0)
                self.assertNotIn("invalid strategy", row["reasons"])
