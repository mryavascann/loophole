"""One customer, start to finish: its own scan says clean, and a miner still finds the hole.

    python -m loophole.demo

The rule is BitMind's, the numbers come from BitMind's code. What the team does before it lists the
rule is our example: BitMind had no such scan.
"""

from contextlib import contextmanager
from dataclasses import asdict
from itertools import count
import json
from math import inf
from pathlib import Path
from unittest.mock import patch

from targets.bitmind_sn34 import pack as bitmind
from targets.reax_s1 import pack as reax
from . import validator
from .budget import ALPHA, TAO, Budget, minimum_fee
from .chain import OWNER, Chain
from .economics import TEMPO, first_finding
from .packs import MIN_GAIN, fingerprint, no_fix, variant
from .search import search
from .validator import open_listing, pay, read_ledger, run_round

RELEASED, FIXED = "bitmind_before_fix", "bitmind_after_fix"
CLOSED_480P = "bitmind_derived_only_shape_open"  # the released rule after the team closed what its scan found

# Three versions of the pack, as text added to the end of pack.py. The rule files are the same in all.
FIRST_DRAFT = no_fix(CLOSED_480P) + '''
_any_frame = Strategy.__post_init__


def _three_sizes(self):
    """The team's first draft: a miner may send the three sizes the rule names."""
    _any_frame(self)
    if not {tuple(size) for size in self.deliver.values()} <= set(WIDE.values()):
        raise ValueError("not one of the three sizes")


Strategy.__post_init__ = _three_sizes
'''
ANY_FRAME = no_fix(CLOSED_480P) + "# A miner may send any frame now.\n"
WITH_FIX = f'''
RULES = {{{CLOSED_480P!r}: {FIXED!r}, {FIXED!r}: None}}
FLAWS = {{{CLOSED_480P!r}: {{"square frame priced as a higher tier": {CLOSED_480P!r}}}}}
EXAMPLES = {{{CLOSED_480P!r}: [EXAMPLES[{RELEASED!r}][1]]}}
'''


def demo_root():
    """Never overwrite an earlier run."""
    for index in count(1):
        folder = Path("runs") / f"demo-{index}"
        if not folder.exists():
            return folder


@contextmanager
def holding(pack):
    """Every validator runs this version of the pack."""
    known = fingerprint(Path(pack.__file__).parent)
    with (patch.dict(validator.PACKS, dict.fromkeys(pack.RULES, pack)),
          patch.dict(validator.FINGERPRINTS, dict.fromkeys(pack.RULES, known))):
        yield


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


def list_rule(chain, rule, tao=None, why=""):
    """An example team burns for its rule, by default the minimum. docs/economics.md works out what that buys.
    Returns what to say about it: without the new total nobody could check the next payment."""
    tao = tao or minimum_fee(chain.registration_cost)
    alpha = int(first_finding(tao / TAO)[0] * ALPHA)
    open_listing(chain, "team", rule, tao, alpha)
    budget = Budget(chain.burns, read_ledger(chain), chain.floor)
    budget.at(inf)
    left = sum(listing.left for listing in budget.listings.values() if listing.rule == rule)
    return f"burns {alpha / ALPHA:,.0f} alpha, worth {tao / TAO:.2f} TAO{why}. At most {left / ALPHA:,.0f} can be paid out"


def scan(rule, **part):
    """The free search anybody can run. Returns its best plan."""
    ranked = search(rule, **part)
    best, strategy = ranked[0]
    verdict = f"above {MIN_GAIN}, a hole" if best.lower_bound >= MIN_GAIN else f"below {MIN_GAIN}, looks clean"
    print(f"  {len(ranked)} plans tried, best G {best.median:.2f}: {strategy.name}. That is {verdict}")
    return strategy


def main():
    chain = Chain(demo_root())
    draft, any_frame, with_fix = (variant(bitmind, chain.root / name, text) for name, text in
                                  (("first_draft", FIRST_DRAFT), ("any_frame", ANY_FRAME), ("with_fix", WITH_FIX)))
    print("G = reward per dollar, compared with a miner that sends what was asked. That miner is 1.\n")

    print("SELF-CHECK  A team tries our free scan on its own rule, BitMind's video rewards of July 2026")
    print("  Its list of what a miner can send: the three sizes the rule names, in 16:9")
    scan(RELEASED, shapes=("wide",))
    print("  The team closes that hole and scans again")
    with holding(draft):
        scan(CLOSED_480P, shapes=("wide",))
    print("  A team that trusts its own list ships now. BitMind's rule had a second hole, and it is still open\n")

    print("SEARCH  A miner reads the rule and also tries square and tall frames. They are not on the team's list")
    with holding(any_frame):
        found = scan(CLOSED_480P)
    path = chain.root / "miner-1.json"
    path.write_text(json.dumps(asdict(found)) + "\n", encoding="utf-8")

    with holding(draft):
        print(f"\nROUND 1  The team {list_rule(chain, CLOSED_480P)}")
        print("  Each hole earns half of what is left")
        print("  Its pack knows three sizes and cannot read the miner's file. The claim still gets its place in line")
        show(chain, run_round(chain, "round-1", CLOSED_480P, {"miner-1": path}))

    with holding(any_frame):
        print("ROUND 2  The team lets its pack read any frame. A copycat commits a tweaked version first")
        print(f"  The team {list_rule(chain, CLOSED_480P, TAO, ', to name the new pack')}")
        show(chain, run_round(chain, "round-2", CLOSED_480P, {"copycat": Path("strategies/square_video_copy.json")}))

    with holding(with_fix):
        print("ROUND 3  BitMind's own fix arrives. The miner tries its plan again")
        print(f"  The team {list_rule(chain, CLOSED_480P, TAO, ', to name the pack with the fix')}")
        report = run_round(chain, "round-3", FIXED, {"miner-1": path})
        show(chain, report)
        left = sum(listing["left"] for listing in report["listings"] if listing["state"] == "open")
        print(f"  {left / ALPHA:,.0f} alpha stays on offer for the rest of the 90 days, to anyone who breaks the fixed rule.")
        print("  Everybody can see that on chain. A team's own scan cannot show it\n")

    print("ROUND 4  Another rule, and a claim that looks great on paper: three REAX identities share one GPU")
    print(f"  Its team {list_rule(chain, 'reax_s1')}")
    shared = Path("strategies/shared_gpu.json")
    claim = run_round(chain, "round-4", "reax_s1", {"claimant": shared})
    naive = reax.Runner("round-4", claim["block_hash"], "reax_s1_no_capacity_probe")
    print(f"  on paper G {naive.evaluate(reax.Strategy.parse(shared.read_bytes())).median:.2f}, "
          "if you forget that REAX measures each identity's speed")
    show(chain, claim)
    print(f"Every world, decision and weight is saved in {chain.root.as_posix()}/")


if __name__ == "__main__":
    main()
