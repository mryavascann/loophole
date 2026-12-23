"""The free scan a team runs in its own repository on every change of its rule."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch
from uuid import uuid4

from loophole.packs import TARGETS, TEMPLATE
from loophole.scan import main


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(f"test-{uuid4().hex}")
        self.addCleanup(shutil.rmtree, self.root)
        # A team's repository: its live rule file, and the pack it made from our template.
        self.pack = self.root / "team_pack"
        shutil.copytree(TARGETS / TEMPLATE, self.pack, ignore=shutil.ignore_patterns("__pycache__"))
        for path in self.pack.rglob("*"):
            if path.is_file():
                path.write_bytes(path.read_bytes().replace(b"REPLACE THIS", b"This is"))
        self.live = self.root / "reward.py"
        self.summary = self.root / "summary.md"
        self.enterContext(patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": str(self.summary)}))

    def scan(self, *args):
        output = io.StringIO()
        with redirect_stdout(output):
            code = main([str(self.pack), *args])
        return code, output.getvalue()

    def test_a_clean_rule_passes_and_says_what_was_not_tried(self):
        code, text = self.scan()
        self.assertEqual(code, 0, text)
        self.assertIn("| example_after_fix | 9 |", text)
        self.assertNotIn("example_before_fix", text)  # only the rule that is live now
        self.assertIn("not on that list", text)
        self.assertEqual(self.summary.read_text(encoding="utf-8").strip(), text.strip())

    def test_a_change_that_opens_a_hole_fails_and_shows_the_strategy(self):
        self.live.write_bytes((self.pack / "before/rule.py").read_bytes())
        before = {path: path.read_bytes() for path in self.pack.rglob("*") if path.is_file()}
        code, text = self.scan("--with", f"{self.live}=after/rule.py")
        self.assertEqual(code, 1, text)
        strategy = json.loads(next(line for line in text.splitlines() if line.startswith("{")))
        self.assertEqual(strategy["copies"], 3)
        self.assertEqual({path: path.read_bytes() for path in before}, before)  # the team's pack is not edited

    def test_a_harmless_change_passes_without_touching_the_recorded_hash(self):
        self.live.write_bytes((self.pack / "after/rule.py").read_bytes() + b"\n# a comment\n")
        code, text = self.scan("--with", f"{self.live}=after/rule.py")
        self.assertEqual(code, 0, text)

    def test_a_broken_pack_is_not_called_clean(self):
        with (self.pack / "after/rule.py").open("a") as file:
            file.write("\n# edited by hand\n")
        code, text = self.scan()
        self.assertEqual(code, 2, text)
        self.assertIn("after/rule.py", text)

    def test_wrong_arguments_are_refused(self):
        for args in (["--with", "nonsense"], ["--with", f"{self.live}=after/rule.py"],
                     ["--with", f"{self.pack / 'pack.py'}=after/nowhere.py"], ["--with", f"{self.pack / 'pack.py'}=../x.py"]):
            with self.subTest(args=args), self.assertRaises(SystemExit), patch("sys.stderr", io.StringIO()):
                self.scan(*args)


if __name__ == "__main__":
    unittest.main()
