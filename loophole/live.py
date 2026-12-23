"""Rounds on a chain that runs by itself. Nobody opens or announces them: the block number is the clock.

Everything a validator needs is on chain, so one that was switched off, or that starts a week late,
reaches the same ledger and the same weights as one that never stopped. So does anybody who checks.
"""

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import shutil

from targets.bitmind_sn34 import pack as bitmind
from .budget import Budget
from .burns import MESSAGE
from .chain import SALT_BYTES, Burn
from .demo import ANY_FRAME, FIRST_DRAFT, WITH_FIX
from .packs import fingerprint, variant
from .subtensor_chain import steps
from .validator import Round, _save, covered_by, knowledge, next_weights, owed, pay, read_ledger

CYCLE, COMMIT, REVEAL = 360, 240, 60  # blocks: 72, 48 and 12 minutes
DIGEST = 32


@dataclass(frozen=True)
class Cycle:
    """Miners commit in [opens, seed), the block `seed` makes the worlds, reveals count up to `closes`.

    Burns count from the next cycle on. Otherwise a team that sees a commitment could name another pack
    before the reveal, and the commitment would not be paid.
    """
    number: int

    @classmethod
    def at(cls, block):
        return cls(block // CYCLE)

    @property
    def opens(self):
        return self.number * CYCLE

    @property
    def seed(self):
        return self.opens + COMMIT

    @property
    def closes(self):
        return self.seed + REVEAL


def naming(digest, rule):
    """What a miner stores: the digest of its salted file, and which rule the file is for."""
    return bytes.fromhex(digest) + rule.encode("ascii")


def named(data):
    """(digest, rule), or nothing if these bytes are not such a commitment."""
    rule = data[DIGEST:].decode("ascii", "replace")
    return (data[:DIGEST].hex(), rule) if MESSAGE.fullmatch(f"loophole:list:{rule}:{'0' * 64}") else None


def changes(counter, low, high):
    """Every block in (low, high] in which a counter that never goes down moved, with few questions."""
    seen = {}

    def at(block):
        if block not in seen:
            seen[block] = counter(block)
        return seen[block]

    found, spans = [], [(low, high)]
    while spans:
        low, high = spans.pop()
        if low >= high or at(low) == at(high):
            continue
        if high - low == 1:
            found.append(high)
            continue
        middle = (low + high) // 2
        spans += [(middle, high), (low, middle)]
    return found


def story(folder):
    """The packs our own subnet accepts, oldest first: the three versions of the demo. Built anew on every start."""
    shutil.rmtree(folder, ignore_errors=True)
    return [variant(bitmind, Path(folder) / name, text) for name, text in
            (("live_first_draft", FIRST_DRAFT), ("live_any_frame", ANY_FRAME), ("live_with_fix", WITH_FIX))]


class LiveRound(Round):
    """One rule's part of a cycle, rebuilt from what miners stored on chain."""

    def __init__(self, chain, cycle, rule, version, commitments=()):
        super().__init__(chain, f"{rule}-{cycle.number}", rule, 1)
        self.phase, self.cycle, self.chosen = "reveal", cycle, version
        chain.commitments.update(commitments)
        for key in commitments:
            stored = chain.read_commitment(key, cycle.closes)
            if stored and stored[0] >= cycle.seed:
                data = bytes.fromhex(stored[1])
                try:
                    self.reveal(key, data[:SALT_BYTES], data[SALT_BYTES:])
                except ValueError as error:
                    print(f"  {key}: {error}")

    def version(self):
        return self.chosen

    def burns(self):
        return [burn for burn in self.chain.burns if burn.block < self.cycle.opens]


class Validator:
    """Judges every finished cycle once and then says who is owed. `versions` are the accepted packs, oldest first."""

    def __init__(self, chain, versions, first):
        self.chain = chain
        self.versions = [(pack, fingerprint(Path(pack.__file__).parent)) for pack in versions]
        self.path = chain.root / "state.json"
        state = {"next": Cycle.at(first).number, "unread": first, "burns": [], "payouts": [], "ledger": []}
        if self.path.exists():
            state = json.loads(self.path.read_text(encoding="utf-8"))
        self.next = Cycle(state["next"])
        chain.unread = state["unread"]
        chain.burns = [Burn(**burn) for burn in state["burns"]]
        chain.payouts = [(block, paid) for block, paid in state["payouts"]]
        # A cycle that was not finished leaves files behind. It is judged again from the saved ledger.
        _save(chain.root / "ledger.json", state["ledger"])
        for report in chain.root.glob("*/findings.json"):
            if int(report.parent.name.rpartition("-")[2]) >= self.next.number:
                shutil.rmtree(report.parent)

    def save(self):
        chain = self.chain
        _save(self.path, {"next": self.next.number, "unread": chain.unread, "burns": [asdict(burn) for burn in chain.burns],
                          "payouts": chain.payouts, "ledger": read_ledger(chain)})

    def catch_up(self, submit=True):
        """Judge every cycle that is over and final, then send one row. Returns the reports."""
        reports = []
        while self.next.closes <= self.chain.final:
            reports += self.judge(self.next)
            self.next = Cycle(self.next.number + 1)
            self.save()
        if submit:
            self.chain.advance()
            self.chain.wait_for_weights()
            pay(self.chain)
            self.save()
        return reports

    def judge(self, cycle):
        """All rounds of one cycle: one per rule that somebody attacked, and one per pack that changed."""
        chain = self.chain
        chain.advance(cycle.seed)
        chain.refresh()
        chain.wait_final(cycle.closes)
        by_rule = {}
        for key in chain.miners:
            stored = chain.read_commitment(key, cycle.seed - 1)
            if stored and stored[0] >= cycle.opens and (entry := named(bytes.fromhex(stored[1]))):
                by_rule.setdefault(entry[1], {})[key] = stored[0], entry[0]
        budget = Budget([burn for burn in chain.burns if burn.block < cycle.opens], floor=chain.floor)
        budget.at(cycle.opens)
        listings = list(budget.listings.values())
        reports = []
        for rule, commitments in sorted(by_rule.items()):
            if version := self.newest(rule, [listing for listing in listings if listing.open_at(cycle.opens)]):
                reports.append(LiveRound(chain, cycle, rule, version, commitments).finish(submit=False))
        for rule in sorted({listing.rule for listing in listings}):
            version = self.newest(rule, listings)
            if version and any(claim["pack"] in version[0].RULES and claim["judged_with"] != knowledge(*version)
                               for claim in read_ledger(chain)):
                reports.append(LiveRound(chain, cycle, rule, version).finish(submit=False))
        return reports

    def newest(self, rule, listings):
        """The latest accepted pack that a listing paying for this rule names. So nobody can bring an older one back."""
        for pack, digest in reversed(self.versions):
            if rule in pack.RULES and any(listing.pack_sha256 == digest and listing.rule in covered_by(pack, rule)
                                          for listing in listings):
                return pack, digest
        return None


def compare(chain, cycle):
    """The rows that validators sent after this cycle against the ledger rebuilt from chain data.

    Call it before the next cycle is judged. A row says who is owed at the block its sender had read. That is
    the block before it landed, or one before an epoch that paid in between.
    """
    verdicts = {}
    for key, (sent, row) in chain.rows(min(Cycle(cycle.number + 1).closes, chain.final)).items():
        if sent <= cycle.closes:
            verdicts[key] = "sent nothing" if chain.final >= Cycle(cycle.number + 1).closes else "nothing yet"
            continue
        chain.advance(sent - 1)
        paid = [block for block, _ in chain.payouts if cycle.closes < block < sent]
        verdicts[key] = "differs"
        for block in {sent - 1, *(block - 1 for block in paid)}:
            chain.advance(block)
            expected = steps(next_weights(chain, owed(chain)))
            if {chain.uids[name]: weight for name, weight in expected.items() if weight} == row:
                verdicts[key] = "same"
    return verdicts


def audit(chain, versions, first):
    """Every finished cycle from chain data alone: (cycle, reports, verdict on each validator's row)."""
    validator = Validator(chain, versions, first)
    while validator.next.closes <= chain.final:
        cycle = validator.next
        reports = validator.judge(cycle)
        validator.next = Cycle(cycle.number + 1)
        yield cycle, reports, compare(chain, cycle)
