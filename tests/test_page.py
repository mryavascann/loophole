"""The page runs a pack of this repository in the visitor's browser. Here the same lines run without a browser."""

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parent.parent
PAGE = (ROOT / "docs/index.html").read_text(encoding="utf-8")
ASKED = {"480p": [854, 480], "720p": [1280, 720], "1080p": [1920, 1080]}


class Page(unittest.TestCase):
    def replay(self, *plans):
        """What the page would show for these plans, from only the files that it fetches."""
        names = json.loads(re.search(r'\.\.\.(\[.*?\])\.map', PAGE).group(1))
        files = ["common.py", *(f"bitmind_sn34/{name}" for name in names)]
        rules = [rule for rule, _ in json.loads(re.search(r"const RULES = (\[.*\]);", PAGE).group(1))]
        code = re.search(r"runPython\(`(.*?)\nreplay`\)", PAGE, re.S).group(1)
        with TemporaryDirectory() as folder:
            for name in files:
                target = Path(folder, "targets", name)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / "targets" / name, target)
            code = code.replace('"/repo"', repr(folder)) + f"\nfor plan in {plans!r}: print(replay(json.dumps(plan), 'ab' * 32, {rules!r}))"
            told = subprocess.run([sys.executable, "-I", "-B", "-c", code], cwd=folder, capture_output=True, text=True, timeout=60)
        self.assertEqual(told.returncode, 0, told.stderr)
        return [json.loads(line) for line in told.stdout.splitlines()]

    def test_a_visitor_can_break_the_rule_as_released_and_not_the_fixed_one(self):
        asked, square, wrong = self.replay(*({"name": "yours", "deliver": deliver} for deliver in
                                             (ASKED, dict.fromkeys(ASKED, [640, 640]), dict.fromkeys(ASKED, [0, 640]))))
        self.assertEqual(asked, {"bitmind_before_fix": 1, "bitmind_after_fix": 1})
        self.assertGreater(square["bitmind_before_fix"], 3)
        self.assertLess(square["bitmind_after_fix"], 1.2)
        self.assertEqual(wrong, {"refused": "a frame is [width, height] in positive integers"})

    def test_what_the_page_shows_is_in_the_repository(self):
        for name in re.findall(r'(?:src|href|poster)="((?:images|media)/[^"]+)"', PAGE):
            self.assertTrue((ROOT / "docs" / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
