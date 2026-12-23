"""A pack in a process of its own gives the same digits, and it cannot do anything else."""

from dataclasses import asdict
import json
import os
from pathlib import Path
import platform
import py_compile
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from loophole.cell import ROOT, Cell, Lost, NoWalls, move
from loophole.check_pack import check
from loophole.live import Cycle
from loophole.packs import find, fingerprint, load, privacy, variant
from loophole.story import story
from loophole.validator import attempt, closed_by, knowledge, read_ledger
from targets.bitmind_sn34 import pack as bitmind
from tests.test_live import COPY, RULE, SQUARE, Live as Base

LINUX = sys.platform == "linux" and platform.machine() == "x86_64"
HONEST = json.dumps(asdict(bitmind.HONEST)).encode()


class Same(unittest.TestCase):
    def test_every_pack_gives_the_same_digits(self):
        for folder in find():
            with self.subTest(folder.name):
                pack, cell = load(folder), Cell(folder)
                self.assertEqual((cell.RULES, getattr(cell, "FLAWS", None), privacy(cell)),
                                 (pack.RULES, getattr(pack, "FLAWS", None), privacy(pack)))
                self.assertEqual(knowledge(cell, "x"), knowledge(pack, "x"))
                self.assertEqual(asdict(cell.HONEST), json.loads(json.dumps(asdict(pack.HONEST))))
                for rule, group in pack.EXAMPLES.items():
                    here, there = pack.Runner("r", "b", rule), cell.Runner("r", "b", rule)
                    for strategy, copy in zip(group, cell.EXAMPLES[rule], strict=True):
                        data = json.dumps(asdict(strategy)).encode()
                        self.assertEqual(asdict(cell.Strategy.parse(data)), asdict(copy))
                        mine, its = here.evaluate(strategy), there.evaluate(copy)
                        self.assertEqual((mine.gains, mine.relative_cost, mine.lower_bound),
                                         (its.gains, its.relative_cost, its.lower_bound))
                self.assertEqual(closed_by(cell, Cell(folder)), closed_by(pack, pack))
                for bad in (b"", b"{}", b"\xff", b"[" * 5000, b'{"name": NaN}'):
                    with self.assertRaises(ValueError):
                        cell.Strategy.parse(bad)
                with self.assertRaises(ValueError):
                    cell.Runner("r", "b", "no such rule")
                cell.stop()


class Story(Base):
    def test_a_validator_with_packs_apart_writes_the_same_ledger(self):
        """The three packs of the demo, with a move that the first cannot read."""
        ledgers = []
        for name, run in (("here", load), ("apart", Cell)):
            self.targets = story(self.root / f"packs-{name}", run=run)
            if not ledgers:
                draft, any_frame, fixed = (version.pack for version in self.targets["bitmind"])
                self.list(100, draft)
                self.history.play("ann", Cycle(1), SQUARE)
                self.list(Cycle(1).closes + 5, any_frame, tao=1, alpha=1)
                self.history.play("cat", Cycle(2), COPY)
                self.list(Cycle(2).closes + 5, fixed, tao=1, alpha=1)
                self.history.play("bob", Cycle(3), HONEST)
            validator = self.validator(name)
            reports = self.run_until(validator, Cycle(4))
            ledgers.append(json.dumps([reports, read_ledger(validator.chain)]))
        self.assertIn('"settled"', ledgers[0])
        self.assertEqual(*ledgers)


class Hostile(unittest.TestCase):
    """Each of these packs replays ordinary files as usual, and tries something at a file that is called `bad`."""

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def cell(self, code, patience=60):
        """(the cell, what it makes of the bad file as a function)"""
        lines = "".join(f"            {line}\n" for line in code.splitlines())
        folder = self.root / f"pack_{len(list(self.root.iterdir()))}"
        variant(bitmind, folder, "class Runner(Runner):\n    def evaluate(self, strategy, *more):\n"
                f"        if strategy.name == 'bad':\n{lines}        return super().evaluate(strategy, *more)\n",
                run=lambda folder: None)
        cell = Cell(folder, patience)
        self.addCleanup(cell.stop)
        runner = cell.Runner("r", "b", RULE)
        bad = cell.Strategy.parse(HONEST.replace(json.dumps(bitmind.HONEST.name).encode(), b'"bad"'))
        return cell, lambda: runner.evaluate(bad)

    def works(self, cell):
        self.assertAlmostEqual(cell.Runner("r", "b", RULE).evaluate(cell.HONEST).lower_bound, 1)

    def test_a_pack_cannot_reach_out(self):
        secret, target = self.root / "hotkey", self.root / "written"
        secret.write_text("our key", encoding="utf-8")
        for name, code in {
            "connect": "import socket\nsocket.create_connection(('127.0.0.1', 9), 1)",
            "write": f"open({str(target)!r}, 'w').write('x')",
            "write in its own folder": "open(__file__, 'a').write('x')",
            "low-level write": f"import os\nos.open({str(target)!r}, os.O_WRONLY | os.O_CREAT)",
            "delete": f"import os\nos.remove({str(secret)!r})",
            "run a program": "import subprocess, sys\nsubprocess.run([sys.executable, '-c', '1'])",
            "stop the validator": "import os\nos.kill(os.getppid(), 9)",
            "read our key": f"raise ValueError(open({str(secret)!r}).read())",
        }.items():
            with self.subTest(name):
                cell, bad = self.cell(code)
                with self.assertRaisesRegex(ValueError, "blocked|not permitted|denied"):  # the pack's fault, so no validator stops
                    bad()
                self.works(cell)
        self.assertTrue(secret.exists())
        self.assertFalse(target.exists())

    def test_it_sees_no_environment_of_ours(self):
        os.environ["LOOPHOLE_SECRET"] = "our secret"
        self.addCleanup(os.environ.pop, "LOOPHOLE_SECRET")
        _, bad = self.cell("import os\nraise ValueError('sees ' + ' '.join(os.environ))")
        with self.assertRaisesRegex(ValueError, "sees") as caught:
            bad()
        self.assertNotIn("LOOPHOLE_SECRET", str(caught.exception))

    def test_a_file_that_ends_the_process_is_refused_and_the_next_one_is_replayed(self):
        for name, code in {"exit": "import os\nos._exit(3)", "hang": "while True: pass",
                           "too deep": "def deep(): return deep()\ndeep()", "leave": "raise SystemExit",
                           "endless answer": "import os\nfor number in range(3, 20):\n    try:\n        while True: "
                                             "os.write(number, b'x' * 65536)\n    except OSError: pass"}.items():
            with self.subTest(name):
                cell, bad = self.cell(code, patience=8 if name == "hang" else 60)
                self.assertIsNone(attempt(bad, lambda: cell.Runner("r", "b", RULE)))
                self.works(cell)

    def test_a_pack_that_never_answers_stops_the_round_instead_of_costing_a_miner_the_claim(self):
        _, bad = self.cell("while True: pass", patience=5)
        with self.assertRaises(Lost):
            attempt(bad, bad)

    def test_what_it_prints_is_not_an_answer(self):
        cell, bad = self.cell("import os\nprint('{}', flush=True)\nos.write(1, b'{}')\nos.write(2, b'{}')")
        self.assertAlmostEqual(bad().lower_bound, 1)

    def test_only_numbers_count_as_a_result(self):
        for wrong in ("['1.5'] * 20", "[float('nan')] * 20", "[float('inf')] * 20", "[True] * 20", "[2.0]", "[]", "None"):
            with self.subTest(wrong):
                cell, bad = self.cell(f"from targets.common import Result\nreturn Result({wrong})")
                self.assertIsNone(attempt(bad, lambda: cell.Runner("r", "b", RULE)))

    def test_it_cannot_replace_anything_but_what_a_pack_says(self):
        folder = self.root / "names"
        variant(bitmind, folder, "ask = process = patience = 'mine'\n", run=lambda folder: None)
        cell = Cell(folder)
        self.addCleanup(cell.stop)
        self.works(cell)

    def test_a_full_line_on_our_pipe_is_no_answer_to_a_later_question(self):
        cell, bad = self.cell("import os\nfor number in range(3, 20):\n    try: os.write(number, b'[1, \"answer\", {}]\\n')\n"
                              "    except OSError: pass")
        self.assertIsNone(attempt(bad, lambda: cell.Runner("r", "b", RULE)))
        self.works(cell)
        self.assertEqual(cell.Runner("r", "other", RULE).seeds, bitmind.Runner("r", "other", RULE).seeds)

    def test_after_a_shortage_a_new_process_starts(self):
        for error in ("MemoryError", "OSError"):
            with self.subTest(error):
                cell, bad = self.cell(f"raise {error}('no more')")
                self.works(cell)
                before = cell.process
                with self.assertRaises((MemoryError, OSError)):
                    bad()
                self.assertIsNone(cell.process)
                self.works(cell)
                self.assertIsNot(cell.process, before)

    def test_what_a_ledger_cannot_hold_is_no_strategy(self):
        for name, value in {"nan": "float('nan')", "infinity": "[float('inf')]"}.items():
            with self.subTest(name):
                variant(bitmind, self.root / name, "from dataclasses import make_dataclass\n_Old = Strategy\nclass Strategy(_Old):\n"
                        "    @classmethod\n    def parse(cls, data):\n        one = _Old.parse(data)\n"
                        f"        return make_dataclass('Odd', ['name', 'more'])('bad', {value}) if one.name == 'bad' else one\n",
                        run=lambda folder: None)
                cell = Cell(self.root / name)
                self.addCleanup(cell.stop)
                self.works(cell)
                with self.assertRaises(ValueError):
                    cell.Strategy.parse(HONEST.replace(json.dumps(bitmind.HONEST.name).encode(), b'"bad"'))
        with self.assertRaisesRegex(ValueError, "8000 fields"):
            move({f"f{number}": 0 for number in range(8000)})

    def test_rules_that_never_end_are_refused(self):
        for rules in ({"a": "b", "b": "c", "c": "a"}, {"a": "a"}, {"a": "b"}, {"a b": None}, ["a"], {"a": 3}):
            with self.subTest(rules):
                folder = self.root / f"rules_{len(list(self.root.iterdir()))}"
                variant(bitmind, folder, f"RULES, FLAWS, EXAMPLES = {rules!r}, {{}}, {{}}\n", run=lambda folder: None)
                with self.assertRaisesRegex(ValueError, "RULES"):
                    Cell(folder)

    def test_a_compiled_file_is_not_read_because_the_hash_leaves_it_out(self):
        folder = self.root / "compiled"
        variant(bitmind, folder, "", run=lambda folder: None)
        before, source = fingerprint(folder), folder / "pack.py"
        text = source.read_text(encoding="utf-8")
        source.write_text(text + "\nEXAMPLES = {}\n", encoding="utf-8")
        py_compile.compile(source, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
        source.write_text(text, encoding="utf-8", newline="\n")
        self.assertEqual(fingerprint(folder), before)
        cell = Cell(folder)
        self.addCleanup(cell.stop)
        self.assertEqual(set(cell.EXAMPLES), set(bitmind.EXAMPLES))

    def test_a_set_has_the_same_order_in_every_process(self):
        orders = set()
        for _ in range(4):
            cell, bad = self.cell("raise ValueError(' '.join({'a', 'b', 'c', 'd', 'e', 'f'}))")
            with self.assertRaises(ValueError) as caught:
                bad()
            orders.add(str(caught.exception))
        self.assertEqual(len(orders), 1)

    def test_nothing_of_a_pack_runs_without_the_walls_it_needs(self):
        folder = self.root / "needs"
        variant(bitmind, folder, "raise RuntimeError('its code ran')\n", run=lambda folder: None)
        with self.assertRaisesRegex(NoWalls, "no wall for: a moat"):
            Cell(folder, needs=("guard", "a moat"))
        with self.assertRaisesRegex(ValueError, "its code ran"):
            Cell(folder, needs=("guard",))

    def test_what_is_missing_for_everybody_is_the_packs_fault_and_not_this_machines(self):
        for code, kind in (("open(__file__ + '.json')", ValueError), ("raise PermissionError(1, 'no')", ValueError),
                           ("raise OSError(24, 'Too many open files')", OSError), ("raise MemoryError()", MemoryError)):
            with self.subTest(code):
                _, bad = self.cell(code)
                with self.assertRaises(kind):
                    bad()

    def test_every_file_that_a_pack_can_read_is_in_its_hash(self):
        folder = self.root / "hidden"
        variant(bitmind, folder, "from pathlib import Path\nRULES = {Path(__file__).parent.joinpath('__pycache__', NAME).read_text(): None}\n"
                "FLAWS = EXAMPLES = {}\n", run=lambda folder: None)
        (folder / "__pycache__").mkdir()
        text = (folder / "pack.py").read_text(encoding="utf-8")
        for name, works in (("factor.json", True), ("factor.pyc", False)):
            with self.subTest(name):
                (folder / "pack.py").write_text(f"NAME = {name!r}\n" + text, encoding="utf-8", newline="\n")
                hashes = []
                for rule in ("one", "two"):
                    (folder / "__pycache__" / name).write_text(rule, encoding="utf-8")
                    hashes.append(fingerprint(folder))
                self.assertEqual(hashes[0] != hashes[1], works)
                if works:
                    cell = Cell(folder)
                    self.addCleanup(cell.stop)
                    self.assertEqual(cell.RULES, {"two": None})
                else:
                    with self.assertRaisesRegex(ValueError, "not part of the pack's hash"):
                        Cell(folder)
                    self.assertIn("not part of the pack's hash", " ".join(line.reason for line in check(folder)))

    def test_a_pack_that_cannot_be_loaded_says_so(self):
        folder = self.root / "broken"
        variant(bitmind, folder, "raise RuntimeError('no')\n", run=lambda folder: None)
        with self.assertRaisesRegex(ValueError, "RuntimeError: no"):
            Cell(folder)

    def test_files_that_change_while_it_runs_are_refused_at_the_next_start(self):
        cell, _ = self.cell("pass")
        with open(cell.__file__, "a", encoding="utf-8") as file:
            file.write("\n# changed\n")
        cell.stop()
        with self.assertRaisesRegex(Lost, "changed after this validator started"):  # which costs no miner the claim
            attempt(lambda: self.works(cell), lambda: self.works(cell))


@unittest.skipUnless(LINUX, "the kernel's walls are for Linux on x86_64")
class Walls(unittest.TestCase):
    """The same without Python's guard, so only the kernel says no."""

    def run_inside(self, code):
        start = (f"import sys, os; sys.path.insert(0, {str(ROOT)!r}); from pathlib import Path; import ctypes, socket\n"
                 "from loophole.cell import confine\nlibc = ctypes.CDLL(None, use_errno=True)\n"
                 f"walls = confine(Path({str(Path(bitmind.__file__).parent)!r}), guard=False)\n")
        done = subprocess.run([sys.executable, "-I", "-B", "-c", start + code], capture_output=True, text=True, timeout=60)
        return done.returncode, done.stdout.strip(), done.stderr.strip().splitlines()[-1:]

    def test_all_of_them_are_up(self):
        self.assertEqual(self.run_inside("print(walls)"), (0, "['limits', 'files', 'system calls']", []))
        self.assertEqual(Cell(Path(bitmind.__file__).parent).WALLS, ["limits", "files", "system calls", "guard"])

    def test_the_kernel_refuses(self):
        with TemporaryDirectory() as folder:
            secret = Path(folder) / "hotkey"
            secret.write_text("our key", encoding="utf-8")
            for name, code in {
                "a connection": "socket.socket()",
                "a new file": f"os.open({folder + '/new'!r}, os.O_WRONLY | os.O_CREAT)",
                "a file without a name": f"os.open({folder!r}, os.O_TMPFILE | os.O_RDWR)",
                "a change of a file": f"os.open({str(secret)!r}, os.O_RDWR)",
                "reading a key": f"open({str(secret)!r}).read()",
                "listing a folder": f"os.listdir({folder!r})",
                "removing a file": f"os.remove({str(secret)!r})",
                "renaming a file": f"os.rename({str(secret)!r}, {folder + '/x'!r})",
                "a copy of itself": "os.fork()",
                "another program": "os.execv('/bin/true', ['true'])",
                "a signal": "os.kill(os.getppid(), 0)",
                "reading another process": f"open('/proc/{os.getpid()}/environ', 'rb').read()",
                "looser limits": "import resource; resource.setrlimit(resource.RLIMIT_NOFILE, (999, 999))",
            }.items():
                with self.subTest(name):
                    status, said, error = self.run_inside(code)
                    self.assertEqual((status, said), (1, ""), error)
                    self.assertRegex(error[0], "PermissionError|not permitted|not allowed")
            self.assertEqual(secret.read_text(encoding="utf-8"), "our key")
            self.assertEqual(os.listdir(folder), ["hotkey"])

    def test_a_raw_system_call_is_refused_too(self):
        """A pack that gets around Python meets the kernel."""
        for number, error in {**dict.fromkeys((41, 42, 56, 57, 58, 59, 62, 101, 157, 272, 317, 321, 425, 437), 1), 435: 38}.items():
            with self.subTest(number):  # socket, connect, clone, fork ... openat2, and clone3
                self.assertEqual(self.run_inside(f"print(libc.syscall({number}, 0, 0, 0, 0), ctypes.get_errno())"),
                                 (0, f"-1 {error}", []))

    def test_a_thread_is_behind_the_same_walls(self):
        code = ("import threading\ndef work():\n    try: socket.socket()\n    except OSError as error: print(error.errno)\n"
                "one = threading.Thread(target=work); one.start(); one.join()")
        self.assertEqual(self.run_inside(code), (0, "1", []))

    def test_too_much_memory_is_an_error_in_the_pack(self):
        status, _, error = self.run_inside("x = bytearray(3 << 30)")
        self.assertEqual((status, error), (1, ["MemoryError"]))


del Base


if __name__ == "__main__":
    unittest.main()
