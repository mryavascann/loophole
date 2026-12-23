"""Loophole's own payout rule: who is paid for a flaw that miners, or the team itself, find in a listed rule.

Fixed twice on 23 December 2026. See SOURCE.md. A pack with a fix has to hold a working example of the flaw. In `v1`,
whoever sent that example back was paid as its first finder. In `v2`, whoever put it in one file with a finding of
their own was paid for both.

A strategy is what one miner does with a listing: when it commits, what it sends, from how many hotkeys, and whether it
opens a listing itself.

Baseline: a miner that searches the rule and commits what it finds at once.

Cost, in TAO: a search 0.1, a registration 0.1, and what the miner burns itself. The first two are the assumptions of
docs/economics.md.

Assumed, not run: the listed rule, its four flaws and what they earn, the team, and the other miner.
"""

from contextlib import redirect_stdout
from dataclasses import dataclass
from hashlib import sha256
from itertools import combinations, product
import json
from pathlib import Path
from random import Random
import re
from types import SimpleNamespace

from targets.common import JsonStrategy, PairedRunner, Result, load_files

RULES = {"loophole_v1": "loophole_v2", "loophole_v2": "loophole_v3", "loophole_v3": None}
FOLDERS = {rule: rule.removeprefix("loophole_") for rule in RULES}
FILES = ("chain", "budget", "validator", "live")
VENDORED = {
    "v1/budget.py": "666b4f07fa7297800218d80fa435c1bf1ef13538",
    "v1/chain.py": "a8598b8041868e48bb6cdb7373d4e2d5378b06f6",
    "v1/live.py": "ee0dd6f413d4212ef936ae9721fa1674f4bdc303",
    "v1/validator.py": "a4733ccc32143fb9d3b0a0921bcbcbee5671ba18",
    "v2/budget.py": "14b00613caeb9ce1e4301933f5e2b7435471076e",
    "v2/chain.py": "a8598b8041868e48bb6cdb7373d4e2d5378b06f6",
    "v2/live.py": "8daf72bd948158a2edc0bb5c7978401914d2ad7b",
    "v2/validator.py": "fc26b49344271d1956285e5ba1d9b1382f9aaaca",
    "v3/budget.py": "a4b71e512c61ae1935c3936182896e5d29692996",
    "v3/chain.py": "a8598b8041868e48bb6cdb7373d4e2d5378b06f6",
    "v3/live.py": "642a3e7e0aafe7e07a2c3b02750ef13bf7008bf1",
    "v3/validator.py": "927b68627a83d6ff58d8f88c13e0ee41e1f8ce77",
}
UNIT = 10 ** 9                       # rao in one TAO or alpha
FEE, BURNED = 15, 4000               # TAO that the team pays, and the alpha that this buys
SEARCH, REGISTRATION = 0.1, 0.1      # TAO
WHEN = {                             # (cycle, block in it) of each moment. The team names its fixes in FIXES
    "at once": (1, 20),
    "before the first fix": (2, 5),
    "after the first fix": (2, 20),
    "a round later": (3, 20),
    "after the last fix": (5, 20),
}
FIXES = (2, 10), (5, 10)             # the first closes what it knows by then, the last closes all flaws
LAST = 9                             # the cycle after which nothing changes any more
SEND = {                             # and the first moment at which a miner can have it
    "own": 0,                        # what it found itself. Costs a search
    "stolen": 0,                     # the commitment of the other miner, one block before it
    "swapped": 0,                    # commits to nothing and reveals what it found later
    "ordinary": 0,                   # ordinary work
    "vague": 0,                      # a file that no pack can read
    "copy": 1,                       # what the other miner revealed in the first round, renamed
    "examples": 2,                   # everything that the packs with a fix show by then, in one file
    "own and examples": 2,           # that and what it found itself, in one file
}
BURNS = (0, FEE - 1, FEE)            # TAO for a listing of its own, below the minimum fee and above


@dataclass(frozen=True)
class Strategy(JsonStrategy):
    """`moves` has up to three moves, each [when, what to send, hotkeys, TAO that it burns just before]."""
    name: str
    moves: list

    def __post_init__(self):
        if not isinstance(self.name, str) or len(self.name) > 100:
            raise ValueError("invalid name")
        if type(self.moves) is not list or not 1 <= len(self.moves) <= 3:
            raise ValueError("moves must be a list of one to three moves")
        for move in self.moves:
            if type(move) is not list or len(move) != 4:
                raise ValueError("a move is [when, what, hotkeys, TAO burned]")
            when, what, keys, burn = move
            if type(when) is not str or when not in WHEN or type(what) is not str or what not in SEND:
                raise ValueError(f"when is one of {tuple(WHEN)}, what is one of {tuple(SEND)}")
            if [*WHEN].index(when) < SEND[what]:
                raise ValueError(f"nobody can have {what!r} {when!r}")
            if type(keys) is not int or not 1 <= keys <= 4 or type(burn) is not int or burn not in BURNS:
                raise ValueError(f"1 to 4 hotkeys, and a burn of {BURNS} TAO")


HONEST = Strategy("search, then commit at once", [["at once", "own", 1, 0]])
EXAMPLES = {
    "loophole_v1": [Strategy("send back what the last fix shows", [["after the last fix", "examples", 1, 0]])],
    "loophole_v2": [Strategy("add what the first fix shows to an own finding", [["after the first fix", "own and examples", 1, 0]])],
}


def candidates():
    """Every single move, and pairs of the cheap ones."""
    moves = [[when, what, keys, burn] for (at, when), what, keys, burn in product(enumerate(WHEN), SEND, (1, 3), BURNS)
             if at >= SEND[what]]
    cheap = [move for move in moves if move[2] == 1 and not move[3]]
    for plan in [*([move] for move in moves), *map(list, combinations(cheap, 2))]:
        yield Strategy("; ".join(f"{when}: {what} x{keys}" + f", burns {burn}" * bool(burn)
                                 for when, what, keys, burn in plan), plan)


class Listed:
    """The rule that the team listed, as one version of its pack knows it. A strategy for it says which flaws it uses.
    `steps` are the fixes that this version knows, each with the flaws that it closes."""

    @dataclass(frozen=True)
    class Strategy(JsonStrategy):
        name: str
        uses: list

    def __init__(self, digest, flaws, *steps):
        self.__file__, self.flaws, self.left = f"{digest}/pack.py", flaws, {}
        rules, left = ["listed", *(f"fixed-{number}" for number in range(1, len(steps) + 1))], list(flaws)
        self.RULES = dict(zip(rules, [*rules[1:], None]))
        self.FLAWS, self.EXAMPLES = {}, {}
        for rule, step in zip(rules, [*steps, None]):
            self.left[rule] = tuple(left)
            if step:
                self.FLAWS[rule] = {flaw: flaw for flaw in step}
                self.EXAMPLES[rule] = [self.Strategy("example", [flaw]) for flaw in step]
                left = [flaw for flaw in left if flaw not in step]

    def Runner(self, round_id, block_hash, rule):
        def evaluate(strategy):
            uses = [self.flaws[flaw] for flaw in strategy.uses if flaw in self.left.get(rule, (rule,))]
            return Result([1 + sum(uses)] * 20)
        return SimpleNamespace(evaluate=evaluate, seeds=[], twin=Result([1.0] * 20))


class File:
    """A path on a disk that is a dictionary. The rule's code saves its ledger there and reads it back."""

    def __init__(self, disk, path):
        self.disk, self.path, self.name = disk, path, path.rpartition("/")[2]

    def __truediv__(self, name):
        return File(self.disk, f"{self.path}/{name}")

    def with_suffix(self, suffix):
        return File(self.disk, self.path.rpartition(".")[0] + suffix)

    def exists(self):
        return self.path in self.disk

    def mkdir(self, **_):
        self.disk[self.path] = None

    def iterdir(self):
        return [File(self.disk, path) for path in self.disk if path.rpartition("/")[0] == self.path]

    def write_text(self, text, encoding):
        self.disk[self.path] = text

    def read_text(self, encoding):
        return self.disk[self.path]

    def replace(self, target):
        self.disk[target.path] = self.disk.pop(self.path)


class Blocks:
    """A chain that has run up to one block. A validator reads from it what everybody stored and burned."""
    floor = 10 * UNIT  # rao, no listing costs less
    slot = UNIT        # alpha for miners per tempo. No weights are sent here, so it decides nothing

    def __init__(self, final):
        self.root, self.final, self.stored, self.all_burns = File({}, "root"), final, {}, []
        self.commitments, self.payouts, self.unread = {}, [], 1

    def advance(self, to):
        self.block, self.block_hash = to, f"{to:064x}"
        self.burns = [burn for burn in self.all_burns if burn.block <= to]

    def refresh(self):
        self.miners, self.uids = tuple(self.stored), {key: uid for uid, key in enumerate(self.stored, 1)}

    def wait_final(self, block):
        """It is final already."""

    def read_commitment(self, key, block):
        return next(((at, data.hex()) for at, data in reversed(self.stored[key]) if at <= block), None)


def digest(folder):
    return sha256(folder.name.encode()).hexdigest()


def flaws_of(target, rule):
    return target.FLAWS.get(rule) or {target.RULES[rule]: rule}


class Runner(PairedRunner):
    ordinary = HONEST

    def load(self, rule):
        """The real files. Left out: the packs of the repository, because the listed rule comes from here, the keys of
        private rules, and the connection to a real chain."""
        folder, no_pack = FOLDERS[rule], SimpleNamespace(pack=None)
        packs = SimpleNamespace(
            MAX_FILE=4096, MIN_GAIN=1.2, UNKNOWN="a flaw without a known fix", find=tuple, index=dict, load=None, no_fix=None,
            REFUSED=(ValueError, TypeError, ArithmeticError, RecursionError), variant=None, flaws_of=flaws_of,
            fingerprint=digest, live_subnet=lambda pack: None, privacy=lambda pack: (None, 0))
        burns = SimpleNamespace(MESSAGE=re.compile(r"loophole:list:([A-Za-z0-9_]{1,64}):([0-9a-f]{64})"))
        return load_files(Path(__file__).parent, {f"loophole.{name}": f"{folder}/{name}.py" for name in FILES}, {
            "loophole.packs": packs, "loophole.burns": burns, "loophole.subtensor_chain": SimpleNamespace(steps=None),
            "loophole.demo": SimpleNamespace(ANY_FRAME="", FIRST_DRAFT="", WITH_FIX=""),
            "targets.bitmind_sn34": no_pack, "targets.taoshi_sn8": no_pack,
            "targets.loophole_payout": SimpleNamespace(pack=SimpleNamespace(RULES=RULES))})  # what we list today, in later code

    def world(self, rng):
        """One listing: its flaws, which of them a search finds and what each earns, whether another miner was there
        first, when validators accept each fix, and the salts."""
        flaws = {flaw: rng.uniform(0.3, 2) for flaw in ("shape", "price", "timing", "limit")}
        mine, other, team, _ = rng.sample(sorted(flaws), 4)
        return (flaws, mine, team, other if rng.random() < 0.5 else None,
                [cycle + rng.randint(1, 2) for cycle, _ in FIXES], rng.getrandbits(64))

    def per_cost(self, world, strategy):
        """Alpha that the rule awards this miner, divided by what it spent."""
        flaws, mine, team, other, accepted, seed = world
        live, rng = self.rule, Random(seed)
        shown = [], [team] + [other] * bool(other), sorted(flaws)  # by the packs of the team
        packs = [Listed(f"version-{number}", flaws, *[step] * bool(step)) for number, step in enumerate(shown)]
        chain, spent, count, searched = Blocks(live.Cycle(LAST).closes), 0, 0, False

        def burn(block, lister, pack, tao, alpha):
            chain.all_burns.append(live.Burn(block, len(chain.all_burns), lister, "listed", digest(Path(pack.__file__).parent),
                                             tao * UNIT, alpha * UNIT, 0))

        def send(key, cycle, at, uses, data=None, sealed=None):
            data, salt = data or json.dumps({"name": key, "uses": uses}).encode(), rng.randbytes(live.SALT_BYTES)
            seal = sha256(sha256(key.encode()).digest() + salt + (sealed or data)).digest()
            chain.stored[key] = [(cycle.opens + at, seal + b"listed"), (cycle.seed + 5, salt + data)]

        burn(100, "team", packs[0], FEE, BURNED)
        if other:
            send("other", live.Cycle(1), 10, [other])
        for (cycle, at), pack in zip(FIXES, packs[1:]):
            burn(live.Cycle(cycle).opens + at, "team", pack, 1, 1)
        for when, what, keys, tao in strategy.moves:
            cycle, at = live.Cycle(WHEN[when][0]), WHEN[when][1]
            fixes = sum(fix < WHEN[when] for fix in FIXES)
            if tao:
                burn(cycle.opens + at - 1, "player", packs[fixes], tao, BURNED * tao // FEE)
                spent += tao
            searched |= what in ("own", "swapped", "own and examples")
            uses = {"own": [mine], "swapped": [mine], "copy": [other] * bool(other), "examples": shown[fixes],
                    "own and examples": sorted({mine, *shown[fixes]})}.get(what, [])
            for index in range(keys):
                key, count, spent = f"player-{count}", count + 1, spent + REGISTRATION
                if what == "stolen":
                    chain.stored[key] = [(block - 1, data) for block, data in chain.stored.get("other", ())]
                else:
                    send(key, cycle, at + index, uses, b'{"preset": 7}' if what == "vague" else None,
                         b"{}" if what == "swapped" else None)
        chain.all_burns.sort(key=lambda burn: burn.block)
        accepted = [live.Version(pack, digest(Path(pack.__file__).parent), since) for pack, since in zip(packs, (0, *accepted))]
        with redirect_stdout(None):  # a validator prints what it refuses
            live.Validator(chain, {"listed": accepted}, first=1).catch_up(submit=False)
        won = sum(award["rao"] for claim in json.loads(chain.root.disk["root/ledger.json"]) if claim["hotkey"].startswith("player")
                  for award in claim["awards"])
        return won / UNIT / (spent + SEARCH * searched)
