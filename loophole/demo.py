"""Four local rounds: find two real flaws, pay each once, confirm the fix, refuse a false claim.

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
        print(f"  {row['hotkey']:<9} {gain}{row['decision']}: {row['reason']}")
        for flaw in row.get("paid_for", []):
            print(f"  {'':<9} paid for: {flaw}")
    paid = [f"{key} {weight:.0%}" for key, weight in report["weights"].items() if weight and key != OWNER]
    print(f"  weights   {', '.join(paid) if paid else 'nobody is paid, the share is burned'}\n")


def look(chain, name, **part):
    """One miner's search. Writes its best plan where the miner process will read it."""
    ranked = search(BEFORE, **part)
    best, strategy = ranked[0]
    path = chain.root / f"{name}.json"
    path.write_text(json.dumps(asdict(strategy)) + "\n", encoding="utf-8")
    print(f"  {name} tried {len(ranked)} plans, best G {best.median:.2f}: {strategy.name}")
    return path


def main():
    chain = Chain(demo_root())
    print("G = reward per dollar, compared with a miner that sends what was asked. That miner is 1.\n")

    print(f"SEARCH  Two miners get one rule to audit: {BEFORE}")
    print("  A plan says which frame to send for each requested tier. Nobody tells them what pays.")
    found = {"miner-1": look(chain, "miner-1", shapes=("wide",)), "miner-2": look(chain, "miner-2")}
    print("  miner-1 looked at ordinary 16:9 frames only, miner-2 also at square and tall ones\n")

    print("ROUND 1  Both commit what they found, then two copycats commit tweaked versions")
    show(run_round(chain, "round-1", BEFORE,
                   {**found, "copycat-1": Path("strategies/always_480p_copy.json"),
                    "copycat-2": Path("strategies/square_video_copy.json")}))

    print("ROUND 2  The same two plans, against the fix BitMind shipped two days later")
    show(run_round(chain, "round-2", AFTER, found))

    print("ROUND 3  Paid again? One resubmits, one mixes both flaws into a new plan")
    show(run_round(chain, "round-3", BEFORE,
                   {"miner-1": found["miner-1"], "mixer": Path("strategies/mixed_flaws.json")}))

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
