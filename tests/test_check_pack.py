"""Every pack in the repository is sound, and check_pack names what is wrong with a broken one."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
import io
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch
from uuid import uuid4

from loophole.check_pack import check, main
from loophole.packs import TARGETS, TEMPLATE, find, variant
from loophole.selfaudit import HALF, UNFIXED, WITH_FIX as AUDIT_WITH_FIX
from loophole.story import story
from targets.bitmind_sn34 import pack as bitmind
from tests.letters import letters

UNSAFE_STUB = 'sys.modules["bittensor"] = sys; return load_files('
EXTRA = """ordinary = HONEST

    def evaluate(self, strategy, worlds=20):
        result = super().evaluate(strategy, worlds)
        """
# name -> (edits to a copy of the template, the check that must fail, words the reason must hold)
BROKEN = {
    "syntax": ([("pack.py", "class Runner(", "class Runner((")], "loads", "SyntaxError"),
    "missing_package": ([("pack.py", "from pathlib", "import numpyx\nfrom pathlib")], "loads", "numpyx"),
    "no_examples": ([("pack.py", "EXAMPLES = ", "OTHER = ")], "loads", "EXAMPLES"),
    "leftover_module": ([("pack.py", "from pathlib", "import sys\nfrom pathlib"),
                         ("pack.py", "return load_files(", UNSAFE_STUB)], "loads", "bittensor"),
    "edited_upstream": ([("after/rule.py", "first = {}", "first = dict()")], "files", "after/rule.py"),
    "unrecorded_file": ([("pack.py", '    "after/rule.py": ', '    "after/rules.py": ')], "files", "after/rule.py"),
    "no_commit": ([("SOURCE.md", "[0000000](https://github.com/ORG/REPO/commit/0000000)", "none"),
                   ("SOURCE.md", "[1111111](https://github.com/ORG/REPO/commit/1111111)", "none")],
                  "files", "SOURCE.md"),
    "endless_fixes": ([("pack.py", '"example_after_fix": None}', '"example_after_fix": "more", "more": "example_before_fix"}'),
                       ("pack.py", '"example_after_fix": "after"}', '"example_after_fix": "after", "more": "after"}')], "rules", "RULES"),
    "unknown_fix": ([("pack.py", '"example_after_fix", "example', '"nowhere", "example')], "rules", "nowhere"),
    "key_without_embargo": ([("pack.py", "QUESTIONS = 100", f"OWNER_KEY = {'ab' * 32!r}\nQUESTIONS = 100")], "rules", "EMBARGO"),
    "useless_key": ([("pack.py", "QUESTIONS = 100", f"OWNER_KEY = {'00' * 32!r}\nEMBARGO = 60\nQUESTIONS = 100")],
                    "rules", "OWNER_KEY"),
    "live_in_the_open": ([("pack.py", "QUESTIONS = 100", "SUBNET = 34\nQUESTIONS = 100")], "rules", "SUBNET"),
    "unknown_open_rule": ([("pack.py", "QUESTIONS = 100", 'FLAWS = {"example_before_fix": {"a": "nowhere"}}\n'
                            "QUESTIONS = 100")], "rules", "nowhere"),
    "taken_name": ([("pack.py", '"example_after_fix": None}', '"example_after_fix": None, "reax_s1": None}'),
                    ("pack.py", '"example_after_fix": "after"}', '"example_after_fix": "after", "reax_s1": "after"}')],
                   "rules", "reax_s1"),
    "bad_baseline": ([("pack.py", "ordinary = HONEST", EXTRA + "result.gains = [g * 1.3 for g in result.gains]\n"
                       "        return result")], "ordinary work", "1.3"),
    "one_world": ([("pack.py", "skill = ", "rng.seed(1)\n        skill = ")], "worlds", "same"),
    "clock": ([("pack.py", "from pathlib", "import time\nfrom pathlib"),
               ("pack.py", "rng.uniform(0.7, 0.9)", "0.7 + time.time() % 1000 / 5000")], "repeatable", "clock"),
    "date": ([("pack.py", "from pathlib", "from datetime import datetime\nfrom pathlib"),
              ("pack.py", "rng.uniform(0.7, 0.9)", "0.7 + datetime.now().year % 10 / 50")], "repeatable", "clock"),
    "global_random": ([("pack.py", "from pathlib", "import random\nfrom pathlib"),
                       ("pack.py", "rng.uniform(0.7", "random.uniform(0.7")], "repeatable", "random"),
    "hash_order": ([("pack.py", "rng.uniform(0.7, 0.9)", '0.7 + hash("x") % 1000 / 5000')], "repeatable", "differ"),
    "keeps_state": ([("pack.py", "ordinary = HONEST", EXTRA +
                      "self.calls = getattr(self, 'calls', 0) + 1\n"
                      "        result.gains = [g + self.calls / 1000 * (strategy != HONEST) for g in result.gains]\n"
                      "        return result")], "repeatable", "order"),
    "flag_as_number": ([("pack.py", "type(self.copies) is not int or ", "")], "strategies", "copies"),
    "unbounded": ([("pack.py", "not 1 <= self.copies <= 5", "self.copies < 1")], "strategies", "copies"),
    "hangs": ([("pack.py", "        skill = ", "        while True:\n            pass\n        skill = ")],
              "speed", "worlds of example_before_fix"),
    "crash": ([("pack.py", "type(self.copies) is not int or not 1 <= self.copies <= 5",
                "[1, 1, 1, 1, 1, 1][self.copies] != 1")], "strategies", "IndexError"),
    "changed_by_saving": ([("pack.py", '    copies: int\n', "    copies: int\n    tags: object = ()\n")], "strategies", "tags"),
    "network": ([("pack.py", "from pathlib", "import socket\nfrom pathlib"),
                 ("pack.py", "return load_files(", "socket.getaddrinfo('localhost', 80); return load_files(")],
                "isolated", "socket"),
    "writes": ([("pack.py", "return load_files(", "open('left-behind', 'w'); return load_files(")],
               "isolated", "left-behind"),
    "database": ([("pack.py", "from pathlib", "import sqlite3\nfrom pathlib"),
                  ("pack.py", "return load_files(", "sqlite3.connect('left.db'); return load_files(")],
                 "isolated", "left.db"),
    "reads_elsewhere": ([("pack.py", "return load_files(",
                          "from targets.bitmind_sn34 import pack; return load_files(")], "isolated", "bitmind_sn34"),
    "weak_example": ([("pack.py", "QUESTIONS, 3)]", "QUESTIONS, 1)]")], "flaws", "example_after_fix"),
    "useless_fix": ([("pack.py", '"example_after_fix": "after"', '"example_after_fix": "before"')], "flaws", "fix"),
    "own_copy": ([("pack.py", "self.rule.score(sent, truth)",
                   "sum(truth[q] == a for q, a in (sent if self.copy else dict(sent).items()))"),
                  ("pack.py", "return load_files(", "self.copy = 'before' in rule; return load_files(")],
                 "real code", "never"),
}


class CheckPackTests(unittest.TestCase):
    def setUp(self):
        # Outside targets/, so a test never adds a target to the repository.
        self.root = Path(f"test-{uuid4().hex}")
        self.addCleanup(shutil.rmtree, self.root)
        self.root.mkdir()

    def broken(self, name, edits):
        folder = self.root / name
        shutil.copytree(TARGETS / TEMPLATE, folder, ignore=shutil.ignore_patterns("__pycache__"))
        for file, old, new in edits:
            text = (folder / file).read_text(encoding="utf-8")
            self.assertIn(old, text, name)
            (folder / file).write_text(text.replace(old, new), encoding="utf-8")
        return folder

    def test_every_pack_and_the_template_are_sound(self):
        folders = [*find(), TARGETS / TEMPLATE]
        with ThreadPoolExecutor(4) as pool:
            for folder, lines in zip(folders, pool.map(check, folders)):
                with self.subTest(pack=folder.name):
                    self.assertEqual([line for line in lines if line.status == "FAIL"], [])
                    self.assertGreaterEqual(len(lines), 10)

    def test_the_packs_of_our_own_subnet_and_of_the_self_audit_are_sound(self):
        """They go on the test network. Each is a version of a pack in targets/, made by adding a few lines."""
        texts = {"audit_unfixed": UNFIXED, "audit_half": HALF, "audit_with_fix": AUDIT_WITH_FIX}
        packs = [version.pack for versions in story(self.root / "story").values() for version in versions]
        packs += [variant(bitmind, self.root / name, text) for name, text in texts.items()]
        try:
            from loophole.private import new_key
            packs.append(story(self.root / "private", new_key()[1].hex(), 20)["taoshi"][0].pack)
        except ModuleNotFoundError:
            pass  # without PyNaCl nobody can use a private rule
        with ThreadPoolExecutor(4) as pool:
            for pack, lines in zip(packs, pool.map(lambda pack: check(Path(pack.__file__).parent), packs)):
                with self.subTest(pack=Path(pack.__file__).parent.name):
                    self.assertEqual([line for line in lines if line.status == "FAIL"], [])

    def test_a_version_for_one_flaw_leaves_open_what_only_a_later_fix_closes(self):
        """Else what a file earns from the later flaw is taken off what it earns from the earlier one."""
        for name, open_rule, words in (("as_fixed", "open_ac", None), ("too_closed", "open_a", "'c' shows a flaw that only a later fix closes")):
            with self.subTest(name):  # also if that example is the first of all
                pack = letters(self.root / name, "abc", "ab", "c", tail=f"FLAWS['open_abc']['flaw a'] = {open_rule!r}\n"
                                                                        "EXAMPLES = dict(reversed(EXAMPLES.items()))\n")
                line = next(line for line in check(Path(pack.__file__).parent) if line.subject == "flaws")
                self.assertEqual(line.status, "FAIL" if words else "PASS", line)
                self.assertIn(words or "flaw a", line.reason)

    def test_a_version_for_one_flaw_leaves_open_what_no_fix_knows(self):
        """Nothing closes d, and the example for c earns a little from it too. A version that leaves d out pays that example less than
        the fixed one does, though it has a flaw more. So whoever uses a, c and d in one file can lose a."""
        for name, open_rule, words in (("whole", "open_acd", None), ("without_d", "open_ac", "scores 1.50 in open_ac")):
            with self.subTest(name):
                pack = letters(self.root / name, "abcd", "ab", "c", tail=f"FLAWS['open_abcd']['flaw a'] = {open_rule!r}\n"
                                                                         "EXAMPLES['open_cd'] = [Strategy('c', {'c': 0.5, 'd': 0.15})]\n")
                line = next(line for line in check(Path(pack.__file__).parent) if line.subject == "flaws")
                self.assertEqual(line.status, "FAIL" if words else "PASS", line)
                self.assertIn(words or "flaw a", line.reason)

    def test_pay_that_moves_from_block_to_block_is_compared_within_a_block(self):
        """BitMind's square video earns 2.70, 2.85 and 2.71 on the three blocks of this check. And the ordinary miner may earn a
        little more once a flaw is put back, so the same file earns a little less there."""
        for name, share, words in (("moves", 0.97, None), ("moves_less", 0.8, "in open_ac")):
            with self.subTest(name):
                pack = letters(self.root / name, "abc", "ab", "c", tail=f"""
class Runner(Runner):
    def __init__(self, round_id, block_hash, rule):
        super().__init__(round_id, block_hash, rule)
        self.pay = (1 + int(str(self.seeds[0])[:2], 16) / 100) * ({share} if rule == "open_ac" else 1)

    def evaluate(self, strategy):
        return Result([1 + self.pay * (gain - 1) for gain in super().evaluate(strategy).gains])
""")
                line = next(line for line in check(Path(pack.__file__).parent) if line.subject == "flaws")
                self.assertEqual(line.status, "FAIL" if words else "PASS", line)
                self.assertIn(words or "flaw a", line.reason)

    def test_a_later_fix_may_open_a_flaw_too(self):
        """The second fix opens d and the third closes it. A version for a flaw of the first rule cannot have d either."""
        pack = letters(self.root / "opens_later", "abc", reads="abcd", tail="""
RULES = {"open_abc": "open_c", "open_c": "open_d", "open_d": "open_0", "open_0": None}
FLAWS = {"open_abc": {"flaw a": "open_ac", "flaw b": "open_bc"}}
EXAMPLES = {"open_abc": [Strategy("a", {"a": 0.5}), Strategy("b", {"b": 0.5})], "open_c": [Strategy("c", {"c": 0.5})],
            "open_d": [Strategy("d", {"d": 0.5})]}
""")
        line = next(line for line in check(Path(pack.__file__).parent) if line.subject == "flaws")
        self.assertEqual(line.status, "PASS", line)

    def test_a_fix_may_open_a_flaw_that_the_next_one_closes(self):
        """Without FLAWS the version for the first flaw is the team's old rule, where the new one cannot be open."""
        pack = letters(self.root / "opens", "ab", reads="abcd", tail="""RULES, FLAWS = {"open_abc": "open_acd", "open_acd": "open_ac", "open_ac": None}, {}
EXAMPLES = {"open_abc": [Strategy("b", {"b": 0.5})], "open_acd": [Strategy("d", {"d": 0.5})]}
""")
        line = next(line for line in check(Path(pack.__file__).parent) if line.subject == "flaws")
        self.assertEqual(line.status, "PASS", line)

    def test_an_example_that_also_uses_a_flaw_of_another_version_is_pointed_out(self):
        """Half a fix closed b and opened d, and this pack fixes both versions at once. If the example for d uses b as
        well, d looks like nothing new, and whoever found it is not paid for it."""
        for moves, noted in (("{'b': 0.5, 'd': 0.5}", True), ("{'d': 0.5}", False)):
            with self.subTest(moves=moves):
                pack = letters(self.root / f"example_{noted}", "ab", reads="abcd", tail=f"""
RULES = {{"open_ab": "open_", "open_ad": "open_", "open_": None}}
FLAWS = {{"open_ab": {{"flaw a": "open_a", "flaw b": "open_b"}}, "open_ad": {{"flaw a": "open_a", "flaw d": "open_d"}}}}
EXAMPLES = {{"open_ab": [Strategy("a", {{"a": 0.5}}), Strategy("b", {{"b": 0.5}})],
            "open_ad": [Strategy("a again", {{"a": 0.5}}), Strategy("d", {moves})]}}
""")
                lines = [line for line in check(Path(pack.__file__).parent) if line.subject == "flaws"]
                self.assertEqual([line.reason for line in lines if line.status == "NOTE"],
                                 ["the example 'd' of open_ad also uses 'flaw b' of open_ab, which open_ad does not have"] * noted)
                self.assertEqual([line.status for line in lines if line.status != "NOTE"], ["PASS"])

    def test_each_broken_pack_is_refused_for_the_right_reason(self):
        folders = {name: self.broken(name, edits) for name, (edits, _, _) in BROKEN.items()}
        with ThreadPoolExecutor(8) as pool:
            reports = dict(zip(folders, pool.map(lambda folder: check(folder, limit=1.0), folders.values())))
        for name, (_, subject, words) in BROKEN.items():
            with self.subTest(name=name):
                failed = {line.subject: line for line in reports[name] if line.status == "FAIL"}
                self.assertIn(subject, failed, reports[name])
                self.assertIn(words, failed[subject].reason)
                self.assertTrue(failed[subject].fix)

    def test_a_pack_that_ends_the_check_is_not_sound(self):
        leaves = "\nimport sys\n_Old = Runner\nclass Runner(_Old):\n    def __init__(self, *about):\n        raise SystemExit(0)\n"
        for name, folder in (("at import", variant(bitmind, self.root / "import", "raise SystemExit(0)\n", run=Path)),
                             ("later", variant(bitmind, self.root / "later", leaves, run=Path))):
            with self.subTest(name):
                self.assertTrue([line for line in check(folder) if line.status == "FAIL"])

    def test_a_pack_that_stops_our_clock_and_hangs_is_not_sound(self):
        folder = variant(bitmind, self.root / "stops_clock", "import faulthandler\nfaulthandler.cancel_dump_traceback_later()\n"
                         "while True: pass\n", run=Path)
        with patch("loophole.check_pack.WHOLE", 10):
            self.assertIn("no end in 10 s", " ".join(line.reason for line in check(folder) if line.status == "FAIL"))

    def test_a_copy_of_the_template_is_not_a_pack_yet(self):
        lines = check(self.broken("fresh_copy", []))
        self.assertEqual({line.subject: "REPLACE THIS" in line.reason for line in lines if line.status == "FAIL"},
                         {"files": True})

    def test_an_exploiting_baseline_is_pointed_out(self):
        """The mistake we made with BitMind: the ordinary miner itself used a flaw."""
        lines = check(self.broken("exploit", [("pack.py", '"solve all, send once", QUESTIONS, 1',
                                                          '"send twice", QUESTIONS, 2')]))
        self.assertIn(("NOTE", "ordinary work"), [(line.status, line.subject) for line in lines])

    def test_a_private_pack_that_does_not_say_whose_rule_it_is_is_pointed_out(self):
        """Anybody could list a live rule of others with a key of their own, and be the only one to read what comes in."""
        try:
            import nacl.public  # noqa: F401
        except ModuleNotFoundError:
            self.skipTest("needs PyNaCl")
        for subnet, noted in (("", True), ("SUBNET = 34\n", False)):
            with self.subTest(subnet=subnet):
                lines = check(self.broken("private" + "_named" * (not noted), [
                    ("pack.py", "QUESTIONS = 100", f"OWNER_KEY = {'ab' * 32!r}\nEMBARGO = 60\n{subnet}QUESTIONS = 100")]))
                self.assertNotIn(("FAIL", "rules"), [(line.status, line.subject) for line in lines])
                self.assertEqual("SUBNET" in " ".join(line.reason for line in lines if line.status == "NOTE"), noted)

    def test_a_rule_without_a_known_flaw_is_fine(self):
        lines = check(self.broken("new_rule", [
            ("pack.py", '{"example_before_fix": "example_after_fix", "example_after_fix": None}', '{"new_rule": None}'),
            ("pack.py", '"example_after_fix": "after"}', '"new_rule": "after"}'),
            ("pack.py", '{"example_before_fix": [Strategy("send everything three times", QUESTIONS, 3)]}', "{}")]))
        self.assertEqual([line.subject for line in lines if line.status == "FAIL"], ["files"])  # the markers

    def test_command_line(self):
        for name, code in ((TEMPLATE, 0), (str(self.broken("clock_cli", BROKEN["edited_upstream"][0])), 1), ("nope", 1)):
            output = io.StringIO()
            with self.subTest(name=name), redirect_stdout(output):
                self.assertEqual(main([name]), code)
                self.assertIn("FAIL" if code else "PASS", output.getvalue())

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_the_recorded_hash_is_the_one_git_and_github_show(self):
        file = TARGETS / TEMPLATE / "after/rule.py"
        blob = subprocess.run(["git", "hash-object", str(file)], capture_output=True, text=True)
        if blob.returncode == 0:
            self.assertIn(blob.stdout.strip(), (TARGETS / TEMPLATE / "pack.py").read_text(encoding="utf-8"))
