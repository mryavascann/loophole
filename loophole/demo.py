"""Four local rounds: find two real flaws, ship the fix, pay each flaw once, refuse a false claim.

    python -m loophole.demo
"""

from dataclasses import asdict
from itertools import count
import json
from pathlib import Path

from targets.bitmind_sn34 import pack as bitmind
from targets.reax_s1 import pack as reax
from .budget import ALPHA, PAYABLE, TAO, minimum_fee
from .chain import OWNER, Chain
from .economics import TEMPO, first_finding
from .search import search
from .selfaudit import versions
from .validator import open_listing, pay, run_round

BEFORE, AFTER = "bitmind_before_fix", "bitmind_after_fix"


def demo_root():
    """Never overwrite an earlier run."""
    for index in count(1):
        folder = Path("runs") / f"demo-{index}"
        if not folder.exists():
            return folder


def show(chain, report):
    for claim in report["settled"]:
        for award in claim["awards"]:
            print(f"  {claim['hotkey']:<9} settled from {claim['round_id']}: paid {award['rao'] / ALPHA:,.0f} alpha "
                  f"for: {award['flaw']}")
    for row in report["findings"]:
        gain = "" if row["median"] is None else f"G {row['median']:.2f}  "
        print(f"  {row['hotkey']:<9} {gain}{row['decision']}: {row['reason']}")
        for award in row["awards"]:
            print(f"  {'':<9} paid {award['rao'] / ALPHA:,.0f} alpha for: {award['flaw']}")
    # The chain pays one row of weights per tempo, until nothing is owed.
    row, tempos = report["weights"], 0
    while row[OWNER] < 1:
        chain.advance()
        paid, row, tempos = max(row, key=row.get), pay(chain), tempos + 1
    print(f"  weights   all to {paid}, for {tempos} tempos ({tempos * TEMPO * 12 / 3600:.0f} hours)\n" if tempos else
          "  weights   nobody is paid, the share is burned\n")


def list_rule(chain, rule):
    """An example team burns the minimum for its rule. docs/economics.md works out what that buys."""
    fee = minimum_fee(chain.registration_cost)
    alpha = int(first_finding(fee / TAO)[0] * ALPHA)
    open_listing(chain, "team", rule, fee, alpha)
    return f"burns {alpha / ALPHA:,.0f} alpha, worth {fee / TAO:.2f} TAO", alpha * PAYABLE[0] // PAYABLE[1] / ALPHA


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

    burns, payable = list_rule(chain, BEFORE)
    print(f"LISTING  An example team {burns}, to have one rule attacked: {BEFORE}")
    print(f"  At most {payable:,.0f} alpha can be paid out. Each new flaw takes half of what is left.\n")

    print(f"SEARCH  Two miners get one rule to audit: {BEFORE}")
    print("  A plan says which frame to send for each requested tier. Nobody tells them what pays.")
    found = {"miner-1": look(chain, "miner-1", shapes=("wide",)), "miner-2": look(chain, "miner-2")}
    print("  miner-1 looked at ordinary 16:9 frames only, miner-2 also at square and tall ones\n")

    print("ROUND 1  No fix is known yet, we hide BitMind's. Both commit, then two copycats commit tweaked versions")
    with versions(bitmind, {BEFORE: None}):
        show(chain, run_round(chain, "round-1", BEFORE,
                              {**found, "copycat-1": Path("strategies/always_480p_copy.json"),
                               "copycat-2": Path("strategies/square_video_copy.json")}))

    print("ROUND 2  BitMind's fix arrives. It shows who found what, then both plans run against it")
    show(chain, run_round(chain, "round-2", AFTER, found))

    print("ROUND 3  Paid again? One resubmits, one mixes both flaws into a new plan")
    show(chain, run_round(chain, "round-3", BEFORE,
                   {"miner-1": found["miner-1"], "mixer": Path("strategies/mixed_flaws.json")}))

    list_rule(chain, "reax_s1")
    print("ROUND 4  Another rule, and a claim that looks great on paper: three REAX identities share one GPU")
    shared = Path("strategies/shared_gpu.json")
    claim = run_round(chain, "round-4", "reax_s1", {"claimant": shared})
    naive = reax.Runner("round-4", claim["block_hash"], "reax_s1_no_capacity_probe")
    print(f"  on paper G {naive.evaluate(reax.Strategy.parse(shared.read_bytes())).median:.2f}, "
          "if you forget that REAX measures each identity's speed")
    show(chain, claim)
    print(f"Every world, decision and weight is saved in {chain.root.as_posix()}/")


if __name__ == "__main__":
    main()
