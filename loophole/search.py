"""Reference miner: search a target's strategy space for a reward gain.

    python -m loophole.search reax_s1_no_capacity_probe --out runs/found.json

The search is only told which rule to audit. A small strategy space is tried in full.
A large one is sampled, and the best pick so far is then improved in small steps. All
scoring is on worlds drawn from the search's own seed, never the validator's: those
derive from a block that does not exist until commitments close. Beating it with a
smarter search is the job of the miners on this subnet.
"""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
from random import Random
from statistics import fmean

from . import validator
from .packs import MIN_GAIN


TRIES = 400     # strategies tried when the space is too large to list
SCREEN = 4      # worlds used to compare them; the survivors are scored on all 20


def climb(pack, runner, rng, tries=TRIES, random_share=0.25):
    """Random picks first, then random changes to the best so far. Yields each new best."""
    best, best_gain = None, float("-inf")
    for attempt in range(tries):
        explore = attempt < max(1, tries * random_share)
        strategy = pack.sample(rng) if explore else pack.mutate(best, rng)
        gain = fmean(runner.evaluate(strategy, SCREEN).gains)
        if gain > best_gain:
            best, best_gain = strategy, gain
            yield strategy


def search(rule, seed="miner-local", pack=None, **part):
    """Rank strategies by the validator's own measure. `part` narrows a listed space, such as shapes=("wide",)."""
    pack = pack or validator.PACKS[rule]
    runner = pack.Runner("search", seed, rule)
    if hasattr(pack, "candidates"):
        strategies = pack.candidates(**part)
    else:
        strategies = list(climb(pack, runner, Random(seed)))[-5:]
    scored = [(runner.evaluate(strategy), strategy) for strategy in strategies]
    return sorted(scored, key=lambda item: item[0].lower_bound, reverse=True)


def distinct(ranked):
    """Keep one of each: strategies that earn exactly the same in every world are the same trick."""
    seen = {}
    for result, strategy in ranked:
        seen.setdefault(tuple(result.gains), (result, strategy))
    return list(seen.values())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("rule", choices=sorted(validator.PACKS))
    parser.add_argument("--out", type=Path, help="write the best strategy here if it clears the threshold")
    args = parser.parse_args(argv)
    ranked = search(args.rule)
    space = getattr(validator.PACKS[args.rule], "SPACE", None)
    tried = f"{TRIES} of {space:.1e} possible" if space else f"all {len(ranked)} candidate"
    print(f"{args.rule}: tried {tried} strategies, threshold G >= {MIN_GAIN}")
    for result, strategy in distinct(ranked)[:5]:
        print(f"  lower bound {result.lower_bound:5.2f}  median {result.median:5.2f}  {strategy.name}")
    best, strategy = ranked[0]
    if best.lower_bound < MIN_GAIN:
        print(f"No finding: nothing in this space reaches {MIN_GAIN} times ordinary work.")
        return
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(asdict(strategy)) + "\n", encoding="utf-8")
        print(f"Best strategy written to {args.out.as_posix()}")


if __name__ == "__main__":
    main()
