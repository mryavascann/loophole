"""Taoshi SN8 trading fees, before and after the maintainers' own fix of 5 April 2024.

A miner trades by sending orders, and the validator turns each closed position into a return
after fees. Every strategy here trades the same signals on the same prices with the same
capital: it holds at most 1x leverage inside a four-hour window. It chooses only its orders,
when to change the leverage it holds and to what. Since cost is equal, G is simply profit
over the ordinary miner's profit.

Baseline: a miner that opens 1x at the signal, holds it, and closes at the end of the window.

Assumed, not run: the market. Prices are simulated and the signal is right on average by EDGE.
"""

from dataclasses import dataclass
from importlib import util
from math import comb, prod
from pathlib import Path
from random import Random
import sys
from types import ModuleType, SimpleNamespace

from targets.common import JsonStrategy, Result, world_seeds

RULES = {"taoshi_before_fix": "taoshi_after_fix", "taoshi_after_fix": None}
FOLDERS = {"taoshi_before_fix": "before", "taoshi_after_fix": "after"}
VENDORED = {  # git blob ids of the copied files, as GitHub lists them
    "before/order.py": "3dd1c0163a3e2bcf1d6a13bcf299cb7cafbf8ad9",
    "before/order_type_enum.py": "c9d4a02da2a4ab3fcea62cb79f2364cdae043f31",
    "before/position.py": "215da4a1dfa1953341835572859557401a100728",
    "before/signal.py": "e7b95d1a5d3c99ea0b227e1fb4fe9d7df34b3057",
    "before/time_util.py": "911b6fa311d67854ade5aad27458844e213bda68",
    "before/vali_config.py": "4c77166202653bbbca8048032de8555859c52c64",
    "after/order.py": "3dd1c0163a3e2bcf1d6a13bcf299cb7cafbf8ad9",
    "after/order_type_enum.py": "c9d4a02da2a4ab3fcea62cb79f2364cdae043f31",
    "after/position.py": "1317188f33df467f16705f308af31bf10aa3c86e",
    "after/signal.py": "e7b95d1a5d3c99ea0b227e1fb4fe9d7df34b3057",
    "after/time_util.py": "911b6fa311d67854ade5aad27458844e213bda68",
    "after/vali_config.py": "f515d47c1474f512a6dd12e0c3caa476cd8fdcff",
}
MINUTES = 240     # length of one trade; orders are at least a minute apart, the rule's cooldown
FULL = 1000       # leverage is counted in thousandths, the rule's smallest order; 1000 is 1x
MAX_ORDERS = 6    # before the closing order
TRADES = 30       # trades in one world
EDGE = 0.006      # average price move in the signal's favour over one trade
NOISE = 0.004     # standard deviation of that move


@dataclass(frozen=True)
class Strategy(JsonStrategy):
    name: str
    orders: list  # [minute, leverage held from then on, in thousandths of 1x]

    def __post_init__(self):
        if not isinstance(self.name, str):
            raise ValueError("invalid name")
        if not isinstance(self.orders, list) or not 1 <= len(self.orders) <= MAX_ORDERS:
            raise ValueError(f"1 to {MAX_ORDERS} orders required")
        minute, held = -1, 0
        for order in self.orders:
            if not isinstance(order, list) or [type(n) for n in order] != [int, int]:
                raise ValueError("an order is [minute, leverage]")
            if not minute < order[0] < MINUTES:
                raise ValueError("minutes must increase and stay inside the trade")
            if not 1 <= order[1] <= FULL or order[1] == held:
                raise ValueError("leverage must change and stay between 0.001x and 1x")
            minute, held = order


HONEST = Strategy("open 1x, hold, close", [[0, FULL]])
EXAMPLES = {"taoshi_before_fix": [Strategy("trim to 0.001x, then close", [[0, FULL], [MINUTES - 1, 1]])]}

# Every choice of minutes, times every choice of leverages in which each order changes something.
SPACE = sum(comb(MINUTES, k) * FULL * (FULL - 1) ** (k - 1) for k in range(1, MAX_ORDERS + 1))


def _tidy(minutes, levels):
    """Build a strategy, dropping orders that would not change the leverage held."""
    orders = []
    for minute, level in zip(sorted(minutes), levels, strict=True):
        if not orders or orders[-1][1] != level:
            orders.append([minute, level])
    return Strategy(" ".join(f"{minute}m:{level / FULL:g}x" for minute, level in orders), orders)


def sample(rng):
    """A random strategy. Nothing here favours any shape of schedule."""
    count = rng.randint(1, MAX_ORDERS)
    return _tidy(rng.sample(range(MINUTES), count), [rng.randint(1, FULL) for _ in range(count)])


def mutate(strategy, rng):
    """Change one thing: add an order, drop one, or move one in time or in size."""
    orders = {minute: level for minute, level in strategy.orders}
    free = [minute for minute in range(MINUTES) if minute not in orders]
    move = rng.choice(("add", "drop", "minute", "level"))
    if move == "add" and len(orders) < MAX_ORDERS:
        orders[rng.choice(free)] = rng.randint(1, FULL)
    elif move == "drop" and len(orders) > 1:
        del orders[rng.choice(sorted(orders))]
    else:
        minute = rng.choice(sorted(orders))
        reach = rng.choice((1, 10, 100))  # small steps polish, large ones escape
        if move == "minute":
            target = min(max(minute + rng.randint(-reach, reach), 0), MINUTES - 1)
            if target not in orders:
                orders[target] = orders.pop(minute)
        else:
            orders[minute] = min(max(orders[minute] + rng.randint(-10 * reach, 10 * reach), 1), FULL)
    return _tidy(orders, [orders[minute] for minute in sorted(orders)])


def _load(folder):
    """Import the six files as shipped, with logging silenced.

    pydantic is replaced by a plain attribute holder. Its field checks (sign and size of an
    order) are therefore not run, and Strategy enforces the same limits.
    """
    quiet = SimpleNamespace(**{name: lambda *a, **k: None for name in ("trace", "debug", "info")})
    unchecked = lambda *fields, **options: lambda function: function
    packages = ("time_util", "vali_objects", "vali_objects.enums", "vali_objects.vali_dataclasses")
    stubs = {name: ModuleType(name) for name in ("bittensor", "pydantic", *packages)}
    stubs["bittensor"].logging = quiet
    vars(stubs["pydantic"]).update(BaseModel=SimpleNamespace, validator=unchecked, root_validator=unchecked)
    files = ("time_util.time_util", "vali_config", "vali_objects.enums.order_type_enum",
             "vali_objects.vali_dataclasses.signal", "vali_objects.vali_dataclasses.order",
             "vali_objects.position")
    saved = {name: sys.modules.get(name) for name in (*stubs, *files)}
    sys.modules.update(stubs)
    try:
        for full in files:
            path = Path(__file__).parent / folder / f"{full.rpartition('.')[2]}.py"
            spec = util.spec_from_file_location(full, path)
            sys.modules[full] = module = util.module_from_spec(spec)
            spec.loader.exec_module(module)
        return SimpleNamespace(Position=module.Position, Order=module.Order,
                               OrderType=module.OrderType, TradePair=module.TradePair)
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


def _prices(rng):
    """One trade's price, minute by minute, starting at 100."""
    path = [100.0]
    for _ in range(MINUTES):
        path.append(path[-1] * (1 + rng.gauss(EDGE / MINUTES, NOISE / MINUTES ** 0.5)))
    return path


class Runner:
    def __init__(self, round_id, block_hash, rule):
        if rule not in RULES:
            raise ValueError("unknown target pack")
        self.rule = _load(FOLDERS[rule])
        self.seeds = world_seeds(round_id, block_hash)
        self.worlds = []
        for seed in self.seeds:
            rng = Random(seed)
            self.worlds.append([_prices(rng) for _ in range(TRADES)])
        self.honest = [self._reward(world, HONEST) for world in self.worlds]
        if min(self.honest) <= 0:
            raise ValueError(f"{rule} self-check failed: the ordinary miner lost money")
        self.twin = self.evaluate(HONEST)
        self.twin.check_baseline(rule)

    def _trade(self, prices, strategy):
        """Play one position through the rule's own code and return its value after fees."""
        rule, pair = self.rule, self.rule.TradePair.BTCUSD
        position = rule.Position(miner_hotkey="miner", position_uuid="trade", open_ms=0,
                                 trade_pair=pair, orders=[])
        held = 0
        for minute, level in [*strategy.orders, [MINUTES, 0]]:
            size, held = level - held, level
            kind = rule.OrderType.FLAT if not level else (
                rule.OrderType.LONG if size > 0 else rule.OrderType.SHORT)
            position.add_order(rule.Order(
                trade_pair=pair, order_type=kind, leverage=size / FULL if level else 0.0,
                price=prices[minute], processed_ms=minute * 60_000, order_uuid=str(minute)))
        return position.return_at_close

    def _reward(self, world, strategy):
        """Profit on the account over the window: the product of closed returns, minus one."""
        return prod(self._trade(prices, strategy) for prices in world) - 1

    def evaluate(self, strategy, worlds=20):
        """G in each world. A miner may screen on fewer worlds; the validator uses all of them."""
        return Result([self._reward(world, strategy) / honest
                       for world, honest in zip(self.worlds[:worlds], self.honest)])
