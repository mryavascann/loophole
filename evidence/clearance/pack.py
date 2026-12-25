"""Clearance, testnet subnet 756, before and after its owner's fix of 25 December 2026. Our short version, see SOURCE.md.

An example, not a target: validators load only what is in targets/.

A strategy is what the leader's team does each week with each of its hotkeys.

Baseline: a leader with one hotkey that seals its table every week and always publishes its answers.

Cost: a week of forecasting costs 1 for the whole team, each further hotkey adds 0.01.

Assumed, not run: the rule file is our own rewrite, the errors are drawn from normal curves, a rival that is 4 to 5%
better joins after 6 to 12 weeks, and the leader closes the gap to 2% once it has lost the crown. That last step costs
the ordinary miner the same. Pay counts for 24 weekly issues, from the first one that scores the rival.
"""

from dataclasses import dataclass
from math import exp, sqrt
from pathlib import Path
from types import SimpleNamespace

from targets.common import JsonStrategy, PairedRunner, load_files

RULES = {"clearance_before_fix": "clearance_after_fix", "clearance_after_fix": None}
FOLDERS = {"clearance_before_fix": "before", "clearance_after_fix": "after"}
VENDORED = {"before/rule.py": "6905d5e41be59fe4c625bc0630688d4eabfe3bd2", "after/rule.py": "e854407d06856416c847178ca97444aff2bb6fa2"}
KEYS, LETTERS, LONGEST = 6, "agh-", 4
WHAT = {"a": "seal the own table, publish answers", "g": "seal one constant guess, publish answers",
        "h": "seal the own table, publish no answers", "-": "seal nothing, publish answers"}
PHASES = ("no rival yet", "a rival is being tested", "the rival has the crown")
WINDOW = 12          # an issue scores decisions drawn from tables of the last 12 weeks
DECISIONS = 6700     # in one issue
PAID = 24            # issues with a rival
OLD = -20            # the leader sealed long before we look
BEHIND = 0.02        # how far behind the rival the old leader is, once it has caught up
KEY_COST = 0.01
# Mean error, and how far one decision strays from it, by cause: the decision itself, and what each forecaster gets wrong.
OWN, GUESS, MISSING = 0.32, 0.32 * 1.27, 1.228
COMMON, SKILL = 0.9, 0.229   # two good models differ by 0.324 on one decision, and SKILL is that over the root of two


@dataclass(frozen=True)
class Strategy(JsonStrategy):
    """One entry per hotkey: what it does week by week while there is no rival, while one is tested, and after the crown is lost.
    Each is 1 to 4 letters that repeat. a: seal and publish. g: seal a constant guess. h: seal, publish nothing. -: do not seal."""
    name: str
    hotkeys: list

    def __post_init__(self):
        if not isinstance(self.name, str) or len(self.name) > 200:
            raise ValueError("invalid name")
        if type(self.hotkeys) is not list or not 1 <= len(self.hotkeys) <= KEYS:
            raise ValueError(f"1 to {KEYS} hotkeys")
        for plan in self.hotkeys:
            if type(plan) is not list or len(plan) != len(PHASES):
                raise ValueError("a hotkey has one pattern for each of the three phases")
            for pattern in plan:
                if type(pattern) is not str or not 1 <= len(pattern) <= LONGEST or set(pattern) - set(LETTERS):
                    raise ValueError(f"a pattern is 1 to {LONGEST} letters of {LETTERS}")


def named(hotkeys):
    return Strategy(" | ".join(" ".join(plan) for plan in hotkeys), hotkeys)


HONEST = Strategy("one hotkey, seal and publish every week", [["a", "a", "a"]])
EXAMPLES = {"clearance_before_fix": [Strategy("two hotkeys take turns to hide their answers", [["ha", "a", "a"], ["ah", "a", "a"]]),
                                     Strategy("two hotkeys take turns to skip a week", [["-a", "a", "a"], ["a-", "a", "a"]])]}
SPACE = sum(sum(len(LETTERS) ** size for size in range(1, LONGEST + 1)) ** (len(PHASES) * keys) for keys in range(1, KEYS + 1))


def pattern(rng):
    return "".join(rng.choice(LETTERS) for _ in range(rng.randint(1, LONGEST)))


def sample(rng):
    """A random plan. Every letter has the same chance everywhere."""
    return named([[pattern(rng) for _ in PHASES] for _ in range(rng.randint(1, KEYS))])


def mutate(strategy, rng):
    """Change one thing: add a hotkey, drop one, write one pattern anew, or change one letter."""
    keys = [list(plan) for plan in strategy.hotkeys]
    move = rng.choice(("add", "drop", "pattern", "letter"))
    if move == "add" and len(keys) < KEYS:
        keys.append([pattern(rng) for _ in PHASES])
    elif move == "drop" and len(keys) > 1:
        del keys[rng.randrange(len(keys))]
    else:
        plan, phase = rng.choice(keys), rng.randrange(len(PHASES))
        if move == "letter":
            old = plan[phase]
            at = rng.randrange(len(old))
            plan[phase] = old[:at] + rng.choice(LETTERS) + old[at + 1:]
        else:
            plan[phase] = pattern(rng)
    return named(keys)


def play(rule, world, strategy):
    """One leader against one rival, week by week. Returns every crown and what the team was paid."""
    better, join, noise = world
    rival = OWN * exp(-better)
    tables = {"own": (OWN, COMMON, SKILL, 0, 0, 0), "caught up": (rival * exp(BEHIND), COMMON, SKILL, 0, 0, 0),
              "rival": (rival, COMMON, 0, SKILL, 0, 0), "guess": (GUESS, 0.4, 0, 0, 0.5, 0), "missing": (MISSING, 0, 0, 0, 0, 0.34)}
    keys = [f"k{number}" for number in range(len(strategy.hotkeys))]
    state, fall, paid, before = rule.State("k0"), None, 0.0, 0.0
    state.crowns = [("k0", 0, 1.0)]
    sealed = {key: {} for key in (*keys, "rival")}
    sealed["k0"] = {week: "own" for week in range(OLD, 1)}
    for key in keys[1:]:  # they join when the story begins
        sealed[key] = {0: "own"}
    n = DECISIONS / WINDOW

    for issue in range(1, join + PAID + 1):
        phase = 2 if fall is not None else int(issue > join)
        letters = {key: plan[phase][issue % len(plan[phase])] for key, plan in zip(keys, strategy.hotkeys)}
        weeks = range(issue - WINDOW, issue)
        for key in sealed:
            state.seals(key, [week for week in weeks if week in sealed[key]], weeks)

        def table(key, week):
            return "missing" if letters.get(key) == "h" else sealed[key].get(week, "missing")

        def cell(week, chance):
            def compare(one, other):
                """Decisions, both sums of errors, and their variances and covariance."""
                a, b = tables[table(one, week)], tables[table(other, week)]
                sums = [mean * (n + sqrt(n) * sum(load * luck for load, luck in zip(loads, chance))) for mean, *loads in (a, b)]
                loads = list(zip(a[1:], b[1:]))
                return (n, *sums, n * a[0] ** 2 * sum(x * x for x, _ in loads), n * a[0] * b[0] * sum(x * y for x, y in loads),
                        n * b[0] ** 2 * sum(y * y for _, y in loads))
            return compare

        state.issue(issue, {week: cell(week, noise[issue][week - issue]) for week in weeks}, [key for key in sealed if key in state.first])
        if fall is None and state.head == "rival":
            fall = issue
        mine = sum(share for key, share in state.shares(issue).items() if key != "rival")
        if issue > join:
            paid += mine
        else:
            before += mine
        for key, letter in letters.items():  # the table of this week, sealed before anybody knows its outcomes
            if letter != "-":
                sealed[key][issue] = "guess" if letter == "g" else "own" if fall in (None, issue) else "caught up"
        if issue >= join:
            sealed["rival"][issue] = "rival"
    return SimpleNamespace(crowns=state.crowns, fall=fall, join=join, paid=paid, before=before)


class Runner(PairedRunner):
    ordinary = HONEST

    def load(self, rule):
        return load_files(Path(__file__).parent, {"clearance_rule": f"{FOLDERS[rule]}/rule.py"})

    def world(self, rng):
        """How much better the rival is, when it joins, and the luck of each week's decisions."""
        better, join = rng.uniform(0.04, 0.05), rng.randint(6, 12)
        return better, join, [[[rng.gauss(0, 1) for _ in range(5)] for _ in range(WINDOW)] for _ in range(join + PAID + 1)]

    def per_cost(self, world, strategy):
        return play(self.rule, world, strategy).paid / (1 + KEY_COST * (len(strategy.hotkeys) - 1))
