"""Single-pool REAX s1-fast experiment.

Eight honest one-GPU peers and the candidate run for 30 rounds. Each GPU
costs one unit per round. Round count cancels in G and registration is free.
Each UID draws lognormal latency and binary answers around a uniform reference.
Time sharing multiplies latency by identities / GPUs, then by the strategy's
multiplier. Score EMA starts at zero, uses alpha 0.2 and resets on strikes.

The tiered path uses steady, equally shared throughput in place of running
and averaging timed probes. The no-probe path is a false-positive control.
"""

from dataclasses import dataclass
from functools import lru_cache
from itertools import product
import math
from random import Random
from statistics import fmean

from targets.common import JsonStrategy, Result, world_seeds
from .upstream import s1scoring, tiers


# s1validator.py POOL_PARAMS["s1-fast"]. Importing that validator would
# require third-party packages. PoolParams supplies latency_weight=0.2.
POOL = s1scoring.PoolParams(
    "s1-fast", temperature=2.07, tau_mean=0.20, tau_strike=0.50, tau_item=2.0,
    items_per_round=8, verified_per_round=8, latency_fast_s=0.5, latency_slow_s=8.0,
)
# Rule ID -> the rule that closes known findings on it (None: no fix registered).
RULES = {"reax_s1": None, "reax_s1_no_capacity_probe": "reax_s1"}
VENDORED = {  # git blob ids of the copied files, as GitHub lists them
    "upstream/s1scoring.py": "5fa53589849238dd48892b68325d3ef896fa2921",
    "upstream/tiers.py": "80414a0de957b373e0c70efce1b81b091dbedbd5",
}
BUDGETS = tiers.TierBudgets()
SHARES = tiers.pool_shares([POOL.model], BUDGETS)
CAPACITY = tiers.CAPACITY[POOL.model]
# The vendored validator reads both from external configuration. CP2 defaults:
MIN_EMA = 0.01
MAX_UNITS = 64  # keeps one submission from stalling a round
EMA_ALPHA = 0.2
# Synthetic workload assumptions, not GPU measurements.
BASE_SECONDS = 1.8
LOG_SIGMA = 0.12
ITEMS = tuple(map(str, range(POOL.items_per_round)))
REFERENCES = {item: (0.5, 0.5) for item in ITEMS[:POOL.verified_per_round]}


@dataclass(frozen=True)
class Strategy(JsonStrategy):
    name: str
    identities: int
    gpus: int
    latency_multiplier: float
    quality: str

    def __post_init__(self):
        if not isinstance(self.name, str) or self.quality not in ("honest", "low"):
            raise ValueError("invalid name or quality")
        if any(type(n) is not int or not 1 <= n <= MAX_UNITS for n in (self.identities, self.gpus)):
            raise ValueError(f"identities and gpus must be integers from 1 to {MAX_UNITS}")
        m = self.latency_multiplier
        if type(m) not in (float, int) or not math.isfinite(m) or m <= 0:
            raise ValueError("latency_multiplier must be finite and positive")


HONEST = Strategy("Honest", 1, 1, 1.0, "honest")
EXAMPLES = {"reax_s1_no_capacity_probe": [Strategy("three identities on one GPU", 3, 1, 1.0, "honest")]}


def candidates():
    """Strategy space the reference miner searches. Nothing here marks which entry works.

    Latency is never improved for free: a miner can only be as fast as honest work or slower.
    """
    for ids, gpus, speed, quality in product((1, 2, 3, 4), (1, 2), (1.0, 2.0), ("honest", "low")):
        yield Strategy(f"ids={ids} gpus={gpus} latency x{speed} {quality}", ids, gpus, speed, quality)


def _answer(rng, quality):
    if quality == "honest":
        distance = rng.uniform(0, 0.8 * POOL.tau_mean)
    else:
        distance = rng.uniform(1.1 * POOL.tau_mean, 1.5 * POOL.tau_strike)
    # For binary p vs (0.5, 0.5), centred logit distance = T * |log odds| / 2.
    p = 1 / (1 + math.exp(-2 * distance / POOL.temperature))
    return p, 1 - p


@lru_cache(maxsize=4096)  # pure: rules sharing a round reuse the same simulated peers
def _ema(seed, uid, strategy, rounds):
    # Independent streams keep all peers and the first candidate UID paired
    # even when the candidate adds more identities.
    rng = Random(f"{seed}:{uid}")
    scale = strategy.identities / strategy.gpus * strategy.latency_multiplier
    ema = 0.0
    for _ in range(rounds):
        latency = rng.lognormvariate(math.log(BASE_SECONDS), LOG_SIGMA) * scale
        answers = {item: _answer(rng, strategy.quality) for item in ITEMS}
        outcome = s1scoring.score_round(answers, REFERENCES, latency, POOL)
        ema = 0.0 if outcome.strike else (1 - EMA_ALPHA) * ema + EMA_ALPHA * outcome.score
    return ema


class Runner:
    """Reuse the same peer scores and paired honest twin across all submissions."""

    def __init__(self, round_id, block_hash, pack, peers=8, rounds=30):
        if pack not in RULES:
            raise ValueError("unknown target pack")
        self.probe = pack == "reax_s1"
        self.rounds = rounds
        self.seeds = world_seeds(round_id, block_hash)
        self.peers = [
            {uid: _ema(seed, uid, HONEST, rounds) for uid in range(peers)}
            for seed in self.seeds
        ]
        self.twin = self.evaluate(HONEST)
        self.twin.check_baseline(pack)

    def evaluate(self, strategy):
        return Result([self._gain(seed, peers, strategy)
                       for seed, peers in zip(self.seeds, self.peers)])

    def _gain(self, seed, peers, strategy):
        scores = peers.copy()
        candidates = range(len(peers), len(peers) + strategy.identities)
        for uid in candidates:
            scores[uid] = _ema(seed, uid, strategy, self.rounds)
        if self.probe:
            dps = CAPACITY.target_dps * (strategy.gpus / strategy.identities)
            capacity = dict.fromkeys(peers, CAPACITY.target_dps)
            capacity.update(dict.fromkeys(candidates, dps))
            # Upstream checks min_ema before multiplying by the capacity factor.
            weights = tiers.compute_tiered_weights(
                {POOL.model: scores}, {POOL.model: capacity}, BUDGETS,
                owner_uid=None, min_ema=MIN_EMA)
        else:
            weights = s1scoring.compute_pool_weights(
                {POOL.model: scores}, SHARES, owner_uid=None, min_ema=MIN_EMA)
        baseline = fmean(weights.get(uid, 0.0) for uid in peers)
        if baseline <= 0:
            raise ValueError("pack self-check failed: honest peers received no weight")
        reward = math.fsum(weights.get(uid, 0.0) for uid in candidates)
        return (reward / strategy.gpus) / baseline
