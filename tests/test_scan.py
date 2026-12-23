"""The free scan a team runs in its own repository on every change of its rule."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import re
import shutil
import unittest
from unittest.mock import patch
from uuid import uuid4

from loophole.packs import TARGETS, TEMPLATE, fingerprint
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
        self.assertIn("| example_after_fix | 9 | 1.00 | nothing found |", text)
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

    def test_a_harmless_change_passes_and_says_that_the_pack_is_behind(self):
        """A listing names the hash of a pack that others can read. The scan's own copy is gone when it ends."""
        self.live.write_bytes((self.pack / "after/rule.py").read_bytes() + b"\n# a comment\n")
        code, text = self.scan("--with", f"{self.live}=after/rule.py")
        self.assertEqual(code, 0, text)
        self.assertIn(f"{self.live}` as `after/rule.py", text)
        self.assertNotIn("Pack hash", text)
        self.assertIn("Copy your present files into the pack", text)
        self.live.write_bytes((self.pack / "after/rule.py").read_bytes())
        self.assertIn(f"Pack hash `{fingerprint(self.pack)}`", self.scan("--with", f"{self.live}=./after/rule.py")[1])

    def test_without_files_it_says_whose_copy_was_tried(self):
        self.assertIn("the copies inside the pack", self.scan()[1])

    def test_what_the_pack_check_finds_counts_too(self):
        """A file with ten copies is on no list, and check_pack still finds that it pays."""
        pack = self.pack / "pack.py"
        text = pack.read_text(encoding="utf-8")
        for old, new in (("self.copies <= 5", "self.copies <= 10"), ("from 1 to 5", "from 1 to 10"), ("(1, 2, 3)):", "(1,)):")):
            self.assertEqual(text.count(old), 1, old)
            text = text.replace(old, new)
        for name, value in (("RULES", "{'open_rule': None}"), ("FOLDERS", "{'open_rule': 'before'}"), ("EXAMPLES", "{}")):
            text, count = re.subn(rf"(?m)^{name} = .*", f"{name} = {value}", text)
            self.assertEqual(count, 1, name)
        pack.write_text(text, encoding="utf-8")
        code, text = self.scan()
        self.assertEqual(code, 1, text)
        self.assertIn("copies = 1e1", text)

    def test_a_pack_may_lie_anywhere_and_have_any_name(self):
        dashed = self.root / "team-pack"
        shutil.copytree(self.pack, dashed)
        self.live.write_bytes((self.pack / "after/rule.py").read_bytes())
        self.pack = dashed
        self.assertEqual(self.scan("--with", f"{self.live}=after/rule.py")[0], 0)
        self.assertEqual(self.scan()[0], 0)

    def test_a_rule_that_does_not_even_load_is_not_called_a_hole(self):
        self.live.write_text("def broken(:")
        code, text = self.scan("--with", f"{self.live}=after/rule.py")
        self.assertEqual(code, 2, text)
        self.assertIn("SyntaxError", text)

    def test_a_rule_that_ends_the_program_is_not_called_clean(self):
        with self.live.open("w") as file:
            file.write((self.pack / "after/rule.py").read_text(encoding="utf-8") + "\nraise SystemExit(0)\n")
        code, text = self.scan("--with", f"{self.live}=after/rule.py")
        self.assertEqual(code, 2, text)
        self.assertIn("SystemExit", text)

    def test_a_broken_pack_is_not_called_clean(self):
        with (self.pack / "after/rule.py").open("a") as file:
            file.write("\n# edited by hand\n")
        code, text = self.scan()
        self.assertEqual(code, 2, text)
        self.assertIn("after/rule.py", text)

    def test_wrong_arguments_are_refused(self):
        for args in (["--with", "nonsense"], ["--with", f"{self.live}=after/rule.py"],
                     ["--with", f"{self.pack / 'pack.py'}=after/nowhere.py"], ["--with", f"{self.pack / 'pack.py'}=../x.py"],
                     ["--with", f"{self.pack / 'pack.py'}=pack.py"],  # the pack itself is loaded before the copy
                     ["--with", f"{self.pack / 'pack.py'}={(self.pack / 'after/rule.py').resolve()}"]):
            with self.subTest(args=args), self.assertRaises(SystemExit), patch("sys.stderr", io.StringIO()):
                self.scan(*args)


if __name__ == "__main__":
    unittest.main()
