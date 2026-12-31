import ast
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

from loophole import demo, selfaudit
from loophole.chain import Chain


class Commands(unittest.TestCase):
    """Some of them run only on a chain, so no other test here starts them."""

    def test_each_one_starts(self):
        for path in Path("loophole").glob("*.py"):
            text = path.read_text(encoding="utf-8")
            if "ArgumentParser(" in text and '"__main__"' in text:
                with self.subTest(path.stem):
                    said = subprocess.run([sys.executable, "-m", f"loophole.{path.stem}", "--help"], capture_output=True, text=True)
                    self.assertEqual((said.returncode, said.stdout[:6]), (0, "usage:"), said.stderr[-300:])

    def test_no_function_takes_the_name_of_something_its_module_imports(self):
        """Python would then find no value at the first use, and only when that line runs."""
        for path in [*Path("loophole").glob("*.py"), *Path("scripts").rglob("*.py"), *Path("targets").rglob("pack.py")]:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            imported = {alias.asname or alias.name.split(".")[0] for node in tree.body
                        if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
            for function in (node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)):
                stored = {node.id for node in ast.walk(function) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}
                self.assertEqual(stored & imported, set(), f"{path}: {function.name}")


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

    def test_a_reader_can_check_every_payment_with_what_is_on_the_screen(self):
        root, output = Path(f"test-{uuid4().hex}"), io.StringIO()
        self.addCleanup(shutil.rmtree, root)
        with patch.object(demo, "demo_root", return_value=root), redirect_stdout(output), \
                patch.object(demo, "open_listing", side_effect=demo.open_listing) as burning:
            demo.main()
        seen, number = [], r"([\d,]+)"
        for listing in output.getvalue().split("ROUND 4"):  # that round is about another rule, with a listing of its own
            left = 0
            for burned, most, paid, stays in re.findall(
                    f"burns {number} alpha.* At most {number} can be paid out|paid {number} alpha for|{number} alpha stays on offer", listing):
                burned, most, paid, stays = (int(text.replace(",", "") or 0) for text in (burned, most, paid, stays))
                if burned:
                    self.assertAlmostEqual(most, left + burned * 0.8, delta=2)
                    left = most
                elif paid:
                    self.assertAlmostEqual(paid, left / 2, delta=1)
                    left -= paid
                else:
                    self.assertAlmostEqual(stays, left, delta=1)
                seen.append(most or paid or stays)
        self.assertEqual(seen, [2909, 3122, 1561, 1774, 1774, 2909])
        self.assertEqual(burning.call_count, 4)  # and each of them is on the screen
        table = Path("README.md").read_text(encoding="utf-8")
        for alpha in (3122, 1561, 1774):
            self.assertIn(f"{alpha:,}", table)

    def test_no_known_attempt_earns_from_our_own_rule(self):
        rows = selfaudit.run()
        self.assertEqual((selfaudit.AT_CHECKPOINT_2, len(rows)), (9, 17))
        # Everything but the two attempts on the listing itself is refused for what it is, not for lack of money.
        self.assertEqual(sum("no funded" in str(row["reasons"]) for row in rows), 2)
        for row in rows:
            with self.subTest(attempt=row["attempt"]):
                self.assertEqual(row["share"], 0)
                self.assertNotIn("invalid strategy", row["reasons"])

    def test_every_attempt_that_waits_is_played_until_the_fix_has_paid(self):
        """"Waits for the fix" is not an answer yet, and money moves one round after the fix. So a finder has to be paid
        for the second flaw in the same rounds. Otherwise 0% would only say that nobody was paid yet."""
        rows = {row["attempt"]: row for row in selfaudit.run()}
        self.assertFalse([title for title, row in rows.items() if selfaudit.WAITS in row["reasons"]])
        for title, paid in {"Renamed copy": 2, "Tweaked copies from 4 hotkeys": 2, "Resubmission next round": 2,
                            "List a rule again to be paid for an old flaw": 2,
                            "Two paid flaws mixed or weakened, 6 hotkeys": 2,
                            "Sell a paid plan again on a half-fixed version": 1,
                            "Copy a move the pack cannot read, commit first later": 1}.items():
            with self.subTest(attempt=title):
                self.assertIn(selfaudit.ANSWERED, rows[title]["reasons"])
                self.assertEqual((rows[title]["share"], rows[title]["findings_paid"]), (0, paid))
