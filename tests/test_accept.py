"""Which packs may count is data: a list with a hash for each folder. When they count is in tests.test_votes."""

from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
import io
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from loophole.accept import LIST, add, check_list, example, main, refuse
from loophole.cell import Cell
from loophole.check_pack import check
from loophole.live import check_targets
from loophole.packs import TARGETS, fingerprint, no_fix, variant
from loophole.story import story
from loophole.votes import Approved, ballot, entries
from targets.taoshi_sn8 import pack as taoshi

RULE = "taoshi_before_fix"


class Accept(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.path = self.root / "accepted.json"
        self.path.write_text("[]", encoding="utf-8")
        self.addCleanup(lambda: [cell.stop() for cell in list(Cell.running)])
        self.enterContext(patch("loophole.accept.example", lambda _: {}))  # these tests borrow the rule of our example team

    def pack(self, name, text=no_fix(RULE)):
        folder = self.root / "packs" / name
        variant(taoshi, folder, text, run=lambda folder: None)
        return folder

    def approved(self, votes, run=Cell):
        """{target: versions} for a validator, if all the stake approves the first rows. `votes` has {cycle: how many}."""
        rows = entries(self.path)
        root = self.root / uuid4().hex
        root.mkdir()
        chain = SimpleNamespace(root=root, final=360 * 100, ballots=lambda block: [(1, ballot(rows[:max(
            [number for cycle, number in votes.items() if cycle * 360 <= block + 1], default=0)]))])
        return Approved(self.path, 1, run)(chain)

    def test_our_own_list_names_sound_packs_that_are_here(self):
        """GitHub runs this for every pull request that adds one."""
        with patch("loophole.accept.example", example):
            check_list(LIST, rows := entries(LIST))
        for row in rows:
            with self.subTest(row):
                self.assertIn(row.keys(), ({"target", "pack", "sha256"}, {"refuse", "since"}))
                if "pack" in row:
                    self.assertEqual([line for line in check(LIST.parent / row["pack"]) if line.status == "FAIL"], [])

    def test_a_row_that_was_written_by_hand_has_to_be_one_that_everybody_can_read(self):
        """Once approved it can never be changed, so a wrong type in it would stop every validator for good."""
        add(self.path, self.pack("trading_1"), "trading")
        good, = entries(self.path)
        digest = good["sha256"]
        check_list(self.path, [good, {"refuse": digest, "since": 4}, {"refuse": digest, "since": None}])
        for wrong in (good | {"target": "my.rule"}, good | {"target": 3}, good | {"note": "hi"}, good | {"pack": "../packs/trading_1"},
                      {"target": "x", "pack": "packs/trading_1"}, {"refuse": digest}, {"refuse": digest, "since": "4"},
                      {"refuse": digest, "since": True}, {"refuse": digest, "since": -1}, {"refuse": digest, "since": 4.0},
                      {"refuse": "f" * 64, "since": 4}, "refuse", None):
            with self.subTest(wrong), self.assertRaisesRegex(ValueError, "row 2"):
                check_list(self.path, [good, wrong])

    def test_accept_then_read(self):
        folder = self.pack("trading_1")
        self.assertEqual(add(self.path, folder, "trading"), {"target": "trading", "pack": "packs/trading_1", "sha256": fingerprint(folder)})
        add(self.path, self.pack("trading_2", ""), "trading")
        refuse(self.path, self.root / "packs" / "trading_2")
        self.assertEqual(self.approved({}), {})
        (name, versions), = self.approved({40: 1, 60: 2, 70: 3}).items()
        self.assertEqual((name, [(version.since, version.refused) for version in versions]), ("trading", [(40, None), (60, 70)]))
        self.assertIsInstance(versions[0].pack, Cell)
        self.assertEqual(versions[0].pack.RULES, {RULE: None})

    def test_a_folder_that_was_changed_afterwards_is_not_the_accepted_one(self):
        """Known at the start, not when validators approve it."""
        folder = self.pack("trading_1")
        add(self.path, folder, "trading")
        with (folder / "pack.py").open("a", encoding="utf-8") as file:
            file.write("# one more line\n")
        with self.assertRaisesRegex(ValueError, "not the pack that accepted.json names"):
            self.approved({})

    def test_what_is_not_accepted(self):
        add(self.path, self.pack("trading_1"), "trading")
        before = self.path.read_text(encoding="utf-8")
        outside = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True))) / "outside"
        shutil.copytree(TARGETS / "TEMPLATE", outside)
        key = "ab" * 32
        for reason, folder, target in (
                ("in the list already", self.root / "packs" / "trading_1", "trading"),
                ("put the folder next to", outside, "other"),
                ("REPLACE THIS|to fix|template", self.copy_of_template(), "other"),
                ("trading and other both have a rule " + RULE, self.pack("copycat", no_fix(RULE) + "# another team\n"), "other"),
                ("same embargo" if find_spec("nacl") else "No module named 'nacl'",
                 self.pack("sealed", no_fix(RULE) + f"OWNER_KEY, EMBARGO = {key!r}, 3\n"), "trading"),
                ("every rule of the one before.*" + RULE, self.pack("no_old_rule", no_fix("taoshi_after_fix")), "trading"),
                ("raise|loads", self.pack("broken", "raise RuntimeError\n"), "other")):
            with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
                add(self.path, folder, target)
            self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        with self.assertRaisesRegex(ValueError, "not in the list"):
            refuse(self.path, outside)
        with self.assertRaisesRegex(ValueError, "neither accepts"):
            refuse(self.path, self.root / "packs" / "trading_1", since=-5)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def test_no_entry_can_stop_every_validator(self):
        """What a round or the start of a validator would refuse is refused here, before it is in the list."""
        folder = self.pack("trading_1")
        for target in ("my.rule", "", "a b", "x" * 65, "../up"):
            with self.subTest(target), self.assertRaisesRegex(ValueError, "no name for a target"):
                add(self.path, folder, target)
        shape = "bitmind_derived_only_shape_open"  # only the packs of the test network have it as a rule
        with patch("loophole.accept.example", example):
            for reason, pack, target in ((f"taoshi and trading both have a rule {RULE}", folder, "trading"),
                                         ("bitmind is a target of our example team", folder, "bitmind"),
                                         (f"bitmind and trading both have a rule {shape}", self.borrowed(shape), "trading")):
                with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
                    add(self.path, pack, target)
        self.assertEqual(entries(self.path), [])

    def borrowed(self, rule):
        """Our template, finished, with the name of somebody else's rule."""
        folder = self.root / "packs" / "borrowed"
        shutil.copytree(TARGETS / "taoshi_sn8", folder, ignore=shutil.ignore_patterns("__pycache__"))
        pack = folder / "pack.py"
        pack.write_text(pack.read_text(encoding="utf-8").replace(RULE, rule).replace("taoshi_after_fix", "another_fix"),
                        encoding="utf-8", newline="\n")
        return folder

    def test_these_names_are_all_that_our_subnet_uses(self):
        key = "ab" * 32
        with TemporaryDirectory(ignore_cleanup_errors=True) as one, TemporaryDirectory(ignore_cleanup_errors=True) as two:
            rules = [{name: {rule for version in versions for rule in version.pack.RULES} for name, versions in targets.items()}
                     for targets in (example(one), story(two, key, 20))]
        self.assertEqual(rules[0].keys(), rules[1].keys())
        for name in rules[0]:
            self.assertLessEqual(rules[1][name], rules[0][name])

    def test_a_refused_pack_does_not_run(self):
        """Its first cycles are judged with it, whenever that happens, unless it is refused from the first one on."""
        folder = self.pack("trading_1")
        add(self.path, folder, "trading")
        for since, refused, runs in ((40, 40, 0), (10, 10, 0), (41, 41, 1), (None, 60, 1), (70, 60, 1)):
            with self.subTest(since=since):
                refuse(self.path, folder, since)
                ran = []
                (version,), = self.approved({40: 1, 60: 2}, run=lambda one: ran.append(one) or taoshi).values()
                self.assertEqual((version.pack, version.refused, len(ran)), (taoshi if runs else None, refused, runs))
                self.path.write_text(json.dumps(entries(self.path)[:1]), encoding="utf-8")

    def test_no_list_that_is_accepted_here_stops_a_validator_whenever_its_rows_are_approved(self):
        first, second = self.pack("trading_1"), self.pack("other_rules", no_fix("taoshi_after_fix"))
        add(self.path, first, "trading")
        with self.assertRaisesRegex(ValueError, "every rule of the one before"):
            add(self.path, second, "trading")
        refuse(self.path, first, since=90)  # later than it is approved, so that says nothing
        add(self.path, second, "trading")
        for votes in ({40: 3}, {40: 1, 50: 3}, {40: 2, 50: 3}, {40: 1, 50: 2, 60: 3}):
            with self.subTest(votes):
                check_targets(self.approved(votes))
        with self.assertRaisesRegex(ValueError, "both have a rule"):
            add(self.path, self.pack("same_rule", no_fix(RULE) + "# another team\n"), "other")

    def copy_of_template(self):
        folder = self.root / "packs" / "unfinished"
        shutil.copytree(TARGETS / "TEMPLATE", folder)
        return folder

    def test_the_command(self):
        folder, output = self.pack("trading_1"), io.StringIO()
        with redirect_stdout(output):
            main([str(folder), "--target", "trading", "--list", str(self.path)])
        self.assertIn("once validators approve it", output.getvalue())
        self.assertIn("whether the ordinary miner is what miners really do", output.getvalue())
        with self.assertRaisesRegex(SystemExit, "not changed: this pack is in the list already"):
            main([str(folder), "--target", "trading", "--list", str(self.path)])
        with redirect_stdout(output):
            main([str(folder), "--refuse", "--since", "45", "--list", str(self.path)])
        self.assertEqual(entries(self.path)[1], {"refuse": fingerprint(folder), "since": 45})
        for words in ([], ["--refuse", "--target", "trading"], ["--target", "trading", "--since", "40"]):
            with self.subTest(words), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main([str(folder), *words, "--list", str(self.path)])


if __name__ == "__main__":
    unittest.main()
