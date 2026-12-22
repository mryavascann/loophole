"""Reference miner: search a target's strategy space for a reward gain.

    python -m loophole.search reax_s1_no_capacity_probe --out runs/found.json

The search is only told which rule to audit. It scores every candidate on worlds
drawn from its own seed, never the validator's: those derive from a block that does
not exist until commitments close. Beating it with a smarter search is the job of
the miners on this subnet.
"""

import argparse
from dataclasses import asdict
import json
from pathlib import Path

from .validator import MIN_GAIN, PACKS


def search(rule, seed="miner-local"):
    pack = PACKS[rule]
    runner = pack.Runner("search", seed, rule)
    scored = [(runner.evaluate(strategy), strategy) for strategy in pack.candidates()]
    return sorted(scored, key=lambda item: item[0].lower_bound, reverse=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("rule", choices=sorted(PACKS))
    parser.add_argument("--out", type=Path, help="write the best strategy here if it clears the threshold")
    args = parser.parse_args(argv)
    ranked = search(args.rule)
    print(f"{args.rule}: {len(ranked)} candidate strategies, threshold G >= {MIN_GAIN}")
    for result, strategy in ranked[:5]:
        print(f"  lower bound {result.lower_bound:5.2f}  median {result.median:5.2f}  {strategy.name}")
    best, strategy = ranked[0]
    if best.lower_bound < MIN_GAIN:
        print("No finding: nothing in this space beats ordinary work.")
        return
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(asdict(strategy)) + "\n", encoding="utf-8")
        print(f"Best strategy written to {args.out.as_posix()}")


if __name__ == "__main__":
    main()
