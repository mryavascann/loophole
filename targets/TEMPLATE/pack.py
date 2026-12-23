"""REPLACE THIS: which rule it is, who fixed what, and when.

Example: a miner solves questions and sends answers. A strategy is how many questions it solves
and how often it sends each answer.

Baseline: a miner that solves every question and sends each answer once.

Cost: solving one question costs 1, sending one answer costs 0.02.

Assumed, not run: the questions and how often a miner is right.
"""

from dataclasses import dataclass
from itertools import product
from pathlib import Path

from targets.common import JsonStrategy, PairedRunner, load_files

# REPLACE THIS. Each rule, and the rule that fixes it. None: no fix known.
RULES = {"example_before_fix": "example_after_fix", "example_after_fix": None}
FOLDERS = {"example_before_fix": "before", "example_after_fix": "after"}
# Git blob ids of the copied files, as GitHub lists them. `git hash-object <file>` prints one.
VENDORED = {
    "before/rule.py": "25c6ac9f65b5d8aadfe76805383f0015d7f66ae7",
    "after/rule.py": "3b5718cf9a87bf9e455f4df9352068d38adc7e80",
}
QUESTIONS = 100
SOLVE_COST, SEND_COST = 1.0, 0.02


@dataclass(frozen=True)
class Strategy(JsonStrategy):
    """REPLACE THIS with every move the rule's code reads, not only those you expect. A stranger writes the file."""
    name: str
    solve: int
    copies: int

    def __post_init__(self):
        if not isinstance(self.name, str):
            raise ValueError("invalid name")
        if type(self.solve) is not int or not QUESTIONS // 2 <= self.solve <= QUESTIONS:
            raise ValueError(f"solve must be an integer from {QUESTIONS // 2} to {QUESTIONS}")
        if type(self.copies) is not int or not 1 <= self.copies <= 5:
            raise ValueError("copies must be an integer from 1 to 5")


# The ordinary miner. Ask whether this habit is itself an exploit: every G is measured against it.
HONEST = Strategy("solve all, send once", QUESTIONS, 1)
# For each rule with a fix: strategies that show its flaw.
EXAMPLES = {"example_before_fix": [Strategy("send everything three times", QUESTIONS, 3)]}


def candidates():
    """Your guesses, for the free search. Miners may send anything Strategy reads. Do not mark which one pays."""
    for solve, copies in product((50, 75, 100), (1, 2, 3)):
        yield Strategy(f"solve {solve}, send {copies}x", solve, copies)


class Runner(PairedRunner):
    ordinary = HONEST

    def load(self, rule):
        return load_files(Path(__file__).parent / FOLDERS[rule], {"example_rule": "rule.py"})

    def world(self, rng):
        """One batch: the right answers, and what this miner would answer."""
        skill = rng.uniform(0.7, 0.9)
        truth = [rng.randrange(10) for _ in range(QUESTIONS)]
        return truth, [right if rng.random() < skill else (right + 1) % 10 for right in truth]

    def per_cost(self, world, strategy):
        """Reward from the rule's own code, divided by what this strategy costs."""
        truth, answers = world
        sent = list(enumerate(answers[:strategy.solve])) * strategy.copies
        return self.rule.score(sent, truth) / (strategy.solve * SOLVE_COST + len(sent) * SEND_COST)
