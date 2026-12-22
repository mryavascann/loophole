"""BitMind SN34 video rewards, before and after the maintainers' own fix of 23 July 2026.

A miner answers video challenges that request 480p, 720p or 1080p. A strategy is a delivery
plan: the frame it sends for each requested tier. It answers every challenge.

Baseline: a miner that sends what each challenge requests, in the ordinary 16:9 size.

Cost: BitMind's reward file lists what the provider charges per second of video at 480p,
720p and 1080p, and its maintainers say providers bill by pixel count. So a frame costs the
listed price of the smallest tier whose 16:9 frame has at least as many pixels. Sizes in
between round up, which can only make a claim look worse. G is reward per dollar spent,
divided by the baseline's reward per dollar in the same world.

The one upstream commit closed two flaws. FLAWS holds, for each, a rule in which only that
flaw is still open. We derived those two rules by combining BitMind's own before and after
functions. BitMind never shipped them, and the vendored files stay untouched.

Assumed, not run: every video passes verification.
"""

from dataclasses import dataclass
from importlib import util
from itertools import product
from math import isqrt
from pathlib import Path
from random import Random
import sys
from types import ModuleType, SimpleNamespace

from targets.common import JsonStrategy, Result, world_seeds

RULES = {"bitmind_before_fix": "bitmind_after_fix", "bitmind_after_fix": None}
FLAWS = {"bitmind_before_fix": {
    "square frame priced as a higher tier": "bitmind_derived_only_shape_open",
    "cheapest tier pays best": "bitmind_derived_only_undershoot_open",
}}
# Rule -> which upstream version of each part it uses: (rewards.py, resolution_tiers.py, frame classifier)
VERSIONS = {
    "bitmind_before_fix": ("before", "before", "before"),
    "bitmind_after_fix": ("after", "after", "after"),
    "bitmind_derived_only_shape_open": ("after", "after", "before"),
    "bitmind_derived_only_undershoot_open": ("before", "after", "after"),
}
VENDORED = {  # git blob ids of the copied files, as GitHub lists them
    "before/resolution_tiers.py": "fce3e4520e9ed6a0e3476c88770422f590cad1d7",
    "before/rewards.py": "1be1d32fd5a23053f84fee25fb1f20421f26b047",
    "after/resolution_tiers.py": "98cde6dc3ea994d4ae40cbe81d6f05de565d0017",
    "after/rewards.py": "24a59a8f293b6c49a2f604a393d4c988e317cb3d",
}
MODEL = "dreamina-seedance-2-0"  # the model with the published 3.65x tier multiplier
CHALLENGES = 30
TIERS = ("480p", "720p", "1080p")
WIDE = {"480p": (854, 480), "720p": (1280, 720), "1080p": (1920, 1080)}
PIXELS = {tier: width * height for tier, (width, height) in WIDE.items()}


def billed_tier(width, height):
    """The smallest tier whose ordinary frame has at least this many pixels."""
    return next(tier for tier in TIERS if width * height <= PIXELS[tier])


@dataclass(frozen=True)
class Strategy(JsonStrategy):
    name: str
    deliver: dict  # requested tier -> [width, height] sent

    def __post_init__(self):
        if not isinstance(self.name, str):
            raise ValueError("invalid name")
        if not isinstance(self.deliver, dict) or self.deliver.keys() != set(TIERS):
            raise ValueError("deliver needs exactly one frame for 480p, 720p and 1080p")
        for size in self.deliver.values():
            if not isinstance(size, list) or [type(n) for n in size] != [int, int] or min(size) < 1:
                raise ValueError("a frame is [width, height] in positive integers")
            if size[0] * size[1] > PIXELS["1080p"]:
                raise ValueError("frame has more pixels than 1080p")


HONEST = Strategy("what was asked", {tier: list(size) for tier, size in WIDE.items()})
# For each rule with a fix: strategies that show each of its flaws alone.
EXAMPLES = {"bitmind_before_fix": [
    Strategy("480p for everything", dict.fromkeys(TIERS, [854, 480])),
    Strategy("square for 720p, the rest as asked", {**HONEST.deliver, "720p": [640, 640]}),
]}

# The frames the reference miner tries: three common shapes at each of the three prices.
FRAMES = {
    "wide": WIDE,
    "square": {tier: (isqrt(pixels),) * 2 for tier, pixels in PIXELS.items()},
    "tall": {tier: (height, width) for tier, (width, height) in WIDE.items()},
}


def candidates(shapes=tuple(FRAMES)):
    """Every plan that answers each requested tier with one of these frames. Nothing marks which pays."""
    frames = [size for shape in shapes for size in FRAMES[shape].values()]
    for sizes in product(frames, repeat=len(TIERS)):
        name = ", ".join(f"{tier}: {w}x{h}" for tier, (w, h) in zip(TIERS, sizes))
        yield Strategy(name, {tier: list(size) for tier, size in zip(TIERS, sizes)})


def _offline(*args, **kwargs):
    raise OSError("network disabled: the prices written in the file are used")


def _load(rule):
    """Import the two files as shipped. Only logging and the live price request are stubbed."""
    quiet = SimpleNamespace(**{name: lambda *a, **k: None for name in ("info", "debug", "warning")},
                            error=lambda message: (_ for _ in ()).throw(RuntimeError(message)))
    stubs = {"bittensor": ModuleType("bittensor"), "requests": ModuleType("requests"),
             "gas": ModuleType("gas"), "gas.evaluation": ModuleType("gas.evaluation")}
    stubs["bittensor"].logging = quiet
    stubs["requests"].get = _offline
    saved = {name: sys.modules.get(name) for name in
             [*stubs, "gas.evaluation.resolution_tiers", "gas.evaluation.rewards"]}
    sys.modules.update(stubs)

    def upstream(folder, name):
        full = f"gas.evaluation.{name}"
        spec = util.spec_from_file_location(full, Path(__file__).parent / folder / f"{name}.py")
        sys.modules[full] = module = util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    rewards_from, tiers_from, classifier_from = VERSIONS[rule]
    try:
        classifier = upstream(classifier_from, "resolution_tiers").tier_from_resolution
        tiers = upstream(tiers_from, "resolution_tiers")
        tiers.tier_from_resolution = classifier  # changes something only in the derived shape rule
        rewards = upstream(rewards_from, "rewards")
        # rewards.py imports requests inside the price lookup. Do that lookup once, offline.
        rewards._get_model_price(MODEL)
        return tiers, rewards
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


PRICES = _load("bitmind_before_fix")[1].NAMED_MODEL_TIER_PRICES[MODEL]  # USD per second, same after the fix


class Runner:
    def __init__(self, round_id, block_hash, rule):
        if rule not in VERSIONS:
            raise ValueError("unknown target pack")
        self.tiers, self.rewards = _load(rule)
        self.seeds = world_seeds(round_id, block_hash)
        # A world is one validator window: 30 challenges drawn by the subnet's own sampler.
        self.worlds = []
        for seed in self.seeds:
            rng = Random(seed)
            self.worlds.append([self.tiers.sample_challenge_tier("video", rng) for _ in range(CHALLENGES)])
        self.honest = [self._per_dollar(world, HONEST) for world in self.worlds]
        self.twin = self.evaluate(HONEST)
        self.twin.check_baseline(rule)

    def _per_dollar(self, requests, strategy):
        """The video reward BitMind's code computes, over what the provider charges for these videos."""
        generations = [{"model_name": MODEL, "observed_resolution": tuple(strategy.deliver[tier]),
                        "requested_resolution": tier, "has_audio": False} for tier in requests]
        stats = {"miner": {"uid": 1, "video_verified": len(requests), "video_pass_rate": 1.0,
                           "video_generations": generations, "media_ids": []}}
        reward = self.rewards.get_generator_base_rewards(stats)[0][1]["video"]
        return reward / sum(PRICES[billed_tier(*strategy.deliver[tier])] for tier in requests)

    def evaluate(self, strategy):
        return Result([self._per_dollar(world, strategy) / honest
                       for world, honest in zip(self.worlds, self.honest, strict=True)])
