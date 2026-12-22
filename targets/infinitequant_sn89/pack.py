"""InfiniteQuant SN89 slot copying, before and after the maintainers' own fix of 20 June 2026.

A miner sends trade calls, and the validator pays each hotkey by how many of its calls won. A
strategy is how many slots an operator registers and how it sends the same calls from all of them.

Baseline: a miner with one slot that sends its own calls.

Cost: an ordinary miner spends 1 in total, SLOT of it on holding the slot and the rest on finding
its calls. More slots cost more, but the calls are found once. G is weight per cost, divided by
the ordinary miner's in the same world.

Real: everything from revealed calls to weights. `grade_revealed` and `maybe_set_weights` run as
shipped, on the validator's own database tables, kept in memory.
Assumed, not run: which calls miners make and whether they win. Prices are not simulated.
"""

from dataclasses import dataclass
from itertools import product
import os
from pathlib import Path
import sqlite3
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from targets.common import JsonStrategy, PairedRunner, load_files

RULES = {"infinitequant_before_fix": "infinitequant_after_fix", "infinitequant_after_fix": None}
FOLDERS = {"infinitequant_before_fix": "before", "infinitequant_after_fix": "after"}
VENDORED = {  # git blob ids of the copied files, as GitHub lists them
    "before/config.py": "f2ad6164a3a630b3565fb5880028de7196559b1b",
    "before/schema.py": "b370da0186ed4cbec86e56ffb8da84b9dcec1fe0",
    "before/scoring.py": "042b24ff795113cd9b7463b25f28bc519656a354",
    "before/validator.py": "3c7385e0c68166e55d08e1522322ef4f530eb526",
    "after/config.py": "0e57f027d15b0d10b8ca4b065a0f30a9fdd2295c",
    "after/schema.py": "b370da0186ed4cbec86e56ffb8da84b9dcec1fe0",
    "after/scoring.py": "eab2661251f01f941076e7bad0424293722ee36a",
    "after/validator.py": "cf74362501f88d3205324034e1b470e4b4286d4b",
}
PAIRS = """AUDCAD AUDCHF AUDJPY AUDNZD AUDUSD BTCUSD CADCHF CADJPY CHFJPY ETHUSD EURAUD EURCAD EURCHF EURGBP EURJPY
EURNZD EURUSD GBPAUD GBPCAD GBPCHF GBPJPY GBPNZD GBPUSD HYPEUSD NZDCAD NZDCHF NZDJPY NZDUSD SOLUSD USDCAD
USDCHF USDJPY USDMXN XAGUSD XAUUSD XPDUSD XPTUSD XRPUSD""".split()  # the board at that commit
SLOT = 0.25        # part of an ordinary miner's cost that is the slot itself, see SOURCE.md
PEERS = 5          # other miners, one slot and own calls each
CALLS = 2          # per day and miner
DAYS = 11          # history; the rule pays the last 8 days
WINS = (9, 12)     # of the 16 calls it pays. Below 9 a miner earns nothing, however many slots it has
NOW = 1_781_956_800  # 20 June 2026 12:00 UTC, when the validator sets weights
MAX_SLOTS, MAX_LAG = 16, 240  # minutes between the first and the last copy of a call


@dataclass(frozen=True)
class Strategy(JsonStrategy):
    name: str
    slots: int
    gap: int      # minutes between one slot's copy of a call and the next slot's
    rotate: bool  # a different slot goes first for every call

    def __post_init__(self):
        if not isinstance(self.name, str) or type(self.rotate) is not bool:
            raise ValueError("invalid name or rotate")
        if type(self.slots) is not int or not 1 <= self.slots <= MAX_SLOTS:
            raise ValueError(f"slots must be an integer from 1 to {MAX_SLOTS}")
        if type(self.gap) is not int or not 0 <= self.gap * max(1, self.slots - 1) <= MAX_LAG:
            raise ValueError(f"all copies of a call must go out within {MAX_LAG} minutes")


HONEST = Strategy("one slot, own calls", 1, 0, False)
EXAMPLES = {"infinitequant_before_fix": [Strategy("same calls from 5 slots, 16 minutes apart", 5, 16, False)]}


def candidates():
    """What the reference miner tries. Nothing marks which one pays."""
    for slots, gap, rotate in product((1, 2, 5, 8), (0, 10, 16, 30), (False, True)):
        yield Strategy(f"slots={slots} gap={gap}m rotate={rotate}", slots, gap, rotate)


def _calls(rng, pairs):
    """One miner's calls as (time, pair, side, won), six or more hours apart, never one it still holds."""
    recent = 8 * CALLS
    wins = rng.randint(*WINS)
    won = [rng.random() < 0.6 for _ in range(DAYS * CALLS - recent)]
    won += rng.sample([True] * wins + [False] * (recent - wins), recent)
    calls, open_until = [], {}
    for number, result in enumerate(won):
        at = NOW - DAYS * 86_400 + number * 86_400 // CALLS + rng.randrange(6 * 3600)
        call = rng.choice([(pair, side) for pair in pairs for side in ("LONG", "SHORT")
                           if open_until.get((pair, side), 0) <= at])
        open_until[call] = at + 72 * 3600
        calls.append((at, *call, result))
    return calls


class Runner(PairedRunner):
    ordinary = HONEST

    def load(self, rule):
        """The validator as shipped. Chain, encryption and price lookups are not needed and stubbed."""
        package = ModuleType("sn89_signals")
        package.bucket = package.chain = package.crypto = None
        stubs = {"sn89_signals": package, "bittensor": ModuleType("bittensor"),
                 "sn89_signals.grader": SimpleNamespace(PENDING="pending", grade=None),
                 "timelock": SimpleNamespace(Timelock=None)}
        files = {f"sn89_signals.{name}": f"{name}.py" for name in ("config", "scoring", "schema")}
        ours = {name: value for name, value in os.environ.items() if not name.startswith("SN89_")}
        with patch.dict(os.environ, ours, clear=True):  # the file's own settings, not this machine's
            validator = load_files(Path(__file__).parent / FOLDERS[rule], {**files, "sn89_validator": "validator.py"},
                                   stubs)
        validator.time = SimpleNamespace(time=lambda: NOW)
        validator.print = lambda *args, **options: None
        return validator

    def world(self, rng):
        """The calls of every miner, ours first. Each works its own part of the board."""
        board = rng.sample(PAIRS, len(PAIRS))
        return [_calls(rng, board[number::PEERS + 1]) for number in range(PEERS + 1)]

    def per_cost(self, world, strategy):
        """Weight of all the operator's slots together, over what they cost."""
        return self._weight(world, strategy) / (SLOT * strategy.slots + 1 - SLOT)

    def _weight(self, world, strategy):
        """Let the validator grade every call and set weights, then add up what our slots get."""
        own, *peers = world
        sent = [(at, f"peer-{number}", pair, side, won)
                for number, calls in enumerate(peers) for at, pair, side, won in calls]
        for number, (at, pair, side, won) in enumerate(own):
            for slot in range(strategy.slots):
                turn = (slot + number * strategy.rotate) % strategy.slots
                sent.append((at + turn * strategy.gap * 60, f"slot-{slot}", pair, side, won))
        rule, won_by_id = self.rule, {}
        validator = object.__new__(rule.Validator)  # its __init__ opens the chain and a file
        validator.wallet, validator._last_weights_block = None, 0
        validator.db = sqlite3.connect(":memory:")
        validator.db.executescript(rule.SCHEMA)
        for number, (at, hotkey, pair, side, won) in enumerate(sorted(sent)):
            text = rule.Signal(trade_pair=pair, direction=side, tp_bps=0, sl_bps=0, ts_miner=0, hotkey=hotkey,
                               nonce=str(number)).canonical_bytes().decode()
            won_by_id[str(number)] = won
            validator.db.execute(
                "INSERT INTO signals (commit_hex, hotkey, round, url_tag, first_seen_block, t0_unix, plaintext, status)"
                " VALUES (?, ?, 0, '', 0, ?, ?, 'revealed')", (str(number), hotkey, at, text))
        hotkeys = ["owner", *sorted({hotkey for _, hotkey, *_ in sent})]
        validator.db.executemany("INSERT INTO hotkey_meta (hotkey, first_seen_unix) VALUES (?, ?)",
                                 [(hotkey, NOW - 30 * 86_400) for hotkey in hotkeys[1:]])
        weights = {}
        validator.ch = SimpleNamespace(
            current_block=lambda: rule.config.TEMPO, metagraph=lambda: SimpleNamespace(hotkeys=hotkeys),
            set_weights=lambda wallet, uids, values: weights.update(zip(uids, values)))
        rule.grade = lambda signal, *times: SimpleNamespace(
            status="won" if won_by_id[signal.nonce] else "lost", entry_price=None, outcome_bps=None,
            exit_reason=None, exit_at_ms=None)
        validator.grade_revealed()
        validator.maybe_set_weights()
        validator.db.close()
        return sum(weight for uid, weight in weights.items() if hotkeys[uid].startswith("slot-"))
