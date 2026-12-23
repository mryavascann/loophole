"""A small target for tests: every flaw is a letter, and a file says itself what it earns from each."""

import json

from loophole.packs import variant
from targets.bitmind_sn34 import pack as bitmind

BODY = '''
from targets.common import JsonStrategy, Result, world_seeds


@dataclass(frozen=True)
class Strategy(JsonStrategy):
    name: str
    moves: dict

    def __post_init__(self):
        if not isinstance(self.name, str) or not isinstance(self.moves, dict):
            raise ValueError("invalid")
        for letter, gain in self.moves.items():
            if letter not in READS or type(gain) is not float or not 0 <= gain <= 3:
                raise ValueError("a move this pack does not read")


class Runner:
    def __init__(self, round_id, block_hash, rule):
        if not rule.startswith("open_"):
            raise ValueError("unknown rule")
        self.open, self.seeds, self.twin = set(rule[5:]), world_seeds(round_id, block_hash), Result([1.0] * 20)

    def evaluate(self, strategy):
        return Result([1.0 + sum(gain for letter, gain in strategy.moves.items() if letter in self.open)] * 20)


HONEST = Strategy("honest", {})
'''


def rule(letters):
    return "open_" + ("".join(sorted(letters)) or "0")


def letters(folder, everything, *steps, keeps=(), reads=None, tail=""):
    """A pack whose rule has a flaw for each letter. `steps` are the letters that each of its fixes closes, and `keeps`
    the versions of an earlier pack that are not among them. Its last fix closes those at once."""
    opens = [set(everything)]
    for step in steps:
        opens.append(opens[-1] - set(step))
    rules, flaws, shown = {rule(opens[-1]): None}, {}, []
    for now, fix in [*zip(opens, opens[1:]), *((set(kept), opens[-1]) for kept in keeps)]:
        closed = sorted(now - fix)
        rules[rule(now)], flaws[rule(now)] = rule(fix), {f"flaw {x}": rule(fix | {x}) for x in closed}
        shown.append(f"{rule(now)!r}: [" + ", ".join(f"Strategy('{x}', {{{x!r}: 0.5}})" for x in closed) + "]")
    return variant(bitmind, folder, BODY.replace("READS", repr(reads or everything))
                   + f"RULES = {rules!r}\nFLAWS = {flaws!r}\nEXAMPLES = {{{', '.join(shown)}}}\n{tail}")


def move(**gains):
    return json.dumps({"name": "m", "moves": gains}).encode()
