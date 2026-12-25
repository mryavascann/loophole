"""Loophole's own search on our short version of Clearance's rule, before and after its fix.

    python scripts/clearance_runs.py | tee evidence/clearance-runs.txt

The search is the one behind `loophole.scan`: 400 tries, and what it finds is scored on 20 worlds. Only the seed differs.
"""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loophole.packs import MIN_GAIN, load  # noqa: E402
from loophole.search import search  # noqa: E402

SEEDS = ["miner-local", *(f"run-{number}" for number in range(1, 11))]  # the first is the one that `loophole.scan` uses

pack = load(Path(__file__).resolve().parent.parent / "evidence/clearance")
for rule in pack.RULES:
    found = 0
    print(rule)
    for seed in SEEDS:
        best, strategy = search(rule, seed=seed, pack=pack)[0]
        found += best.lower_bound >= MIN_GAIN
        print(f"  {seed:<12} G {best.lower_bound:.2f}  {strategy.name}", flush=True)
    print(f"  a hole in {found} of {len(SEEDS)} searches\n", flush=True)
