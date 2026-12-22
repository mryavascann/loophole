"""Shared input validation, paired world seeds and gain statistics."""

from dataclasses import dataclass, fields
from hashlib import sha256
import json
from statistics import median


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
