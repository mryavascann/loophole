"""What packs share: input validation, world seeds, gain statistics, loading and running a rule."""

from dataclasses import dataclass, fields
from hashlib import sha256
from importlib import util
import json
from random import Random
from statistics import median
import sys


class JsonStrategy:
    @classmethod
    def parse(cls, data: bytes):
        obj = json.loads(data.decode("utf-8"))
        if not isinstance(obj, dict) or obj.keys() != {field.name for field in fields(cls)}:
            raise ValueError("invalid strategy fields")
        return cls(**obj)


def world_seeds(round_id, block_hash):
    return [sha256(f"{round_id}{block_hash}{index}".encode()).hexdigest()
            for index in range(20)]


@dataclass
class Result:
    gains: list[float]
    relative_cost: float | None = None

    @property
    def per_cost(self):
        if self.relative_cost is None:
            return None
        return Result([gain / self.relative_cost for gain in self.gains])

    @property
    def median(self):
        return median(self.gains)

    @property
    def lower_bound(self):
        return sorted(self.gains)[3]

    def check_baseline(self, pack):
        if not 0.9 <= self.lower_bound <= 1.1:
            raise ValueError(f"{pack} self-check failed: honest lower bound {self.lower_bound:.4f}")


def load_files(folder, files, stubs=None):
    """Import files exactly as shipped, in order, and return the last one.

    `files` maps the module name each file expects to have to its path in `folder`. `stubs` maps
    names it imports but does not need for scoring, such as logging, to stand-ins. Python's module
    table and search path are put back afterwards, so two versions of one rule never mix.
    """
    stubs, path_before = stubs or {}, sys.path.copy()
    saved = {name: sys.modules.get(name) for name in (*stubs, *files)}
    sys.modules.update(stubs)
    try:
        for name, path in files.items():
            spec = util.spec_from_file_location(name, folder / path)
            sys.modules[name] = module = util.module_from_spec(spec)
            spec.loader.exec_module(module)
        return module
    finally:
        sys.path[:] = path_before
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


class PairedRunner:
    """Replay a strategy next to the ordinary miner in the same 20 worlds.

    A pack sets `ordinary` and writes `load(rule)`, `world(rng)` and `per_cost(world, strategy)`.
    """

    def __init__(self, round_id, block_hash, rule):
        self.rule = self.load(rule)
        self.seeds = world_seeds(round_id, block_hash)
        self.worlds = [self.world(Random(seed)) for seed in self.seeds]
        self.honest = [self.per_cost(world, self.ordinary) for world in self.worlds]
        if min(self.honest) <= 0:
            raise ValueError(f"{rule} self-check failed: the ordinary miner earned nothing")
        self.twin = Result([1.0] * len(self.worlds))  # it is measured against itself

    def evaluate(self, strategy, worlds=20):
        """G in each world. A miner may screen on fewer worlds; the validator uses all of them."""
        return Result([self.per_cost(world, strategy) / honest
                       for world, honest in zip(self.worlds[:worlds], self.honest)])
