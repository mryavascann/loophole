"""The payout rule of docs/economics.md: a listing never pays out what it did not burn.

`validator.Round` pays with this code and `economics.py` simulates with it. Everything is counted
in rao (10^9 rao = 1 alpha or 1 TAO) with whole numbers, and follows from what the chain stores
plus the validator's ledger, so every validator gets the same result. No price is needed.
"""

from collections import Counter
from dataclasses import dataclass
from math import inf

from .chain import OWNER

TAO = ALPHA = 10 ** 9
PAYABLE = (4, 5)          # at most 80% of the burned alpha can ever be paid out
FINDING = (1, 2)          # each finding is worth half of what is left
LIFE = 90 * 7200          # blocks; what nobody won by then is never paid
MIN_FEE = 10 * TAO
LAUNCH_SHARE = (5, 100)   # of the current subnet registration cost, for a rule not live yet


def minimum_fee(registration_cost, target_miner_pay_per_day=None, floor=MIN_FEE):
    """Smallest burn that opens a listing, from chain values. A live rule also gives its daily miner pay."""
    if target_miner_pay_per_day is None:
        return max(floor, registration_cost * LAUNCH_SHARE[0] // LAUNCH_SHARE[1])
    return max(floor, target_miner_pay_per_day)


@dataclass
class Listing:
    burned: int           # alpha, top-ups included
    opened: int           # block of the first burn
    id: str = ""          # block and index of the first burn, like an extrinsic
    lister: str = ""
    rule: str = ""
    pack_sha256: str | None = None
    paid: int = 0

    def __post_init__(self):
        if not isinstance(self.burned, int) or self.burned <= 0:
            raise ValueError("a listing needs a burn")

    @property
    def left(self):
        return self.burned * PAYABLE[0] // PAYABLE[1] - self.paid

    def open_at(self, block):
        return self.opened <= block <= self.opened + LIFE

    def offer(self, block):
        """What the next verified finding is worth at this block."""
        return max(0, self.left * FINDING[0] // FINDING[1]) if self.open_at(block) else 0

    def pay(self, block):
        amount = self.offer(block)
        self.paid += amount
        return amount


class Budget:
    """Every listing, rebuilt from the burns on chain and the awards in the ledger."""

    def __init__(self, burns, ledger=(), floor=MIN_FEE):
        self.floor = floor
        self.unread = sorted(burns, key=lambda burn: (burn.block, burn.index), reverse=True)
        self.spent = Counter()
        for entry in ledger:
            for award in entry["awards"]:
                self.spent[award["listing"]] += award["rao"]
        self.listings = {}  # by id, in chain order
        self.latest = {}    # (lister, rule) -> its latest listing
        self.named = {}     # pack hash -> {(lister, block)} of the burns that named it on a listing

    def at(self, block):
        """Read the burns made before `block`. Later calls must not go back in time.

        A lister that burns again for its rule adds to the open listing, which still ends on the same
        day. It also names the pack to use from now on, for its older listings too: claims made in
        time are settled after the ninety days if the fix comes late.
        """
        while self.unread and self.unread[-1].block < block:
            burn = self.unread.pop()
            if burn.alpha <= 0:
                continue
            listing = self.latest.get((burn.lister, burn.rule))
            if listing and listing.open_at(burn.block):
                listing.burned += burn.alpha
            elif burn.tao >= minimum_fee(burn.registration_cost, floor=self.floor):
                name = f"{burn.block}-{burn.index}"
                self.listings[name] = self.latest[burn.lister, burn.rule] = Listing(
                    burn.alpha, burn.block, name, burn.lister, burn.rule, burn.pack_sha256, self.spent[name])
            if (burn.lister, burn.rule) in self.latest:
                self.named.setdefault(burn.pack_sha256, set()).add((burn.lister, burn.block))
            if listing:
                for listing in self.listings.values():
                    if (listing.lister, listing.rule) == (burn.lister, burn.rule):
                        listing.pack_sha256 = burn.pack_sha256

    def funded(self, rules, pack_sha256, block):
        """The listings that pay for a finding on this pack committed at `block`. Each pays its own half."""
        self.at(block)
        return [listing for listing in self.listings.values()
                if listing.rule in rules and listing.pack_sha256 == pack_sha256 and listing.offer(block)]

    def settle(self, claim, pack_sha256, block):
        """Pay a claim for the flaws it holds and was not paid for yet, and return those awards.

        They come from the listings that were open when it was committed, once they name this pack.
        """
        awards = []
        for listing in map(self.listings.get, claim["listings"]):
            if listing and listing.pack_sha256 == pack_sha256:
                done = sum(award["listing"] == listing.id for award in claim["awards"])
                for _, name in claim["holds"][done:]:
                    if rao := listing.pay(claim["block"]):
                        awards.append({"flaw": name, "listing": listing.id, "rao": rao, "block": block})
        claim["awards"] = claim["awards"] + awards
        return awards

    def summary(self, rules, pack_sha256, block):
        """What the report says about every listing of these rules."""
        self.at(block)
        return [{"id": listing.id, "lister": listing.lister, "left": listing.left,
                 "state": "expired" if not listing.open_at(block) else
                          "open" if listing.pack_sha256 == pack_sha256 else "names another pack"}
                for listing in self.listings.values() if listing.rule in rules]


def debts(ledger, payouts):
    """[[hotkey, rao]] still owed, oldest first: awards minus what the chain really paid afterwards."""
    awards = [(award["block"], entry["hotkey"], award["rao"]) for entry in ledger for award in entry["awards"]]
    awards = sorted(awards, key=lambda award: award[0])[::-1]
    unpaid = []
    for block, paid in [*payouts, (inf, {})]:
        while awards and awards[-1][0] < block:
            unpaid.append(list(awards.pop()[1:]))
        paid = dict(paid)
        for debt in unpaid:
            part = min(debt[1], paid.get(debt[0], 0))
            if part:
                debt[1] -= part
                paid[debt[0]] -= part
        unpaid = [debt for debt in unpaid if debt[1]]
    return unpaid


def weights(debts, slot):
    """Weights for one tempo, and the debts still open after it. Oldest debt first.

    `slot` is the alpha the chain pays to miners this tempo. What no debt claims goes to the
    subnet owner's UID, where the chain burns it.
    """
    left, row, open_debts = slot, {}, []
    for hotkey, owed in debts:
        pay = min(owed, left)
        left -= pay
        if pay:
            row[hotkey] = row.get(hotkey, 0) + pay
        if owed > pay:
            open_debts.append((hotkey, owed - pay))
    return {key: rao / slot for key, rao in {OWNER: left, **row}.items()}, open_debts
