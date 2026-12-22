"""Four local rounds: find a real flaw, pay it once, confirm the fix, refuse a false claim.

    python -m loophole.demo
"""

from dataclasses import asdict
from itertools import count
import json
from pathlib import Path

from targets.reax_s1 import pack as reax
from .chain import OWNER, Chain
from .search import search
from .validator import run_round

BEFORE, AFTER = "bitmind_before_fix", "bitmind_after_fix"


def demo_root():
    """Never overwrite an earlier run."""
    for index in count(1):
        folder = Path("runs") / f"demo-{index}"
        if not folder.exists():
            return folder


def show(report):
    for row in report["findings"]:
        gain = "" if row["median"] is None else f"G {row['median']:.2f}  "
        print(f"  {row['hotkey']:<8} {gain}{row['decision']}: {row['reason']}")
    paid = [f"{key} {weight:.0%}" for key, weight in report["weights"].items() if weight and key != OWNER]
    print(f"  weights  {', '.join(paid) if paid else 'nobody is paid, the share is burned'}\n")


def main():
    chain = Chain(demo_root())
    print("G = reward per unit of cost, compared with a miner doing ordinary work. Ordinary work is 1.\n")

    print(f"SEARCH  A miner gets one rule to audit: {BEFORE}")
    ranked = search(BEFORE)
    best, strategy = ranked[0]
    found = chain.root / "found.json"
    found.write_text(json.dumps(asdict(strategy)) + "\n", encoding="utf-8")
    print(f"  tried {len(ranked)} frame shapes, all inside one 480p pixel budget, all at the same cost")
    print(f"  best: {strategy.width}x{strategy.height}, G {best.median:.2f}\n")

    print("ROUND 1  The finder commits first, a copycat commits a tweaked version")
    first = run_round(chain, "round-1", BEFORE,
                      {"finder": found, "copycat": Path("strategies/square_video_copy.json")})
    show(first)

    print("ROUND 2  Same strategy, against the fix BitMind shipped two days later")
    fixed = run_round(chain, "round-2", AFTER, {"finder": found})
    show(fixed)

    print("ROUND 3  The finder tries to be paid again for the same flaw")
    show(run_round(chain, "round-3", BEFORE, {"finder": found}))

    print("ROUND 4  A claim that looks great on paper: share one GPU between three REAX identities")
    shared = Path("strategies/shared_gpu.json")
    claim = run_round(chain, "round-4", "reax_s1", {"claimant": shared})
    naive = reax.Runner("round-4", claim["block_hash"], "reax_s1_no_capacity_probe")
    print(f"  on paper G {naive.evaluate(reax.Strategy.parse(shared.read_bytes())).median:.2f}, "
          "if you forget that REAX measures each identity's speed")
    show(claim)
    print(f"Every world, decision and weight is saved in {chain.root.as_posix()}/")


if __name__ == "__main__":
    main()
