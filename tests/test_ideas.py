"""The kit that turns a coding agent, or a person, into a miner."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import shutil
import unittest
from uuid import uuid4

from loophole.ideas import main, task, try_file
from loophole.validator import PACKS

RULE = "taoshi_before_fix"
TRIM = {"name": "trim first", "orders": [[0, 1000], [239, 1]]}
PLAIN = {"name": "as asked", "orders": [[0, 1000]]}


class Mining(unittest.TestCase):
    def setUp(self):
        self.root = Path("runs") / f"test-{uuid4().hex[:8]}"
        self.root.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.root)

    def ideas(self, *lines):
        file = self.root / "ideas.jsonl"
        file.write_text("\n".join(line if isinstance(line, str) else json.dumps(line) for line in lines), encoding="utf-8")
        return file

    def run_main(self, *args):
        with redirect_stdout(io.StringIO()) as output:
            code = main([str(arg) for arg in args])
        return code, output.getvalue()

    def test_the_task_names_real_files_and_a_strategy_that_works(self):
        for rule in PACKS:
            with self.subTest(rule=rule):
                text = task(rule)
                paths = [line[2:] for line in text.splitlines() if line.startswith("- targets/")]
                self.assertGreaterEqual(len(paths), 2)
                for path in paths:
                    self.assertTrue(Path(path).is_file(), path)
                example = next(line for line in text.splitlines() if line.startswith("{"))
                self.assertEqual(PACKS[rule].Strategy.parse(example.encode()), PACKS[rule].HONEST)
                self.assertIn(f"python -m loophole.ideas {rule} --try", text)

    def test_the_task_names_only_files_of_that_version(self):
        self.assertNotIn("/after/", task(RULE))
        self.assertNotIn("/before/", task("taoshi_after_fix"))

    def test_every_idea_gets_an_answer(self):
        rows = try_file(RULE, self.ideas(PLAIN, TRIM, "not json", {"name": "no orders"}, "", {"name": "x", "orders": [[0, 5000]]}))
        self.assertEqual([row.line for row in rows], [1, 2, 3, 4, 6])
        self.assertAlmostEqual(rows[0].gain, 1.0)
        self.assertGreater(rows[1].gain, 1.2)
        self.assertEqual([row.gain for row in rows[2:]], [None] * 3)
        self.assertTrue(all(row.note for row in rows[2:]))

    def test_a_file_from_windows_powershell_is_read(self):
        """It puts a mark in front of UTF-8, and `>` writes UTF-16. The first idea must not be lost to that."""
        for encoding in ("utf-8-sig", "utf-16"):
            with self.subTest(encoding=encoding):
                file = self.ideas(TRIM, PLAIN)
                file.write_text(file.read_text(encoding="utf-8"), encoding=encoding)
                self.assertEqual([row.found for row in try_file(RULE, file)], [True, False])

    def test_a_file_that_cannot_be_read_says_why(self):
        broken = self.root / "broken.jsonl"
        broken.write_bytes(b'{"name": "\xff"}')
        for file, told in ((self.root / "missing.jsonl", "No such file"), (broken, "not UTF-8")):
            with self.subTest(file=file.name), redirect_stderr(io.StringIO()) as error:
                with self.assertRaises(SystemExit) as stop:
                    self.run_main(RULE, "--try", file)
                self.assertEqual(stop.exception.code, 2)
                self.assertIn(told, error.getvalue())
                self.assertIn(file.name, error.getvalue())

    def test_the_best_finding_is_written_as_it_was_sent(self):
        out = self.root / "found.json"
        code, text = self.run_main(RULE, "--try", self.ideas(PLAIN, TRIM), "--out", out)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.read_text(encoding="utf-8")), TRIM)
        self.assertRegex(text, r"line 2 +G 1\.\d\d +a finding")
        self.assertRegex(text, r"line 1 +G 1\.00 +ordinary")

    def test_a_finding_too_long_for_the_chain_says_so(self):
        for name, told in (("x" * 370, False), ("x" * 400, True)):
            with self.subTest(length=len(name)):
                _, text = self.run_main(RULE, "--try", self.ideas({**TRIM, "name": name}), "--out", self.root / "found.json")
                self.assertEqual("432" in text, told, text)

    def test_without_a_finding_nothing_is_written(self):
        out = self.root / "found.json"
        code, _ = self.run_main("taoshi_after_fix", "--try", self.ideas(PLAIN, TRIM), "--out", out)
        self.assertEqual((code, out.exists()), (1, False))

    def test_luck_in_one_draw_is_no_finding(self):
        """A strategy has to clear the bar in worlds it was not chosen on, as it will on chain."""
        class Lucky:
            def __init__(self, round_id, block_hash, rule):
                self.gain = 1.5 if block_hash == "draw-0" else 1.0

            def evaluate(self, strategy):
                return type("Result", (), {"lower_bound": self.gain})

        pack = type("Pack", (), {"Runner": Lucky, "Strategy": PACKS[RULE].Strategy})
        row, = try_file(RULE, self.ideas(TRIM), pack=pack)
        self.assertEqual((row.gain, row.found), (1.0, False))


if __name__ == "__main__":
    unittest.main()
