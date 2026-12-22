"""The payout rule of docs/economics.md in code: a listing never pays out what it did not burn.

Everything is counted in rao of Loophole alpha (10^9 rao = 1 alpha) with whole numbers, so
every validator that reads the same chain events gets the same result. No price is needed.

This module is not wired into `Round.finish` yet. The prototype gives a finder one full
round; `weights` below is what replaces that when a listing carries a budget.
"""

from dataclasses import dataclass, field

from .chain import OWNER

ALPHA = 10 ** 9
PAYABLE = (4, 5)          # at most 80% of the burned alpha can ever be paid out
FINDING = (1, 2)          # each finding is worth half of what is left
LIFE = 90 * 7200          # blocks; what nobody won by then is never paid
MIN_FEE_TAO = 10
LAUNCH_SHARE = 0.05       # of the current subnet registration cost, for a rule not live yet
MAX_QUEUE_DAYS = 30       # a listing that could push payouts beyond this has to wait


def minimum_fee(registration_cost_tao, target_miner_pay_tao_per_day=None):
    """Smallest listing fee, from chain values. A live rule also gives its daily miner pay."""
    if target_miner_pay_tao_per_day is None:
        return max(MIN_FEE_TAO, LAUNCH_SHARE * registration_cost_tao)
    return max(MIN_FEE_TAO, target_miner_pay_tao_per_day)


@dataclass
class Listing:
    burned: int           # from the AddStakeBurn event of the payer
    opened: int           # block of that event
    paid: list = field(default_factory=list)

    def __post_init__(self):
        if not isinstance(self.burned, int) or self.burned <= 0:
            raise ValueError("a listing needs a burn")

    @property
    def left(self):
        return self.burned * PAYABLE[0] // PAYABLE[1] - sum(self.paid)

    def offer(self, block):
        """What the next verified finding is worth at this block."""
        if not self.opened <= block <= self.opened + LIFE:
            return 0
        return self.left * FINDING[0] // FINDING[1]

    def settle(self, report, block):
        """Turn a round report into debts: [(hotkey, rao)], one per flaw it is first to show."""
        debts = []
        for row in report["findings"]:
            for _ in row.get("paid_for", ()):
                if amount := self.offer(block):
                    self.paid.append(amount)
                    debts.append((row["hotkey"], amount))
        return debts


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
            row[hotkey] = row.get(hotkey, 0) + pay / slot
        if owed > pay:
            open_debts.append((hotkey, owed - pay))
    return {OWNER: left / slot, **row}, open_debts


def can_open(burned, debts, listings, miner_alpha_per_day):
    """Refuse a listing that could make finders wait longer than MAX_QUEUE_DAYS."""
    promised = sum(amount for _, amount in debts) + sum(listing.left for listing in listings)
    return promised + burned * PAYABLE[0] // PAYABLE[1] <= MAX_QUEUE_DAYS * miner_alpha_per_day
