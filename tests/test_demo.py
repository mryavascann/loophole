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
        self.assertEqual([f["decision"] for r in reports for f in r["findings"]],
                         ["accepted", "duplicate", "rejected", "rejected", "rejected"])
        self.assertEqual(reports[0]["weights"], {"owner": 0.0, "finder": 1.0, "copycat": 0.0})
        self.assertEqual([r["weights"]["owner"] for r in reports[1:]], [1.0] * 3)
        self.assertIn("ledger", reports[2]["findings"][0]["reason"])

    def test_no_known_attempt_earns_from_our_own_rule(self):
        for row in selfaudit.run():
            with self.subTest(attempt=row["attempt"]):
                self.assertEqual(row["share"], 0)
