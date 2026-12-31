"""Loophole's own search on our short version of Quench's rule for translators: scoring 3, scoring 5 and an early scoring 6.

    python scripts/quench_runs.py | tee evidence/quench-runs.txt

Tries and seeds were fixed before the first run. The best plan of each run is scored again on three new sets of 20 worlds.
"""

from pathlib import Path
from random import Random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loophole.packs import MIN_GAIN, load  # noqa: E402
from loophole.search import climb  # noqa: E402

RUNS = [(400, f"k{number}") for number in range(1, 6)] + [(2000, "u1"), (2000, "u2")]

pack = load(Path(__file__).resolve().parent.parent / "evidence/quench")
for rule in pack.RULES:
    found, fresh = 0, [pack.Runner("yeni", f"takim-{number}", rule) for number in range(3)]
    print(f"{rule}: G in the search, then on three new sets of worlds")
    for tries, seed in RUNS:
        name = f"{rule}-{tries}-{seed}"
        runner = pack.Runner("search", name, rule)
        last = list(climb(pack, runner, Random(name), tries))[-5:]
        best, low = max(((plan, runner.evaluate(plan).lower_bound) for plan in last), key=lambda pair: pair[1])
        again = [one.evaluate(best).lower_bound for one in fresh]
        found += low >= MIN_GAIN and sum(gain >= MIN_GAIN for gain in again) >= 2
        print(f"  {seed}  {tries:>4} tries  G {low:.2f}  new {' '.join(f'{gain:.2f}' for gain in again)}  {best.name}", flush=True)
    print(f"  a hole in {found} of {len(RUNS)} searches\n", flush=True)
