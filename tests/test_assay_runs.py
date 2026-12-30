import json
from pathlib import Path
import unittest


class AssayRunsTests(unittest.TestCase):
    """Every number in the story about Assay comes from what the searches printed."""

    @classmethod
    def setUpClass(cls):
        cls.story = Path("docs/found-in-other-subnets.md").read_text(encoding="utf-8").split("## Three holes")[1].split("\n## ")[0]
        text = Path("evidence/assay-runs.txt").read_text(encoding="utf-8")
        _, cls.found_4, cls.scored_4, cls.found_5, cls.scored_5 = text.split("\n== ")

    def plans(self, part):
        """{seed: claims and spellings of all its hunters} and {seed: rounds} are matched by name."""
        rows = [json.loads(line) for line in part.splitlines() if line.startswith('{"seed"')]
        return {row["seed"]: row["strategy"]["hunters"] for row in rows}

    def rounds(self, part, prefix):
        rows = [line.rsplit("rounds", 1) for line in part.splitlines() if line.startswith(prefix)]
        return {name.split("lower")[0].removeprefix(prefix).strip(): int(won) for name, won in rows}

    def won(self, part, prefix, seeds):
        rounds = self.rounds(part, prefix)
        won = [rounds[seed] for seed in seeds]
        return f"{min(won)} to {max(won)} rounds"

    def test_the_ordinary_miner(self):
        for part in (self.scored_4, self.scored_5):
            self.assertEqual({*self.rounds(part, "ordinary miner").values()}, {18})
        self.assertIn("wins 18 of 48 rounds", self.story)

    def test_version_4(self):
        plans = self.plans(self.found_4)
        spelled = [seed for seed, hunters in plans.items() if any(len({*h["spelling"]}) > 1 for h in hunters)]
        stamped = [seed for seed, hunters in plans.items()
                   if any(seen in ("any", "right") and field == "ts" for h in hunters for _, seen, field, *_ in h["claims"])]
        self.assertEqual((len(plans), len(spelled), len(stamped)), (7, 7, 1))
        self.assertIn("All 7 runs used the first, one also the second", self.story)
        self.assertIn(f"won {self.won(self.scored_4, 'search ', plans)}", self.story)

    def test_version_5(self):
        plans = self.plans(self.found_5)
        empty = {seed for seed, hunters in plans.items() if any(claim[2] == "" for h in hunters for claim in h["claims"])}
        short = {seed for seed in plans if seed.startswith("tam-")}
        self.assertEqual((len(short), len(plans)), (5, 9))
        self.assertEqual(empty, plans.keys() - short)
        self.assertIn("in all 4 long runs and none of the 5 short ones", self.story)
        self.assertIn(f"won {self.won(self.scored_5, 'v5 search ', sorted(empty))}", self.story)

    def test_the_story_links_to_it(self):
        self.assertIn("(../evidence/assay-runs.txt)", self.story)
