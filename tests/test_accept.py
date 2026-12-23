"""Which packs count is data: a list with a hash for each folder."""

from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
import io
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from loophole.accept import LIST, add, approve, entries, example, main, read_list, refuse
from loophole.cell import Cell
from loophole.check_pack import check
from loophole.live import Cycle, story
from loophole.packs import TARGETS, fingerprint, no_fix, variant
from targets.taoshi_sn8 import pack as taoshi
from tests.test_live import History, Live as Base

RULE = "taoshi_before_fix"
TRIM = Path("strategies/fee_trim.json").read_bytes()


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

    def test_our_own_list_names_sound_packs_that_are_here(self):
        """GitHub runs this for every pull request that adds one."""
        with patch("loophole.accept.example", example):
            approve(LIST, entries(LIST))
        for name, versions in read_list().items():
            for version in versions:
                if version.runs:
                    with self.subTest(name, pack=version.pack.__file__):
                        self.assertEqual([line for line in check(version.pack.folder) if line.status == "FAIL"], [])
        self.assertEqual({key for entry in entries(LIST) for key in entry} - {"target", "pack", "sha256", "since", "refused"}, set())

    def test_accept_then_read(self):
        folder = self.pack("trading_1")
        entry = add(self.path, folder, "trading", 40)
        self.assertEqual(entry, {"target": "trading", "pack": "packs/trading_1", "sha256": fingerprint(folder), "since": 40,
                                 "refused": None})
        add(self.path, self.pack("trading_2", ""), "trading", 60)
        refuse(self.path, self.root / "packs" / "trading_2", 70)
        (name, versions), = read_list(self.path).items()
        self.assertEqual((name, [(version.since, version.refused) for version in versions]), ("trading", [(40, None), (60, 70)]))
        self.assertIsInstance(versions[0].pack, Cell)
        self.assertEqual(versions[0].pack.RULES, {RULE: None})

    def test_a_folder_that_was_changed_afterwards_is_not_the_accepted_one(self):
        folder = self.pack("trading_1")
        add(self.path, folder, "trading", 40)
        with (folder / "pack.py").open("a", encoding="utf-8") as file:
            file.write("# one more line\n")
        with self.assertRaisesRegex(ValueError, "not the pack that accepted.json names"):
            read_list(self.path)

    def test_what_is_not_accepted(self):
        add(self.path, self.pack("trading_1"), "trading", 40)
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
                add(self.path, folder, target, 50)
            self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        with self.assertRaisesRegex(ValueError, "not in the list"):
            refuse(self.path, outside, 50)

    def test_no_entry_can_stop_every_validator(self):
        """What a round or the start of a validator would refuse is refused here, before it is in the list."""
        folder = self.pack("trading_1")
        for target in ("my.rule", "", "a b", "x" * 65, "../up"):
            with self.subTest(target), self.assertRaisesRegex(ValueError, "no name for a target"):
                add(self.path, folder, target, 50)
        shape = "bitmind_derived_only_shape_open"  # only the packs of the test network have it as a rule
        with patch("loophole.accept.example", example):
            for reason, pack, target in ((f"taoshi and trading both have a rule {RULE}", folder, "trading"),
                                         ("bitmind is a target of our example team", folder, "bitmind"),
                                         (f"bitmind and trading both have a rule {shape}", self.borrowed(shape), "trading")):
                with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
                    add(self.path, pack, target, 50)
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
        folder = self.pack("trading_1")
        add(self.path, folder, "trading", 40)
        for since, runs in ((40, 0), (10, 0), (41, 1)):  # its first cycles are judged with it, whenever that happens
            with self.subTest(since=since):
                refuse(self.path, folder, since)
                ran = []
                (version,), = read_list(self.path, run=lambda one: ran.append(one) or taoshi).values()
                self.assertEqual((version.pack, version.refused, len(ran)), (taoshi if runs else None, since, runs))

    def test_no_refusal_leaves_a_list_that_stops_every_validator(self):
        first, second = self.pack("trading_1"), self.pack("other_rules", no_fix("taoshi_after_fix"))
        add(self.path, first, "trading", 40)
        for since, target, reason in ((45, "trading", "every rule of the one before"), (30, "other", "both have a rule")):
            with self.subTest(target):
                refuse(self.path, first, since)
                again = second if target == "trading" else self.pack("same_rule", no_fix(RULE) + "# another team\n")
                add(self.path, again, target, 50)
                before = self.path.read_text(encoding="utf-8")
                with self.assertRaisesRegex(ValueError, reason):
                    refuse(self.path, first, 60)
                self.assertEqual(self.path.read_text(encoding="utf-8"), before)
                self.path.write_text(json.dumps(entries(self.path)[:1]), encoding="utf-8")

    def test_a_cycle_is_a_number(self):
        add(self.path, self.pack("trading_1"), "trading", 40)
        entry, = entries(self.path)
        for wrong in ({"refused": False}, {"refused": "45"}, {"since": True}, {"since": None}):
            with self.subTest(wrong):
                self.path.write_text(json.dumps([entry | wrong]), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "number of a cycle"):
                    read_list(self.path)

    def copy_of_template(self):
        folder = self.root / "packs" / "unfinished"
        shutil.copytree(TARGETS / "TEMPLATE", folder)
        return folder

    def test_the_command(self):
        folder, output = self.pack("trading_1"), io.StringIO()
        with redirect_stdout(output):
            main([str(folder), "--target", "trading", "--since", "40", "--list", str(self.path)])
        self.assertIn("from cycle 40 on", output.getvalue())
        self.assertIn("whether the ordinary miner is what miners really do", output.getvalue())
        with self.assertRaisesRegex(SystemExit, "not changed: this pack is in the list already"):
            main([str(folder), "--target", "trading", "--since", "40", "--list", str(self.path)])
        with redirect_stdout(output):
            main([str(folder), "--refuse", "--since", "45", "--list", str(self.path)])
        self.assertEqual(entries(self.path)[0]["refused"], 45)
        for words in (["--since", "50"], ["--refuse"], ["--target", "trading"]):
            with self.subTest(words), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main([str(folder), *words, "--list", str(self.path)])


class Customer(Base):
    def test_a_new_customer_is_one_entry_and_then_its_listing_pays(self):
        self.enterContext(patch("loophole.accept.example", lambda _: {}))
        path = self.root / "accepted.json"
        path.write_text("[]", encoding="utf-8")
        first, second = self.root / "packs" / "customer_1", self.root / "packs" / "customer_2"
        variant(taoshi, first, no_fix(RULE), run=lambda folder: None)
        variant(taoshi, second, "", run=lambda folder: None)
        add(path, first, "customer", 1)
        add(path, second, "customer", 5)
        self.targets, self.history = read_list(path), History()
        open_pack, fixed = (version.pack for version in self.targets["customer"])
        self.list(100, open_pack, rule=RULE)
        self.history.play("ann", Cycle(2), TRIM, rule=RULE)
        self.list(Cycle(3).opens + 5, fixed, tao=1, alpha=1, rule=RULE)
        self.history.play("reader", Cycle(3), TRIM, rule=RULE)
        validator = self.validator("v")
        self.run_until(validator, Cycle(6))
        self.assertEqual({key for key, rao in self.awards(validator).items() if rao}, {"ann"})
        for cell in list(Cell.running):
            cell.stop()


del Base


if __name__ == "__main__":
    unittest.main()
