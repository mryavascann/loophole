"""Rounds on a chain that runs by itself. Nobody opens or announces them: the block number is the clock.

Everything a validator needs is on chain, so one that was switched off, or that starts a week late,
reaches the same ledger and the same weights as one that never stopped. So does anybody who checks.
"""

from dataclasses import asdict, dataclass, replace
from functools import cache
import json
from pathlib import Path
import shutil
from types import ModuleType

from targets.bitmind_sn34 import pack as bitmind
from targets.taoshi_sn8 import pack as taoshi
from .budget import Budget
from .burns import MESSAGE
from .chain import SALT_BYTES, Burn
from .demo import ANY_FRAME, FIRST_DRAFT, WITH_FIX
from .packs import fingerprint, live_subnet, load, no_fix, privacy, variant
from .subtensor_chain import steps
from .validator import Round, _save, closed_by, covered_by, knowledge, next_weights, owed, pay, read_ledger

CYCLE, COMMIT, REVEAL = 360, 240, 60  # blocks: 72, 48 and 12 minutes
DIGEST = 32
LANDING = 15  # blocks that a row may need from the last final block to its own
NOTICE = 20   # cycles, one day
STATE = "state.json"
CODE = fingerprint(Path(__file__).parent)  # of the code this process runs. Other code may judge an old claim differently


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
    """A pack that validators accepted. It counts from cycle `since`, so everybody can update before that.

    One that they refuse before it counts stays in the list as `refused`. It never judges, and a listing that names
    it keeps paying for the pack before it. If it were taken out, findings made while it waited would go unpaid.
    """
    pack: ModuleType
    digest: str
    since: int = 0
    refused: bool = False


def accept(pack, since=0, refused=False):
    return Version(pack, fingerprint(Path(pack.__file__).parent), since, refused)


def story(folder, team_key=None, embargo=0, run=load):
    """What our own subnet accepts, by target and oldest first: the three versions of the demo and, once the example
    team has a key, a rule whose findings that team reads first. Built anew on every start. `run` is how packs run."""
    shutil.rmtree(folder, ignore_errors=True)
    packs = [variant(bitmind, Path(folder) / name, text, run) for name, text in
             (("live_first_draft", FIRST_DRAFT), ("live_any_frame", ANY_FRAME), ("live_with_fix", WITH_FIX))]
    targets = {"bitmind": [accept(pack) for pack in packs]}
    if team_key:
        secret = no_fix("taoshi_before_fix") + f"OWNER_KEY = {team_key!r}\nEMBARGO = {embargo!r}\n"
        targets["taoshi"] = [accept(variant(taoshi, Path(folder) / "live_private", secret, run))]
    return targets


def in_force(chain, versions, cycle):
    """(the one pack that judges a target in this cycle, or None; the burns as they count under it).

    It is the latest accepted pack that a listing has named. Every listing that names an accepted one follows,
    so nobody can bring an older pack back, and a stranger's listing cannot leave the team's behind.

    A pack counts from the cycle after a listing names it. On a private rule only those of the first cycle do. Every
    later one waits until all files from before its naming are open, and NOTICE cycles more. The team may have read them already, and the
    pack decides what a file means. So everybody gets the time to run `check_pack --ledger` on it and to refuse it.
    """
    burns = [burn for burn in chain.burns if burn.block < cycle.opens]
    versions = [version for version in versions if version.since <= cycle.number]
    budget, found = Budget(burns, floor=chain.floor), None
    budget.at(cycle.opens)
    named_at = {version: first_naming(chain, version, budget.named) for version in versions if not version.refused}
    start = min((block for block in named_at.values() if block is not None), default=None)
    for version, block in named_at.items():
        embargo = privacy(version.pack)[1]
        if block is None:
            continue
        wait = embargo + NOTICE if embargo and Cycle.at(block) != Cycle.at(start) else 0
        if block < Cycle(cycle.number - wait).opens:
            found = version
    if found:  # a listing that named one accepted pack pays on, also while its next one is not accepted yet
        known, named, follows = {version.digest for version in versions}, set(budget.named), set()
        for i, burn in enumerate(burns):
            if burn.pack_sha256 in known and burn in named:
                follows.add((burn.lister, burn.rule))
            if burn.pack_sha256 in known or (burn.lister, burn.rule) in follows:
                burns[i] = replace(burn, pack_sha256=found.digest)
    return found, burns


def may_name(chain, version, burn):
    """The pack of a live subnet has to be named by whoever owned the subnet at that moment."""
    subnet = live_subnet(version.pack)
    return subnet is None or chain.subnet_owner(subnet, burn.block) == burn.lister


def first_naming(chain, version, namings):
    """The block in which a listing first named this pack, or None."""
    return next((burn.block for burn in namings if burn.pack_sha256 == version.digest and may_name(chain, version, burn)), None)


def fixes(chain, versions, cycle, found):
    """What was on chain first, a miner's commitment or the hash of the fix? Two answers for the pack in force:

    {flaw: the block in which a pack that closes it was first named}, and the blocks in which a listing named a pack
    that does not count yet. A team can name a hash before it shows the pack to anybody, and claims that come after it wait.
    """
    versions = [version for version in versions if version.since <= cycle.number]
    budget = Budget([burn for burn in chain.burns if burn.block < cycle.seed], floor=chain.floor)
    budget.at(cycle.seed)
    past = versions[:versions.index(found) + 1]
    closed = {}
    for version in past:
        if not version.refused and (block := first_naming(chain, version, budget.named)) is not None:
            for flaw in closed_by(found.pack, version.pack):
                closed[flaw] = min(block, closed.get(flaw, block))
    settled = {version.digest for version in versions if version in past or version.refused}
    rules, coming = {rule for version in versions for rule in version.pack.RULES}, {}
    for burn in budget.named:
        listing = burn.lister, burn.rule
        if burn.rule in rules and budget.latest[listing].open_at(cycle.seed) and may_name(chain, found, burn):
            if burn.pack_sha256 in settled:
                coming[listing] = []
            elif listing in coming:  # it pays already
                coming[listing].append(burn.block)
    return closed, [block for blocks in coming.values() for block in blocks]


def judged_from(block, coming, embargo):
    """The first cycle that can judge a claim from this block. Validators have NOTICE cycles to accept a pack that was
    named before it, and on a private rule the pack cannot count earlier than an embargo after that."""
    return max((Cycle.at(named).number + embargo + NOTICE + 1 for named in coming if named < block), default=0)


def on_offer(version, burns, block, floor, ledger=()):
    """(the listings that name this pack, the rules that a miner can win something for with a commitment at a block).
    `burns` are those that count in its cycle."""
    budget = Budget(burns, ledger, floor)
    budget.at(block)
    paying = [listing for listing in budget.listings.values()
              if listing.pack_sha256 == version.digest and listing.rule in version.pack.RULES]
    return paying, {rule for rule in version.pack.RULES for listing in paying
                    if listing.open_at(block) and listing.rule in covered_by(version.pack, rule)}


def opening(chain, cycle, embargo):
    """The drand round that must open the findings of a cycle: `embargo` cycles after its seed block."""
    from .private import round_at  # needs PyNaCl, which open rules do without
    return round_at(chain.time_at(cycle.seed) + embargo * CYCLE * chain.block_time)


class LiveRound(Round):
    """One target's part of a cycle, rebuilt from what miners stored on chain. They may attack any of its rules."""

    def __init__(self, chain, cycle, name, version, burns, rule, commitments, closed, waits):
        super().__init__(chain, f"{name}-{cycle.number}", rule, 1)
        self.fixed, self.waits = closed, waits
        self.phase, self.cycle, self.chosen, self.known = "reveal", cycle, version, burns
        self.owner_key, self.embargo = privacy(version.pack)
        self.due = opening(chain, cycle, self.embargo) if self.embargo else None
        self.rules = {key: rule for key, (_, _, rule) in commitments.items()}
        chain.commitments.update({key: (block, digest) for key, (block, digest, _) in commitments.items()})
        read = self.unlock if self.embargo else self.read
        for key in commitments:
            if file := read(key):
                try:
                    self.reveal(key, *file)
                except ValueError as error:
                    print(f"  {key}: {error}")

    def read(self, key):
        """(salt, file) that a miner stored in the open."""
        stored = self.chain.read_commitment(key, self.cycle.closes)
        if stored and stored[0] >= self.cycle.seed:
            data = bytes.fromhex(stored[1])
            return data[:SALT_BYTES], data[SALT_BYTES:]
        return None

    def unlock(self, key):
        """(salt, file) behind a lock that has opened by now, if the team was sent the same file."""
        from .private import opened
        stored = self.chain.read_lock(key, self.cycle.closes)
        if not stored or stored[0] < self.cycle.seed or stored[1].round != self.due:
            return None
        return opened(self.owner_key, stored[1], self.chain.unlock(stored[1]))

    @property
    def award_block(self):
        """A private round is judged with the open one that ends an embargo later. Its awards are no older than those."""
        return Cycle(self.cycle.number + self.embargo).seed

    def unpaid(self, ledger):
        """The chain has paid since the seed block of a private round."""
        if self.embargo:
            self.chain.advance(Cycle(self.cycle.number + self.embargo).closes)
        return super().unpaid(ledger)

    def version(self):
        if fingerprint(Path(self.chosen.pack.__file__).parent) != self.chosen.digest:
            raise SystemExit("the pack's files changed after this validator started, restart it")
        return self.chosen.pack, self.chosen.digest

    def burns(self):
        return self.known

    def rule_of(self, key):
        return self.rules[key]

    def closed(self, target, pack_sha256):
        return self.fixed


def check_privacy(pack):
    """Refuse a pack whose key, embargo or subnet does not work now, not at the first claim in some later cycle."""
    live_subnet(pack)
    if key := privacy(pack)[0]:
        from .private import owner_copy
        try:
            owner_copy(key, bytes(SALT_BYTES), b"{}")
        except Exception as error:
            raise ValueError(f"the OWNER_KEY of {pack.__file__} seals nothing: {error}") from error


def has_sent(root):
    """Did an earlier process of this validator send a row? Then the chain pays that row until the next one."""
    path = Path(root) / STATE
    return path.exists() and json.loads(path.read_text(encoding="utf-8")).get("sent", False)


class Validator:
    """Judges every finished cycle once and then says who is owed. `targets` are the accepted packs, oldest first."""

    def __init__(self, chain, targets, first):
        self.chain, self.targets = chain, targets
        rules = [rule for versions in targets.values() for rule in {rule for version in versions for rule in version.pack.RULES}]
        if len(rules) != len(set(rules)):
            raise ValueError("a rule is in two targets")
        for version in (version for versions in targets.values() for version in versions):
            check_privacy(version.pack)
        self.embargo = {}  # by target. All its cycles wait equally long, so an older claim is never judged later
        for name, versions in targets.items():
            self.embargo[name], *others = {privacy(version.pack)[1] for version in versions}
            if others:
                raise ValueError(f"all packs of {name} need the same embargo")
        self.first = Cycle.at(first).number
        self.accepted = {(name, version.digest, version.since, version.refused) for name in targets for version in targets[name]}
        self.path = chain.root / STATE
        self.start = first
        self.load()

    def load(self):
        """Go back to the last finished cycle, or to the first one."""
        chain, targets = self.chain, self.targets
        state = {"next": self.first, "unread": self.start, "burns": [], "payouts": [], "ledger": [], "sent": False}
        if self.path.exists():
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            changed = self.accepted ^ set(map(tuple, saved["accepted"]))
            if saved.get("code") != CODE or any(since < saved["next"] for _, _, since, _ in changed):
                print("the code, or a pack accepted for past cycles, is not that of the last start, so all cycles are read again")
            else:
                state = saved
        self.next, self.sent = Cycle(state["next"]), state["sent"]  # `sent`: this ledger was once complete, and a row said so
        chain.unread = state["unread"]
        chain.burns = [Burn(**burn) for burn in state["burns"]]
        chain.payouts = [(block, paid) for block, paid in state["payouts"]]
        # A cycle that was not finished leaves files behind. It is judged again from the saved ledger.
        _save(chain.root / "ledger.json", state["ledger"])
        for folder in chain.root.iterdir():
            name, _, number = folder.name.rpartition("-")
            if name in targets and number.isdecimal() and int(number) + self.embargo[name] >= self.next.number:
                shutil.rmtree(folder)

    def save(self):
        chain = self.chain
        _save(self.path, {"next": self.next.number, "unread": chain.unread, "burns": [asdict(burn) for burn in chain.burns],
                          "payouts": chain.payouts, "ledger": read_ledger(chain), "accepted": sorted(self.accepted), "code": CODE,
                          "sent": self.sent})

    def catch_up(self, submit=True):
        """Judge every cycle that is over and final, then send one row. Returns the reports."""
        reports = []
        while True:
            while self.next.closes <= self.chain.final:
                try:
                    reports += self.judge()
                except Exception:
                    if submit and self.sent:
                        self.repeat()
                    raise
                self.save()
            if not submit:
                return reports
            self.chain.advance()
            self.chain.wait_for_weights()
            if self.next.closes - self.chain.block > LANDING:
                pay(self.chain)
                self.sent = True
                self.save()
                return reports
            # The row would land after the next cycle, so it has to know that one too.
            self.chain.wait_final(self.next.closes)

    def repeat(self):
        """Say what the last finished cycle still owes. The chain pays a row again at every epoch until another
        replaces it, so while something keeps us from judging, for example a silent beacon, silence would pay twice."""
        self.load()
        self.chain.advance()
        self.chain.wait_for_weights()
        pay(self.chain)

    def judge(self):
        """Everything that can be read now that the next cycle is over: its open targets, and each private target's
        cycle whose locks have opened. Then go on to the cycle after it."""
        reports = []
        for embargo in sorted(set(self.embargo.values())):
            if self.next.number - embargo >= self.first:
                reports += self.rounds(Cycle(self.next.number - embargo), embargo)
        self.next = Cycle(self.next.number + 1)
        return reports

    def rounds(self, cycle, embargo):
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
        return [report for name in sorted(self.targets) if self.embargo[name] == embargo
                and (report := self.round(cycle, name, commitments))]

    def round(self, cycle, name, commitments):
        """The report of this cycle's round for one target, or None if there is nothing to do."""
        chain = self.chain
        chain.advance(cycle.seed)
        version, burns = in_force(chain, self.targets[name], cycle)
        if version is None:
            return None
        ledger = read_ledger(chain)
        budget = Budget(burns, ledger, chain.floor)
        budget.at(cycle.opens)
        paying, attacked = on_offer(version, burns, cycle.opens, chain.floor, ledger)
        commitments = {key: entry for key, entry in commitments.items() if entry[2] in attacked}
        old = [claim for claim in ledger if claim["pack"] in version.pack.RULES]
        known = knowledge(version.pack, version.digest)
        closed, coming = fixes(chain, self.targets[name], cycle, version)

        def waits(claim):
            return cycle.number < judged_from(claim["block"], coming, self.embargo[name])

        if not commitments and not any(claim["judged_with"] != known or claim.get("waits") and not waits(claim)
                                       or budget.settle(claim, version.digest, cycle.seed) for claim in old):
            return None
        return LiveRound(chain, cycle, name, version, burns, paying[0].rule if paying else min(version.pack.RULES),
                         commitments, closed, waits).finish(submit=False)


def sent_rows(chain, first, last):
    """{hotkey: [(block, row)]} of all rows that validators sent in [first, last], also those replaced since.
    Each is read at the block it landed in. The chain clears the weights on a UID when somebody else gets it."""
    rows_at, found, blocks = cache(chain.rows), {}, [last]
    while blocks:
        for key, (sent, _) in rows_at(blocks.pop()).items():
            rows = found.setdefault(key, [])
            if sent >= first and sent not in (block for block, _ in rows):
                rows.append((sent, rows_at(sent)[key][1]))
                blocks.append(sent - 1)
    return found


def compare(chain, cycle):
    """The rows that validators sent after this cycle against the ledger rebuilt from chain data.

    Call it before the next cycle is judged. A row says who is owed at the block its sender had read. That is
    the block before it landed, or one before an epoch that paid while the row was on its way.
    """
    verdicts, after = {}, Cycle(cycle.number + 1).closes
    last, voters = min(after, chain.final), cache(chain.voters)
    for key, rows in sent_rows(chain, cycle.closes + 1, last).items():
        if not any(key in voters(block) for block in (last, *(sent for sent, _ in rows))):
            continue  # consensus does not look at this row either
        if not rows:
            verdicts[key] = "sent nothing" if chain.final >= after else "nothing yet"
        elif all(matches(chain, cycle, sent, row) for sent, row in rows):
            verdicts[key] = "same"
        else:
            verdicts[key] = "differs"
    return verdicts


def matches(chain, cycle, sent, row):
    chain.advance(sent - 1)
    paid = [block for block, _ in chain.payouts if max(cycle.closes, sent - LANDING) < block < sent]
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
        cycle, reports = validator.next, validator.judge()
        yield cycle, reports, compare(chain, cycle)
