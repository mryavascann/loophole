"""Rounds on a chain that runs by itself. Nobody opens or announces them: the block number is the clock.

Everything a validator needs is on chain, so one that was switched off, or that starts a week late,
reaches the same ledger and the same weights as one that never stopped. So does anybody who checks.
"""

from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
import shutil
from types import ModuleType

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
LANDING = 15  # blocks that a row may need from the last final block to its own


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


@dataclass(frozen=True)
class Version:
    """A pack that validators accepted. It counts from cycle `since`, so everybody can update before that."""
    pack: ModuleType
    digest: str
    since: int = 0


def story(folder):
    """What our own subnet accepts, by target and oldest first: the three versions of the demo. Built anew on every start."""
    shutil.rmtree(folder, ignore_errors=True)
    packs = [variant(bitmind, Path(folder) / name, text) for name, text in
             (("live_first_draft", FIRST_DRAFT), ("live_any_frame", ANY_FRAME), ("live_with_fix", WITH_FIX))]
    return {"bitmind": [Version(pack, fingerprint(Path(pack.__file__).parent)) for pack in packs]}


class LiveRound(Round):
    """One target's part of a cycle, rebuilt from what miners stored on chain. They may attack any of its rules."""

    def __init__(self, chain, cycle, name, version, burns, rule, commitments):
        super().__init__(chain, f"{name}-{cycle.number}", rule, 1)
        self.phase, self.chosen, self.known = "reveal", version, burns
        self.rules = {key: rule for key, (_, _, rule) in commitments.items()}
        chain.commitments.update({key: (block, digest) for key, (block, digest, _) in commitments.items()})
        for key in commitments:
            stored = chain.read_commitment(key, cycle.closes)
            if stored and stored[0] >= cycle.seed:
                data = bytes.fromhex(stored[1])
                try:
                    self.reveal(key, data[:SALT_BYTES], data[SALT_BYTES:])
                except ValueError as error:
                    print(f"  {key}: {error}")

    def version(self):
        return self.chosen.pack, self.chosen.digest

    def burns(self):
        return self.known

    def rule_of(self, key):
        return self.rules[key]


class Validator:
    """Judges every finished cycle once and then says who is owed. `targets` are the accepted packs, oldest first."""

    def __init__(self, chain, targets, first):
        self.chain, self.targets = chain, targets
        rules = [rule for versions in targets.values() for rule in {rule for version in versions for rule in version.pack.RULES}]
        if len(rules) != len(set(rules)):
            raise ValueError("a rule is in two targets")
        self.accepted = {(name, version.digest, version.since) for name in targets for version in targets[name]}
        self.path = chain.root / "state.json"
        state = {"next": Cycle.at(first).number, "unread": first, "burns": [], "payouts": [], "ledger": []}
        if self.path.exists():
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            changed = self.accepted ^ set(map(tuple, saved["accepted"]))
            if any(since < saved["next"] for _, _, since in changed):
                print("the packs accepted for past cycles are not those of the last start, so all cycles are read again")
            else:
                state = saved
        self.next = Cycle(state["next"])
        chain.unread = state["unread"]
        chain.burns = [Burn(**burn) for burn in state["burns"]]
        chain.payouts = [(block, paid) for block, paid in state["payouts"]]
        # A cycle that was not finished leaves files behind. It is judged again from the saved ledger.
        _save(chain.root / "ledger.json", state["ledger"])
        for folder in chain.root.iterdir():
            name, _, number = folder.name.rpartition("-")
            if name in targets and number.isdecimal() and int(number) >= self.next.number:
                shutil.rmtree(folder)

    def save(self):
        chain = self.chain
        _save(self.path, {"next": self.next.number, "unread": chain.unread, "burns": [asdict(burn) for burn in chain.burns],
                          "payouts": chain.payouts, "ledger": read_ledger(chain), "accepted": sorted(self.accepted)})

    def catch_up(self, submit=True):
        """Judge every cycle that is over and final, then send one row. Returns the reports."""
        reports = []
        while True:
            while self.next.closes <= self.chain.final:
                reports += self.judge(self.next)
                self.next = Cycle(self.next.number + 1)
                self.save()
            if not submit:
                return reports
            self.chain.advance()
            self.chain.wait_for_weights()
            if self.next.closes - self.chain.block > LANDING:
                pay(self.chain)
                self.save()
                return reports
            # The row would land after the next cycle, so it has to know that one too.
            self.chain.wait_final(self.next.closes)

    def judge(self, cycle):
        """One round per target that was attacked, or whose older claims have to be looked at again."""
        chain = self.chain
        chain.advance(cycle.seed)
        chain.refresh()
        chain.wait_final(cycle.closes)
        commitments = {}
        for key in chain.miners:
            stored = chain.read_commitment(key, cycle.seed - 1)
            if stored and stored[0] >= cycle.opens and (entry := named(bytes.fromhex(stored[1]))):
                commitments[key] = stored[0], *entry
        burns = [burn for burn in chain.burns if burn.block < cycle.opens]
        return [report for name in sorted(self.targets) if (report := self.round(cycle, name, burns, commitments))]

    def round(self, cycle, name, burns, commitments):
        """The report of this cycle's round for one target, or None if there is nothing to do."""
        chain = self.chain
        version, burns = self.in_force(cycle, name, burns)
        if version is None:
            return None
        ledger = read_ledger(chain)
        budget = Budget(burns, ledger, chain.floor)
        budget.at(cycle.opens)
        paying = [listing for listing in budget.listings.values()
                  if listing.pack_sha256 == version.digest and listing.rule in version.pack.RULES]
        attacked = {rule for rule in version.pack.RULES for listing in paying
                    if listing.open_at(cycle.opens) and listing.rule in covered_by(version.pack, rule)}
        commitments = {key: entry for key, entry in commitments.items() if entry[2] in attacked}
        old = [claim for claim in ledger if claim["pack"] in version.pack.RULES]
        known = knowledge(version.pack, version.digest)
        if not commitments and not any(claim["judged_with"] != known or budget.settle(claim, version.digest, cycle.seed)
                                       for claim in old):
            return None
        return LiveRound(chain, cycle, name, version, burns, paying[0].rule if paying else min(version.pack.RULES),
                         commitments).finish(submit=False)

    def in_force(self, cycle, name, burns):
        """The one pack that judges a target in this cycle, and the burns as they count under it.

        It is the latest accepted pack that any listing has named. A listing that names an older one follows,
        so nobody can bring an older pack back, and a stranger's listing cannot leave the team's behind.
        """
        versions = [version for version in self.targets[name] if version.since <= cycle.number]
        budget = Budget(burns, floor=self.chain.floor)
        budget.at(cycle.opens)
        while versions and versions[-1].digest not in budget.named:
            versions.pop()
        if not versions:
            return None, burns
        known = {version.digest for version in versions}
        return versions[-1], [replace(burn, pack_sha256=versions[-1].digest) if burn.pack_sha256 in known else burn
                              for burn in burns]


def sent_rows(chain, first, last):
    """{hotkey: [(block, row)]} of all rows that validators sent in [first, last], also those replaced since."""
    found, blocks = {}, [last]
    while blocks:
        for key, (sent, row) in chain.rows(blocks.pop()).items():
            rows = found.setdefault(key, [])
            if sent >= first and (sent, row) not in rows:
                rows.append((sent, row))
                blocks.append(sent - 1)
    return found


def compare(chain, cycle):
    """The rows that validators sent after this cycle against the ledger rebuilt from chain data.

    Call it before the next cycle is judged. A row says who is owed at the block its sender had read. That is
    the block before it landed, or one before an epoch that paid in between.
    """
    verdicts, after = {}, Cycle(cycle.number + 1).closes
    for key, rows in sent_rows(chain, cycle.closes + 1, min(after, chain.final)).items():
        if not rows:
            verdicts[key] = "sent nothing" if chain.final >= after else "nothing yet"
        elif all(matches(chain, cycle, sent, row) for sent, row in rows):
            verdicts[key] = "same"
        else:
            verdicts[key] = "differs"
    return verdicts


def matches(chain, cycle, sent, row):
    chain.advance(sent - 1)
    paid = [block for block, _ in chain.payouts if cycle.closes < block < sent]
    for block in {sent - 1, *(block - 1 for block in paid)}:
        chain.advance(block)
        expected = steps(next_weights(chain, owed(chain)))
        if {chain.uids[name]: weight for name, weight in expected.items() if weight} == row:
            return True
    return False


def audit(chain, targets, first):
    """Every finished cycle from chain data alone: (cycle, reports, verdict on each validator's row)."""
    validator = Validator(chain, targets, first)
    while validator.next.closes <= chain.final:
        cycle = validator.next
        reports = validator.judge(cycle)
        validator.next = Cycle(cycle.number + 1)
        yield cycle, reports, compare(chain, cycle)
