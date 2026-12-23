"""Print the numbers behind docs/economics.md: miners, planted holes, telling or using a flaw.

    python -m loophole.economics

Network values come from evidence/chain-snapshot.json, one public mainnet block, and can be
read again with scripts/chain_snapshot.py. Everything else is a named assumption below and
is shown across a range. The payout rule itself is loophole/budget.py, not a copy of it.
"""

import json
from math import exp, inf
from pathlib import Path

from . import budget
from .budget import ALPHA, PAYABLE, TAO, Listing, weights

NETWORK = json.loads((Path(__file__).parent.parent / "evidence" / "chain-snapshot.json").read_text())
REGISTRATION = NETWORK["subnet_registration_cost_tao"]
PRICE = NETWORK["alpha_price_tao"]["median"]
USD = NETWORK["tao_usd"]
MINER_DAY = NETWORK["miner_slot_value_tao_per_day"]      # what other subnets pay their miners

# https://www.bittensor.com/docs/concepts/emissions, read 22 December 2026
BLOCKS_PER_DAY, TEMPO = 7200, 360
OWNER_SHARE, VALIDATOR_SHARE, MINER_SHARE = 0.18, 0.41, 0.41
SLOT = MINER_SHARE * TEMPO                                # alpha for miners per tempo, at 1 alpha a block

# Assumptions. A new subnet's pool starts with its whole registration cost at the median
# alpha price (https://www.bittensor.com/docs/guides/subnets), so we start Loophole there.
POOL_TAO = REGISTRATION
MINER_REGISTRATION = 0.1    # our own floor for min_burn; the mainnet median is in the snapshot
SEARCH_COST = 0.1           # TAO of compute and time per rule searched
HOLE = 0.3                  # chance that a listed rule has a hole somebody can find


class Pool:
    """Constant-product pool. No swap fee, no other traders: both favour the attacker."""

    def __init__(self, tao=POOL_TAO, price=PRICE):
        self.tao, self.alpha = tao, tao / price

    def buy(self, tao):
        bought = self.alpha * tao / (self.tao + tao)
        self.tao, self.alpha = self.tao + tao, self.alpha - bought
        return bought

    def quote(self, alpha):
        return self.tao * alpha / (self.alpha + alpha)


def minimum_fee(registration_cost):
    """The rule in budget.py, in TAO."""
    return budget.minimum_fee(round(registration_cost * TAO)) / TAO


def first_finding(fee, taken=0, **pool):
    """(alpha burned, alpha for the first finder, TAO it sells for). `taken` findings were paid before it."""
    pool = Pool(**pool)
    burned = pool.buy(fee)
    listing = Listing(int(burned * ALPHA), 0)
    for _ in range(taken):
        listing.pay(0)
    reward = listing.offer(0) / ALPHA
    return burned, reward, pool.quote(reward)


def planter_profit(fee, captured=1.0, payable=PAYABLE[0] / PAYABLE[1], own_share=1.0, holdings=0.0,
                   topup=0.0, **pool):
    """TAO an owner nets by listing a rule with a hole only it knows, then finding it.

    captured   part of the payable alpha its own hotkeys win, 1 is all of it
    own_share  part of the fee it paid itself, below 1 means somebody sponsored it
    holdings   alpha of ours it already owned, which its own burn makes scarcer
    topup      alpha added per alpha burned from emission without a burn, 0 in our design
    """
    before = Pool(**pool).quote(holdings)
    market = Pool(**pool)
    burned = market.buy(fee)
    return market.quote(holdings + captured * (payable + topup) * burned) - before - own_share * fee


def miner_income(rivals, hole=HOLE, search=SEARCH_COST, register=MINER_REGISTRATION, fee=None, taken=0):
    """Expected TAO per listing for one of `rivals` equally good miners. A miner searches
    first and registers only when it holds a finding, so an empty search costs no TAO burn."""
    reward = first_finding(fee or minimum_fee(REGISTRATION), taken)[2]
    return hole * (reward / rivals - register) - search


def break_even_rivals(hole=HOLE, search=SEARCH_COST, register=MINER_REGISTRATION, fee=None, taken=0):
    reward = first_finding(fee or minimum_fee(REGISTRATION), taken)[2]
    return hole * reward / (search + hole * register)


def registrations(count, first=MINER_REGISTRATION, jump=1.26):
    """TAO to register many hotkeys at once: each one raises the price 26% (chain default)."""
    return first * (jump ** count - 1) / (jump - 1)


def quiet_gain(share, gain, used_by_others=0.0):
    """Extra part of the target's miner pay from using a flaw that earns `gain` times the
    ordinary reward. Miner pay is a fixed pot, so the edge goes away once everybody has it."""
    using = share + (1 - share) * used_by_others
    return share * gain / (1 + (gain - 1) * using) - share


def tell_after(days, pay, reward, share, gain, ends, spread=0.0, step=0.01):
    """Expected TAO from using a flaw for `days` and then reporting it. `ends` is the chance
    per day that somebody else reports it or the owner patches it, which ends both incomes."""
    total, n = 0.0, round(days / step)
    for i in range(n):
        t = (i + 0.5) * step
        total += pay * quiet_gain(share, gain, 1 - exp(-spread * t)) * exp(-ends * t) * step
    return total + reward * exp(-ends * days)


def patience(pay, reward, share, gain):
    """A flaw expected to stay hidden longer than this many days is worth keeping quiet."""
    edge = pay * quiet_gain(share, gain)
    return reward / edge if edge > 0 else inf


def table(title, head, rows):
    rows = [head, *rows]
    wide = [max(len(row[i]) for row in rows) for i in range(len(head))]
    print(title)
    for row in rows:
        print("  " + "  ".join(cell.rjust(width) for cell, width in zip(row, wide)))
    print()


def main():
    fee = minimum_fee(REGISTRATION)
    burned, reward, tao = first_finding(fee)
    print(f"Mainnet block {NETWORK['block']}, read {NETWORK['read_at'][:10]}: subnet registration "
          f"{REGISTRATION:.1f} TAO, median alpha price {PRICE:.6f} TAO, 1 TAO = ${USD:.0f}\n")

    print("ONE LISTING at the minimum fee, for a rule that is not live yet")
    print(f"  fee {fee:.2f} TAO (${fee * USD:,.0f}) buys and burns {burned:,.0f} alpha, "
          f"at most {burned * PAYABLE[0] / PAYABLE[1]:,.0f} can ever be paid out")
    debts, tempos = [("finder", int(reward * ALPHA))], 0
    while debts:
        _, debts = weights(debts, int(SLOT * ALPHA))
        tempos += 1
    print(f"  first finding {reward:,.0f} alpha, sells for {tao:.2f} TAO (${tao * USD:,.0f}), paid over "
          f"{tempos} tempos ({tempos * TEMPO * 12 / 3600:.0f} hours)")
    print(f"  pays for {tao / MINER_REGISTRATION:.0f} registrations: a miner that registers only with a "
          f"finding in hand breaks even winning 1 race in {tao / MINER_REGISTRATION:.0f}")
    print(f"  20 hotkeys registered at once cost {registrations(20):.1f} TAO and still share one reward\n")

    crowd = (1, 3, 5, 10, 20, 40)
    table("MINER: expected TAO per listing, by number of equal miners and chance that a hole exists",
          ["hole", *(f"{n} miners" for n in crowd), "breaks even at"],
          [[f"{hole:.0%}", *(f"{miner_income(n, hole):+.2f}" for n in crowd),
            f"{break_even_rivals(hole):.0f} miners"] for hole in (0.1, 0.3, 0.5)])
    costs = (0.02, 0.1, 0.5, 1.0)
    table("MINER: break-even number of equal miners, by search cost per rule in TAO",
          ["hole", *(f"{c} TAO" for c in costs)],
          [[f"{hole:.0%}", *(f"{break_even_rivals(hole, c):.1f}" for c in costs)] for hole in (0.1, 0.3, 0.5)])

    fees = (fee, 50, 200)
    table("PLANTED HOLE: owner's profit in TAO, by fee and part of the payable alpha its hotkeys win",
          ["fee", "25%", "50% (one finding)", "75%", "100%"],
          [[f"{f:.1f}", *(f"{planter_profit(f, s):+.1f}" for s in (0.25, 0.5, 0.75, 1))] for f in fees])
    table("PLANTED HOLE: the same owner wins everything, by payable share of the burn",
          ["fee", "50%", "80% (ours)", "95%", "100%", "125%"],
          [[f"{f:.1f}", *(f"{planter_profit(f, payable=c):+.1f}" for c in (0.5, 0.8, 0.95, 1, 1.25))] for f in fees])
    supply = Pool().alpha
    table("PLANTED HOLE: it already holds our alpha (as a multiple of the pool), and wins everything",
          ["fee", "0x", "1x", "10x", "100x"],
          [[f"{f:.1f}", *(f"{planter_profit(f, holdings=h * supply):+.2f}" for h in (0, 1, 10, 100))] for f in fees])
    table("PLANTED HOLE: somebody else pays part of the fee",
          ["fee", "owner pays 100%", "80%", "50%", "0%"],
          [[f"{f:.1f}", *(f"{planter_profit(f, own_share=o):+.1f}" for o in (1, 0.8, 0.5, 0))] for f in fees])

    pay = MINER_DAY["median"]
    live = first_finding(minimum_fee(REGISTRATION))[2]
    print(f"TELL OR USE: a live rule on a median subnet pays miners {pay:.2f} TAO a day, "
          f"first finding {live:.2f} TAO")
    waits = (0, 1, 2, 4, 8, 16)
    table("Expected TAO when a miner with 10% of the pay and a 2x flaw uses it, then reports",
          ["flaw lasts on average", *(f"wait {d}d" for d in waits)],
          [[f"{1 / ends:.0f} days", *(f"{tell_after(d, pay, live, .1, 2.0, ends):.2f}" for d in waits)]
           for ends in (1 / 2, 1 / 5, 1 / 10, 1 / 30)])
    shares = (0.05, 0.1, 0.25, 0.5)
    table("Report at once if the flaw is expected to last fewer days than this",
          ["flaw earns", *(f"{s:.0%} of pay" for s in shares)],
          [[f"{g}x", *(f"{patience(pay, live, s, g):.1f}" for s in shares)] for g in (1.2, 2, 3.5)])

    issued = (OWNER_SHARE + VALIDATOR_SHARE) * BLOCKS_PER_DAY * 30
    recent = NETWORK["live_subnets_registered_in_last_days"]["30"]
    print(f"DEMAND: {recent} of today's subnets registered in the last 30 days. "
          f"Validators and owner receive {issued:,.0f} alpha a month.")
    rows = []
    for part in (0.1, 0.25, 0.5, 1):
        n = recent * part
        rows.append([f"{part:.0%}", f"{n:.1f}", f"{n * fee:.0f}", f"${n * fee * USD:,.0f}",
                     f"{n * burned:,.0f}", f"{n * burned / issued:.0%}"])
    table("One minimum listing each, at the starting pool",
          ["teams that list", "listings a month", "TAO", "USD", "alpha burned", "of that issuance"], rows)


if __name__ == "__main__":
    main()
