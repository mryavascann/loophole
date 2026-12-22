from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch
from uuid import uuid4

from loophole import demo, selfaudit
from loophole.chain import Chain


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
                         [["accepted", "pending", "pending", "pending"], ["rejected"] * 2,
                          ["rejected"] * 2, ["rejected"]])
        # No fix is known: the first finding takes half of the budget, the second waits.
        self.assertEqual(reports[0]["weights"], {"owner": 0.0, "miner-1": 1.0, "miner-2": 0.0,
                                                 "copycat-1": 0.0, "copycat-2": 0.0})
        # The fix tells them apart, so miner-2 is paid before the round judges anything new.
        self.assertEqual([(claim["hotkey"], claim["round_id"], len(claim["paid_for"])) for claim in reports[1]["settled"]],
                         [("miner-2", "round-1", 1)])
        self.assertEqual(reports[1]["weights"]["miner-2"], 1)
        rows = [json.loads(line) for line in (root / "weights.jsonl").read_text(encoding="utf-8").splitlines()]
        paid = [sum(dict(zip(row["uids"], row["weights"])).get(uid, 0) for row in rows) * Chain.slot / 10**9
                for uid in range(1, 5)]
        self.assertEqual([round(alpha) for alpha in paid], [1455, 727, 0, 0])
        self.assertEqual([r["weights"]["owner"] for r in reports], [0, 0, 1, 1])
        for finding in reports[2]["findings"]:
            self.assertGreaterEqual(finding["lower_bound"], 1.2)
            self.assertIn("ledger", finding["reason"])

    def test_no_known_attempt_earns_from_our_own_rule(self):
        rows = selfaudit.run()
        self.assertEqual((selfaudit.AT_CHECKPOINT_2, len(rows)), (9, 14))
        # Everything but the two attempts on the listing itself is refused for what it is, not for lack of money.
        self.assertEqual(sum("no funded" in str(row["reasons"]) for row in rows), 2)
        for row in rows:
            with self.subTest(attempt=row["attempt"]):
                self.assertEqual(row["share"], 0)
                self.assertNotIn("invalid strategy", row["reasons"])
