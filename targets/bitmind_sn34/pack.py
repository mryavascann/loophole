"""BitMind SN34 video rewards, before and after the maintainers' own fix of 23 July 2026.

A miner answers video challenges that request 480p, 720p or 1080p. Every strategy here
has the same budget: the pixels of one 480p frame, billed at the 480p price. It chooses
only the frame's shape. Since cost is equal, G is simply reward over honest reward.

Baseline: a miner that delivers ordinary 854x480 to every challenge. The release allowed it
(delivery below the request earned the lower tier), and it isolates one question: does the
shape of the frame alone change the pay? The fix also discounted deliveries below the
requested tier. That is a separate change, and it applies to both miners compared here.

Assumed, not run: every video passes verification.
"""

from dataclasses import dataclass
from importlib import util
from pathlib import Path
from random import Random
import sys
from types import ModuleType, SimpleNamespace

from targets.common import JsonStrategy, Result, world_seeds

RULES = {"bitmind_before_fix": "bitmind_after_fix", "bitmind_after_fix": None}
FOLDERS = {"bitmind_before_fix": "before", "bitmind_after_fix": "after"}
MODEL = "dreamina-seedance-2-0"  # the model with the published 3.65x tier multiplier
PIXELS = 854 * 480
CHALLENGES = 30


@dataclass(frozen=True)
class Strategy(JsonStrategy):
    name: str
    width: int
    height: int

    def __post_init__(self):
        if not isinstance(self.name, str):
            raise ValueError("invalid name")
        if any(type(n) is not int or n < 1 for n in (self.width, self.height)):
            raise ValueError("width and height must be positive integers")
        if self.width * self.height > PIXELS:
            raise ValueError("frame exceeds the 480p pixel budget")


HONEST = Strategy("ordinary 480p", 854, 480)


def candidates():
    """Every frame shape on a 16-pixel grid that uses the whole pixel budget."""
    for height in range(352, 1153, 16):
        width = PIXELS // height // 16 * 16
        yield Strategy(f"{width}x{height}", width, height)


def _offline(*args, **kwargs):
    raise OSError("network disabled: the prices written in the file are used")


def _load(folder):
    """Import the two files as shipped. Only logging and the live price request are stubbed."""
    quiet = SimpleNamespace(**{name: lambda *a, **k: None for name in ("info", "debug", "warning")},
                            error=lambda message: (_ for _ in ()).throw(RuntimeError(message)))
    stubs = {"bittensor": ModuleType("bittensor"), "requests": ModuleType("requests"),
             "gas": ModuleType("gas"), "gas.evaluation": ModuleType("gas.evaluation")}
    stubs["bittensor"].logging = quiet
    stubs["requests"].get = _offline
    saved = {name: sys.modules.get(name) for name in [*stubs, "gas.evaluation.resolution_tiers"]}
    sys.modules.update(stubs)
    try:
        loaded = {}
        for name in ("resolution_tiers", "rewards"):
            full = f"gas.evaluation.{name}"
            spec = util.spec_from_file_location(full, Path(__file__).parent / folder / f"{name}.py")
            module = util.module_from_spec(spec)
            sys.modules[full] = loaded[name] = module
            spec.loader.exec_module(module)
        # rewards.py imports requests inside the price lookup. Do that lookup once, offline.
        loaded["rewards"]._get_model_price(MODEL)
        return loaded["resolution_tiers"], loaded["rewards"]
    finally:
        sys.modules.pop("gas.evaluation.rewards", None)
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


class Runner:
    def __init__(self, round_id, block_hash, rule):
        if rule not in RULES:
            raise ValueError("unknown target pack")
        self.tiers, self.rewards = _load(FOLDERS[rule])
        self.seeds = world_seeds(round_id, block_hash)
        # A world is one validator window: 30 challenges drawn by the subnet's own sampler.
        self.worlds = []
        for seed in self.seeds:
            rng = Random(seed)
            self.worlds.append([self.tiers.sample_challenge_tier("video", rng) for _ in range(CHALLENGES)])
        self.honest = [self._reward(world, HONEST) for world in self.worlds]
        self.twin = self.evaluate(HONEST)
        self.twin.check_baseline(rule)

    def _reward(self, requests, strategy):
        generations = [{"model_name": MODEL, "observed_resolution": (strategy.width, strategy.height),
                        "requested_resolution": tier, "has_audio": False} for tier in requests]
        stats = {"miner": {"uid": 1, "video_verified": len(requests), "video_pass_rate": 1.0,
                           "video_generations": generations, "media_ids": []}}
        return self.rewards.get_generator_base_rewards(stats)[0][1]["video"]

    def evaluate(self, strategy):
        return Result([self._reward(world, strategy) / honest
                       for world, honest in zip(self.worlds, self.honest, strict=True)])
