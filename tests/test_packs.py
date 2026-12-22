"""Packs are found, named once and fingerprinted, and a round says which pack it ran."""

import json
from pathlib import Path
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from loophole import validator
from loophole.chain import Chain, commitment
from loophole.packs import TARGETS, TEMPLATE, find, fingerprint, index
from loophole.validator import FINGERPRINTS, PACKS, Round, open_listing

RULE = "bitmind_before_fix"
FINDING = Path("strategies/square_video.json").read_bytes()
SALT = b"s" * 32


class PacksTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(f"test-{uuid4().hex}")
        self.addCleanup(shutil.rmtree, self.root)
        self.copy = self.root / "copy"
        shutil.copytree(TARGETS / TEMPLATE, self.copy, ignore=shutil.ignore_patterns("__pycache__"))

    def test_a_folder_with_a_pack_is_a_target_and_the_template_is_not(self):
        names = [folder.name for folder in find()]
        self.assertLessEqual({"bitmind_sn34", "reax_s1", "taoshi_sn8"}, set(names))
        self.assertNotIn(TEMPLATE, names)
        self.assertFalse(any(rule.startswith("example") for rule in PACKS))
        shutil.copytree(self.copy, self.root / TEMPLATE)
        self.assertEqual(find(self.root), [self.copy])

    def test_two_packs_with_one_rule_name_are_refused(self):
        one, two = (SimpleNamespace(__file__=name, RULES={"same": None}) for name in ("one", "two"))
        with self.assertRaisesRegex(ValueError, "same.*one.*two"):
            index([one, two])

    def test_fingerprint_ignores_line_endings_and_caches_only(self):
        first = fingerprint(self.copy)
        self.assertRegex(first, "^[0-9a-f]{64}$")
        self.assertEqual(fingerprint(TARGETS / TEMPLATE), first)
        for path in self.copy.rglob("*.py"):
            data = path.read_bytes().replace(b"\r\n", b"\n")
            path.write_bytes(data.replace(b"\n", b"\r\n"))
        (self.copy / "__pycache__").mkdir()
        (self.copy / "__pycache__/pack.pyc").write_bytes(b"x")
        self.assertEqual(fingerprint(self.copy), first)
        rule = self.copy / "after/rule.py"
        rule.rename(self.copy / "after/rule2.py")
        self.assertNotEqual(fingerprint(self.copy), first)
        (self.copy / "after/rule2.py").rename(rule)
        rule.write_bytes(rule.read_bytes() + b"\n")
        self.assertNotEqual(fingerprint(self.copy), first)

    def test_fingerprint_covers_the_code_all_packs_share(self):
        first = fingerprint(self.copy)
        with patch("loophole.packs.SHARED", self.copy / "SOURCE.md"):
            self.assertNotEqual(fingerprint(self.copy), first)

    def play(self):
        chain = Chain(self.root / uuid4().hex)
        open_listing(chain, "team", RULE, 15 * 10**9, 10**12)
        audit = Round(chain, "r", RULE, 1)
        audit.commit("A", commitment("A", SALT, FINDING))
        audit.reveal("A", SALT, FINDING)
        return audit, audit.finish()

    def test_the_report_names_the_pack_that_ran(self):
        audit, report = self.play()
        self.assertEqual(report["pack_sha256"], fingerprint(TARGETS / "bitmind_sn34"))
        saved = json.loads((audit.directory / "findings.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["pack_sha256"], report["pack_sha256"])

    def test_a_pack_updated_under_a_running_validator_is_refused(self):
        """Half old code, half new files: the report would name a pack that nobody ran."""
        self.assertEqual(set(FINGERPRINTS), set(PACKS))
        with patch.object(validator, "fingerprint", return_value="0" * 64):
            with self.assertRaisesRegex(ValueError, "restart"):
                self.play()
