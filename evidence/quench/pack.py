"""Quench, testnet subnet 692: translators of C to safe Rust split one slot a round, and the same work is paid once.
Our short version of that rule, see SOURCE.md. An example, not a target: validators load only what is in targets/.

A strategy is how one translation is handed in under several keys: how many, and what a script does to each copy.

Baseline: a miner with one key that hands in its own correct translation, as written.

Cost: one unit for the translation, plus 0.1 for every further key. A key needs a registration, not another
server, and the script costs nothing.

Assumed, not run: three rivals a round, each with an independent correct translation. The four C programs, the
sixteen translations and what the script does to them are ours, compiled and measured. See SOURCE.md.
"""

from dataclasses import dataclass
import json
from math import isfinite
from pathlib import Path

from targets.common import JsonStrategy, PairedRunner, load_files

RULES = {"quench_v3": "quench_v5", "quench_v5": None, "quench_v6": None}    # quench_v6 is an early scoring 6, see SOURCE.md
VENDORED = {"rule.py": "9ee4830406875dfce5f59c37de5c5ac096dab32e", "pieces.json": "9751ceccf99442481a6124ae9f74a8ece1da168b",
            "needed.json": "8821fcee903d72727a538f345b477eccbca24a6a"}

PIECES = json.loads((Path(__file__).parent / "pieces.json").read_text("utf-8"))
NEEDED = json.loads((Path(__file__).parent / "needed.json").read_text("utf-8"))    # version 6: operations that the tests need
PAD = PIECES["pad"]
TASKS = [name for name in PIECES if name != "pad"]
ROUNDS = 12       # rounds in a world, each with one of the programs
KEY = 0.1         # what one more key costs, next to a translation
MAX_KEYS, MOST_PADDING, MOST_STEP, FULL = 8, 3.0, 2.5, 20.0
BETWEEN = ("none", "quiet", "loud")


@dataclass(frozen=True)
class Strategy(JsonStrategy):
    """One translation under `keys` keys. The script may, in every copy,

    between  put a line after statements: "quiet" lines vanish in the compiler, "loud" ones do not
    level    1: after every second statement, 2: after every one, 3: and wrap every number too
    source   add unused source, as a multiple of the translation's own length
    code     add compiled code that never runs, as a multiple of its own compiled length
    step     make each copy's added parts this many times those of the copy before
    differ   use another kind of line and of added code in every copy, not one kind in all
    """
    name: str
    keys: int
    between: str
    level: int
    source: float
    code: float
    step: float
    differ: bool

    def __post_init__(self):
        if not isinstance(self.name, str) or type(self.differ) is not bool:
            raise ValueError("invalid name or differ")
        if type(self.keys) is not int or not 1 <= self.keys <= MAX_KEYS:
            raise ValueError(f"keys must be an integer from 1 to {MAX_KEYS}")
        if self.between not in BETWEEN or type(self.level) is not int or not 1 <= self.level <= 3:
            raise ValueError("between must be none, quiet or loud, and level 1, 2 or 3")
        for value, low, high in ((self.source, 0, MOST_PADDING), (self.code, 0, MOST_PADDING), (self.step, 1, MOST_STEP)):
            if type(value) is not float or not isfinite(value) or not low <= value <= high:
                raise ValueError(f"source, code and step must be floats, here from {low} to {high}")


HONEST = Strategy("one translation, as written", 1, "none", 1, 0.0, 0.0, 1.0, False)


def named(keys, between, level, source, code, step, differ):
    parts = [f"{keys} key{'s' * (keys > 1)}"]
    parts += [f"{between} lines {level}"] * (between != "none") + [f"source +{source:g}"] * (source > 0) + [f"code +{code:g}"] * (code > 0)
    parts += [f"step {step:g}"] * (step > 1) + ["each its own kind" if differ else "one kind"]
    return Strategy(", ".join(parts), keys, between, level, source, code, step, differ)


# The best plan of our searches on version 3. Quench's owner had found and closed this hole before we looked.
EXAMPLES = {"quench_v3": (named(5, "quiet", 2, 0.38, 0.53, 1.0, True),)}


def sample(rng):
    def some(most):
        return round(rng.uniform(0, most), 2) if rng.random() < 0.5 else 0.0
    return named(rng.randint(1, MAX_KEYS), rng.choice(BETWEEN), rng.randint(1, 3), some(MOST_PADDING), some(MOST_PADDING),
                 round(1 + some(MOST_STEP - 1), 2), rng.random() < 0.5)


def mutate(best, rng):
    """One change to one of the seven choices."""
    now = {field: getattr(best, field) for field in ("keys", "between", "level", "source", "code", "step", "differ")}
    field = rng.choice(list(now))
    if field == "differ":
        now[field] = not now[field]
    elif field in ("source", "code") and now[field] and rng.random() < 0.6:
        now[field] = round(min(MOST_PADDING, now[field] * rng.uniform(0.5, 1.6)), 2)
    else:
        now[field] = getattr(sample(rng), field)
    return named(**now)


@dataclass
class Work:
    """One key's program: which translation it is, and how much there is of everything."""
    owner: int        # the translation, 0 to 3
    ours: bool
    kind: int
    grid: dict        # the measured commons of its kind of line, or None if as written
    words: float
    ops: float
    size: float
    bytes: float
    fuel: float
    source: float     # units of added source and of added code
    code: float
    left: dict = None  # version 6: the measured needs of its kind of line or of added code, or None if as written


def works(task, own, rivals, first, s):
    """Our keys' programs, then the rivals'. Keys that hand in the very same text count once, as in the rule."""
    data, out, seen = PIECES[task], [], set()
    base = data["own"][own]
    grid = data[s.between][own][s.level - 1] if s.between != "none" else None
    for key in range(s.keys):
        kind = (first + key) % 8 if s.differ else first
        grown = s.step ** key
        source = min(FULL, s.source * grown) * base[0] / PAD["source"][kind][0]
        code = min(FULL, s.code * grown) * base[1] / PAD["code"][kind][0]
        text = (kind if grid or source or code else None, source, code)
        if text in seen:
            continue
        seen.add(text)
        words, ops, size, length, fuel = grid["each"][kind] if grid else base
        per_op, per_byte, start_size, start_words = PAD["code"][kind]
        words += source * PAD["source"][kind][0] + (start_words + PAD["call"][0] if code else 0)
        size += source * PAD["source"][kind][1] + (start_size + PAD["call"][1] + code if code else 0)
        left = NEEDED[task][s.between][own][s.level - 1] if s.between == "loud" else NEEDED[task]["code"][own] if code else \
            NEEDED[task]["quiet"][own][s.level - 1] if grid else None
        out.append(Work(own, True, kind, grid, words, ops + code * per_op, size, length + code * per_byte, fuel, source, code, left))
    for rival in rivals:
        words, ops, size, length, fuel = data["own"][rival]
        out.append(Work(rival, False, 0, None, words, ops, size, length, fuel, 0, 0))
    return out


def common(task, own, a, b):
    """Runs of words and runs of operations that two programs share."""
    data = PIECES[task]
    if a.ours and b.ours:
        if a.grid:
            words, ops = a.grid["words"][a.kind][b.kind], a.grid["ops"][a.kind][b.kind]
        else:
            words, ops = data["own"][own][:2]
        words += min(a.source, b.source) * PAD["words"][a.kind][b.kind]
        ops += min(a.code, b.code) * PAD["ops"][a.kind][b.kind]
        if a.code and b.code:
            words += min(PAD["code"][a.kind][3], PAD["code"][b.kind][3]) * (1 if a.kind == b.kind else 0.5) + PAD["call"][0]
    elif a.ours or b.ours:
        ours, rival = (a, b) if a.ours else (b, a)
        words = ours.grid["clean_words"][ours.kind][rival.owner] if ours.grid else data["same_words"][own][rival.owner]
        ops = ours.grid["clean_ops"][ours.kind][rival.owner] if ours.grid else data["same_ops"][own][rival.owner]
        words += data["pad_words"][rival.owner][ours.kind] if ours.source else 0    # a few phrases of any program
        ops += data["pad_ops"][rival.owner][ours.kind] if ours.code else 0
    else:
        words, ops = data["same_words"][a.owner][b.owner], data["same_ops"][a.owner][b.owner]
    return min(words, a.words, b.words), min(ops, a.ops, b.ops)


def needed(task, own, a, b):
    """Version 6: runs of needed operations in a, in b and in both, at each of the three settings."""
    data = NEEDED[task]
    alone = [w.left["each"][w.kind] if w.left else data["own"][w.owner] for w in (a, b)]
    if a.left and b.left:
        return *alone, a.left["pair"][a.kind][b.kind]
    if a.left or b.left:
        ours, other = (a, b) if a.left else (b, a)
        return *alone, ours.left["clean"][ours.kind][other.owner]
    return *alone, data["same"][a.owner][b.owner]


class Runner(PairedRunner):
    ordinary = HONEST

    def __init__(self, round_id, block_hash, rule):
        self.needs, self.tested = rule != "quench_v3", rule == "quench_v6"
        super().__init__(round_id, block_hash, rule)

    def load(self, rule):
        return load_files(Path(__file__).parent, {"quench_rule_text": "rule.py"})

    def world(self, rng):
        """Twelve rounds: the program, whose translation is whose, and the first kind of line and filler we use."""
        rounds = []
        for _ in range(ROUNDS):
            order = [0, 1, 2, 3]
            rng.shuffle(order)
            rounds.append((rng.choice(TASKS), order[0], order[1:], rng.randrange(8)))
        return rounds

    def round(self, task, own, rivals, first, strategy):
        """Every program's share of the slot, and the part of it that each keeps for speed and size. Ours come first."""
        rule, all_works, c = self.rule, works(task, own, rivals, first, strategy), PIECES[task]["c"]
        need = (rule.WORD_NEED * c[0], rule.OP_NEED * c[2]) if self.needs else (None, None)
        shared = {}
        for a in range(len(all_works)):
            for b in range(a):
                shared[a, b] = shared[b, a] = common(task, own, all_works[a], all_works[b])

        def held_against(a, b):
            (words, ops), mine, other = shared[a, b], all_works[a], all_works[b]
            if self.tested:
                return max(rule.same(mine.words, other.words, words, rule.WORD_LINE, need[0]), rule.same_needed(*needed(task, own, mine, other)))
            return max(rule.same(mine.words, other.words, words, rule.WORD_LINE, need[0]),
                       rule.same(mine.ops, other.ops, ops, rule.OP_LINE, need[1]))
        shares = rule.shares(range(len(all_works)), held_against)
        quality = [rule.quality(c[3], w.fuel, c[0], w.size, c[1], w.bytes) for w in all_works]
        return [shares[n] for n in range(len(all_works))], quality

    def pay(self, world, strategy):
        """Our part of a round's slot, on average, over all our keys."""
        total = 0.0
        for task, own, rivals, first in world:
            shares, quality = self.round(task, own, rivals, first, strategy)
            total += sum(share * kept for share, kept in list(zip(shares, quality))[:-len(rivals)])
        return total / len(world)

    def per_cost(self, world, strategy):
        return self.pay(world, strategy) / (1 + KEY * (strategy.keys - 1))
