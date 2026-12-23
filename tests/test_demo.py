from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import re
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
                         [["unread"], ["pending"], ["rejected"], ["rejected"]])
        text = output.getvalue()
        # The team's own list finds one hole. After it is closed, the same list looks clean.
        self.assertEqual(re.findall(r"(\d+) plans tried.* That is (above|below)", text),
                         [("27", "above"), ("27", "below"), ("729", "above")])
        # The miner's move waited for the pack, so it is settled before the copycat is judged.
        self.assertEqual([(claim["hotkey"], claim["round_id"]) for r in reports for claim in r["settled"]],
                         [("miner-1", "round-1")])
        self.assertEqual([r["weights"].get("miner-1", 0) for r in reports], [0, 1, 0, 0])
        self.assertEqual([r["weights"]["owner"] for r in reports], [1, 0, 1, 1])
        rows = [json.loads(line) for line in (root / "weights.jsonl").read_text(encoding="utf-8").splitlines()]
        paid = [sum(dict(zip(row["uids"], row["weights"])).get(uid, 0) for row in rows) * Chain.slot / 10**9
                for uid in range(1, 4)]
        self.assertEqual([round(alpha) for alpha in paid], [1561, 0, 0])
        self.assertIn("1,774 alpha stays on offer", text)

    def test_no_known_attempt_earns_from_our_own_rule(self):
        rows = selfaudit.run()
        self.assertEqual((selfaudit.AT_CHECKPOINT_2, len(rows)), (9, 16))
        # Everything but the two attempts on the listing itself is refused for what it is, not for lack of money.
        self.assertEqual(sum("no funded" in str(row["reasons"]) for row in rows), 2)
        for row in rows:
            with self.subTest(attempt=row["attempt"]):
                self.assertEqual(row["share"], 0)
                self.assertNotIn("invalid strategy", row["reasons"])
