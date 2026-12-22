"""Measure what search effort buys on a rule whose strategy space cannot be listed.

    python -m scripts.search_curve taoshi_before_fix

For each budget and seed, one search runs on its own worlds and its best strategy is then
scored on fresh worlds it never saw, as a validator would. "Random" spends the whole budget
on random picks. "Search" is the reference search in loophole/search.py.
"""

import argparse
from multiprocessing import Pool
from random import Random
from statistics import median
import time

from loophole.search import climb
from loophole.validator import MIN_GAIN, PACKS

BUDGETS = (10, 30, 100, 300, 1000)
SEEDS = 10


def one(job):
    rule, budget, seed, random_share = job
    pack = PACKS[rule]
    own, fresh = pack.Runner("search", f"miner-{seed}", rule), pack.Runner("check", f"block-{seed}", rule)
    *_, best = climb(pack, own, Random(seed), budget, random_share)
    return fresh.evaluate(best).lower_bound


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("rule", choices=sorted(rule for rule, pack in PACKS.items() if hasattr(pack, "SPACE")))
    rule = parser.parse_args().rule
    pack = PACKS[rule]
    runner = pack.Runner("timing", "block", rule)
    rng = Random("timing")
    strategies = [pack.sample(rng) for _ in range(50)]
    start = time.perf_counter()
    for strategy in strategies:
        runner.evaluate(strategy)
    seconds = (time.perf_counter() - start) / len(strategies)
    print(f"{rule}: {pack.SPACE:.2e} strategies, {seconds:.3f} s to verify one on 20 worlds")
    print(f"Lower bound of G on fresh worlds, {SEEDS} seeds: median [worst, best], seeds at {MIN_GAIN} or more")
    with Pool() as pool:
        for budget in BUDGETS:
            cells = []
            for share in (1, 0.25):
                gains = pool.map(one, [(rule, budget, seed, share) for seed in range(SEEDS)])
                cells.append(f"{median(gains):5.2f} [{min(gains):5.2f}, {max(gains):5.2f}] "
                             f"{sum(g >= MIN_GAIN for g in gains):2}/{SEEDS}")
            print(f"{budget:>5} tries   random {cells[0]}   search {cells[1]}", flush=True)


if __name__ == "__main__":
    main()
