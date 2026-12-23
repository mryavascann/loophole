"""Commit and reveal rounds, first-finder accounting, and paying finders from listings."""

from collections import Counter
from dataclasses import asdict
from functools import cache
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from math import inf
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import unquote

from .budget import Budget, debts, weights
from .chain import OWNER, SALT_BYTES, Chain, commitment
from .packs import MAX_FILE, MIN_GAIN, REFUSED, UNKNOWN, find, fingerprint, flaws_of, index, load


@cache
def _here():
    """PACKS and FINGERPRINTS: the packs in targets/ and their hashes, taken when they are loaded into this process.

    Local rounds and the tools of a miner run them so. They are loaded at first use, because a validator on a network
    has no use for them: there each pack is a `Cell`, and code from somebody else never runs next to the key.
    """
    packs = index(map(load, find()))
    return {"PACKS": packs, "FINGERPRINTS": {rule: fingerprint(Path(pack.__file__).parent) for rule, pack in packs.items()}}


def __getattr__(name):
    if name in ("PACKS", "FINGERPRINTS"):
        return _here()[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


TRIES = 16  # hashes, for a pack that cannot build the worlds of one


def pack_hash(rule):
    """The hash every validator of a round should share. Refuses files that changed under a running process."""
    packs, known = _here()["PACKS"], _here()["FINGERPRINTS"].get(rule)
    if known and fingerprint(Path(packs[rule].__file__).parent) != known:
        raise ValueError("the pack's files changed after this validator started, restart it")
    return known


def is_move(data):
    """A JSON object may be a move this pack does not know yet. Everything else is junk."""
    try:
        return isinstance(move := json.loads(data.decode("utf-8")), dict) and bool(move)
    except REFUSED:
        return False


def attempt(work, honest):
    """What `work` returns for a stranger's file, or None if the file breaks it, so no file can stop a round.

    A machine without memory or free file handles breaks it too, and that must not get into the ledger. So after
    such an error `honest`, a new replay of honest work, has to run. If it fails, the round stops unsaved.
    """
    for again in (True, False):
        try:
            return work()
        except (OSError, MemoryError):
            if again:
                honest()
        except (Exception, SystemExit):
            return None
    return None


class Attribution:
    """Decide which flaws each claim shows, and give every flaw to the first claim that showed it.

    A target lists its known flaws. For each there is a version of the rule in which every
    other known flaw is fixed and only that one is open. A strategy shows a flaw if it still
    earns MIN_GAIN there. So a mix of paid flaws shows nothing new, however it is built, and a
    new flaw stays visible behind a paid one. A mix that needs several unpaid flaws to reach
    MIN_GAIN takes the one it earns most from, so a pack that knows more never pays less.

    A claim is judged on the latest version of the rule that it still beats. If that version has
    no fix yet, nobody can tell two flaws apart: the first claim holds it and later ones wait.
    It also shows each flaw that a fix before that version closed, if this fix takes from it as much as
    MIN_GAIN is above ordinary work. So a flaw is paid once, in however many steps a team closes them.
    When the pack changes, all recorded claims are judged again, in order, on their own worlds.
    A payment stands: what a claim was paid for goes to nobody else, whatever the new pack sees in earlier ones.

    A pack that holds a fix also shows everybody how to use the flaw. So a claim is paid only for what no pack closes
    that was on chain before it: `named` has every pack that counts or has counted, with its hash and the block of that. A claim
    that came after the hash of a pack that does not count yet `waits` for it, because that pack may close its flaw.

    A move the pack cannot read is recorded too, as the text the miner sent. The team learns from it
    what its pack leaves out. Once a pack reads the move, it is judged like every other claim.
    """

    def __init__(self, target, ledger=(), knowledge="", named=(), waits=None, refused=()):
        self.target, self.knowledge, self.named, self.waits, self.refused = target, knowledge, named, waits, refused
        self.lower_bound = cache(self._lower_bound)
        self.runner = cache(target.Runner)
        self.find_worlds = cache(self._find_worlds)
        self.opened = cache(self._opened)
        self.sight = cache(lambda pack: self if pack is target else Attribution(pack))
        self.closed_by = cache(lambda pack: closed_by(target, pack))
        self.held = {}      # flaw -> the claim that holds it
        self.claims = []
        claims = [entry for entry in ledger if entry["pack"] in target.RULES]
        looks = [self._look_again(claim) if claim["judged_with"] != knowledge or claim.get("waits") and not waits(claim) else None
                 for claim in claims]
        self.paid = self._keep_paid(claims, looks)  # flaw -> the claim that was paid for it before
        for claim, look in zip(claims, looks):
            if look:
                self._judge_again(claim, *look)
            self._record(claim)

    def _lower_bound(self, data, worlds, rule):
        return self.runner(*worlds, rule).evaluate(self.target.Strategy.parse(data.encode())).lower_bound

    def _open(self, flaw):
        """The version of the rule in which only this flaw is open."""
        rule, name = flaw
        return flaws_of(self.target, rule)[name] if self.target.RULES[rule] else rule

    def _line(self, rule):
        """A rule, its fix, the fix of that one, and so on."""
        line = [rule]
        while fix := self.target.RULES[line[-1]]:
            line.append(fix)
        return line

    def _history(self, rule):
        """From the oldest rule that earlier packs made this one of, to this one."""
        path = [rule]
        while older := next((old for _, pack, _ in self.named for old, fix in pack.RULES.items()
                             if fix == path[0] and old in self.target.RULES and old not in path), None):
            path.insert(0, older)
        return path

    def _versions(self, rule):
        """The line of the oldest rule. Claims on every version since are judged on that line, also if this pack does not
        lead from there to here, or each flaw would have two names."""
        return self._line(self._history(rule)[0])

    def _flaws(self, version):
        return [(version, name) for name in sorted(flaws_of(self.target, version) if self.target.RULES[version] else {UNKNOWN: version})]

    def _opened(self, oldest):
        """The flaws that half a fix opened: the line of the oldest rule never had them. A flaw is new if one of the
        examples shows it and none that came before. All versions of a rule share this list."""
        line, start = self._line(oldest), ("check", "check-block-0")  # any fixed worlds do, and `check_pack` has tried these
        known, new = [flaw for version in line for flaw in self._flaws(version)], []
        for version, fix in self.target.RULES.items():
            if version in line or not fix or self._history(version)[0] != oldest:
                continue
            files = [json.dumps(asdict(strategy)) for strategy in getattr(self.target, "EXAMPLES", {}).get(version, ())]
            worlds = self.find_worlds(version, *start) or start
            for flaw in self._flaws(version):
                if any(self._gain(data, worlds, flaw) >= MIN_GAIN > max(self._gain(data, worlds, old) for old in known) for data in files):
                    new.append(flaw)
                    known.append(flaw)
        return new

    def _beaten(self, data, worlds, versions):
        return [version for version in versions if self._earns(data, worlds, version) >= MIN_GAIN]

    def latest(self, data, worlds, rule):
        """The latest version of a rule that a strategy still beats, or None."""
        return next(reversed(self._beaten(data, worlds, self._line(rule))), None)

    def gains(self, data, worlds, rule):
        """What a strategy earns from each flaw of the latest version it still beats, then of those before it, and then
        from those that only half a fix opened."""
        line = self._versions(rule)
        last = max(map(line.index, self._beaten(data, worlds, line)), default=0)
        flaws = [flaw for version in reversed(line[:last + 1]) for flaw in self._flaws(version)]
        return {flaw: self._gain(data, worlds, flaw) for flaw in [*flaws, *self.opened(line[0])]}

    def _gain(self, data, worlds, flaw):
        """What a strategy earns when only this flaw is open. If it still beats the rule with the fix, or a version after
        that, it uses a flaw that is open there too. Then only what the fix took from it for good counts."""
        left = max((self._earns(data, worlds, later) for later in self._line(flaw[0])[1:]), default=0)
        return self._earns(data, worlds, self._open(flaw)) - (left - 1 if left >= MIN_GAIN else 0)

    def _first(self, data, worlds, gains):
        """The flaws this claim is the first to show. A paid strategy just below the line can clear it on
        another block, and its copy then does too. So a claim must also beat every holder on its own worlds."""
        holders = {json.dumps(claim["strategy"]) for claim in self.held.values()}
        taken = self.held.keys() | self.paid.keys()

        def first(earns, gain):
            return gain >= MIN_GAIN and all(earns(holder) < gain for holder in holders)

        if any(flaw in taken or gain >= MIN_GAIN for flaw, gain in gains.items()):
            return [flaw for flaw, gain in gains.items()
                    if flaw not in taken and first(lambda holder, flaw=flaw: self._gain(holder, worlds, flaw), gain)]
        latest = next(iter(gains))[0]
        most = max((flaw for flaw in gains if flaw[0] == latest), key=gains.get)
        return [most] if first(lambda holder: self._earns(holder, worlds, latest), self._earns(data, worlds, latest)) else []

    def closes(self, data, rule, round_id, block_hash):
        """Does this pack know a fix for what a file does to a rule?"""
        if rule not in self.target.RULES:
            return False
        # Without worlds for all versions, those that it does build have to do. Whoever read this pack read its fix.
        worlds = self.find_worlds(rule, round_id, block_hash) or (round_id, block_hash)
        beaten = self._beaten(data, worlds, dict.fromkeys([*self._versions(rule), *self._line(rule)]))
        return bool(beaten) and all(map(self.target.RULES.get, beaten))

    def _in_time(self, claim, data, gains):
        """Without the flaws that a pack closes whose hash was on chain before this claim. Nothing is left if such a
        pack closes what the whole file does. Otherwise what is left has to be enough by itself."""
        earlier = [pack for block, pack, _ in self.named if block < claim["block"]]
        if any(self.sight(pack).closes(data, claim["pack"], claim["round_id"], claim["block_hash"]) for pack in earlier):
            return {}
        late = set().union(*map(self.closed_by, earlier)) & gains.keys()
        return {flaw: gain for flaw, gain in gains.items() if flaw not in late and gain >= MIN_GAIN} if late else gains

    def _earns(self, data, worlds, rule):
        """0 if this version of the rule, or an updated pack, does not take the file."""
        return attempt(lambda: self.lower_bound(data, worlds, rule), lambda: self.target.Runner(*worlds, rule)) or 0.0

    def _look_again(self, claim):
        """What this pack sees in an old claim: (all its gains, those that no earlier pack closes), or None."""
        data = claim.get("unread") or json.dumps(claim["strategy"])
        claim["judged_with"], claim["waits"] = self.knowledge, not claim["awards"] and self.waits(claim)
        worlds = self.find_worlds(claim["pack"], claim["round_id"], claim["block_hash"])
        if worlds is None:
            return None  # This pack cannot judge it. It keeps what it had, and `check_pack --ledger` says to refuse the pack.

        def reread():
            strategy = asdict(self.target.Strategy.parse(data.encode())) if "unread" in claim else claim["strategy"]
            self.lower_bound(json.dumps(strategy), worlds, claim["pack"])
            return strategy

        strategy = attempt(reread, lambda: self.target.Runner(*worlds, claim["pack"]))
        if strategy is None:
            return None  # Not readable now. It keeps what it had, and stops nobody.
        claim["strategy"], data = strategy, json.dumps(strategy)
        claim.pop("unread", None)
        gains = self.gains(data, worlds, claim["pack"])
        return gains, gains if claim["waits"] else self._in_time(claim, data, gains)

    def _keep_paid(self, claims, looks):
        """{flaw: the claim that was paid for it}. An award does not say which flaw of a new pack it was for, but the pack
        that judged it does: one that it closes, or one that it left open if the award names no fix. Among those, each
        award keeps one that its claim shows. They are matched so that as many awards as possible have one, and a claim
        keeps those that no earlier claim shows, if it can. Then the rest keep one that their claim earns less from now:
        it was enough when it was paid. What a refused pack paid for is not kept."""
        kept, slots, first, owner = {}, [], {}, {}
        packs = {pack_sha256: pack for _, pack, pack_sha256 in self.named}
        for claim, look in zip(claims, looks):
            if not look:
                if claim["awards"]:
                    kept.update(dict.fromkeys(map(tuple, claim["holds"]), claim))
                continue
            gains, timely = look
            for flaw, gain in gains.items():
                if gain >= MIN_GAIN and flaw in timely and not claim["waits"]:
                    first.setdefault(flaw, claim)
            paid = {}  # each listing pays for the same flaws, so the longest of these lists has them all
            for award in claim["awards"]:
                if award["judge"] not in self.refused:
                    paid.setdefault(award["listing"], []).append(award)
            for award in max(paid.values(), key=len, default=()):
                closed = self.closed_by(packs[award["judge"]]) if award["judge"] in packs else None
                could = [flaw for flaw in gains if closed is None or (flaw in closed) != (award["flaw"] == UNKNOWN)]
                slots.append((claim, gains, timely, could))

        def take(slot, enough, seen):
            claim, gains, timely, could = slots[slot]
            for flaw in sorted(could, key=lambda flaw: (gains[flaw] < MIN_GAIN, flaw not in timely, first.get(flaw) is not claim, -gains[flaw])):
                if gains[flaw] >= enough and flaw not in seen and flaw not in kept:
                    seen.add(flaw)
                    if flaw not in owner or take(owner[flaw], enough, seen):
                        owner[flaw] = slot
                        return True
            return False

        for slot in [slot for slot in range(len(slots)) if not take(slot, MIN_GAIN, set())]:
            take(slot, 0, set())
        return kept | {flaw: slots[slot][0] for flaw, slot in owner.items()}

    def _judge_again(self, claim, gains, timely):
        data, worlds = json.dumps(claim["strategy"]), self.find_worlds(claim["pack"], claim["round_id"], claim["block_hash"])
        kept = [flaw for flaw in gains if self.paid.get(flaw) is claim]
        settled = claim["awards"] and not timely  # One payment settles one flaw, and there is nothing else to pay.
        if settled:
            timely = gains
        new = self._first(data, worlds, timely) if timely and not claim["waits"] else []
        claim["holds"] = (kept + new)[:max(1, len(kept)) if settled else None]
        claim["shows"] = [flaw for flaw, gain in timely.items() if gain >= MIN_GAIN] or claim["holds"]
        if claim["awards"] and not claim["shows"] and (any(award["judge"] not in self.refused for award in claim["awards"])
                                                       or self._earns(data, worlds, claim["pack"]) >= MIN_GAIN):
            # Paid before, and no single flaw explains it now: the fix was not known, or this pack measures a little
            # less. One payment settles one flaw. If only refused packs paid for it, it has to beat the rule by itself.
            claim["holds"] = [max(gains, key=gains.get)]

    def _record(self, claim):
        self.claims.append(claim)
        for flaw in claim["holds"]:
            self.held.setdefault(tuple(flaw), claim)

    def _find_worlds(self, rule, round_id, block_hash):
        """(round, hash) of the worlds in which claims on this rule from this round are judged.

        If the pack fails to build those of the block hash, for any version that ends in the same fix, no miner is to
        blame. Then the hash of that hash has to do, and so on, for everybody and at any later time. None if all fail.
        """
        ends = {self._line(old)[-1] for old in self._history(rule)}
        family = [old for old in self.target.RULES if self._line(old)[-1] in ends]
        versions = sorted({*family, *(self._open(flaw) for old in family for flaw in self._flaws(old))})
        for _ in range(TRIES):
            worlds = round_id, block_hash
            if all(attempt(lambda: self.runner(*worlds, version), lambda: self.target.Runner(*worlds, version)) for version in versions):
                return worlds
            block_hash = sha256(block_hash.encode()).hexdigest()
        return None

    def keep_unread(self, entry, data, what):
        """Give a move the pack cannot judge its place in the order. One per hotkey, so places cost registrations."""
        if any("unread" in claim and claim["hotkey"] == entry["hotkey"] for claim in self.claims):
            return "rejected", "this hotkey already has a file the pack cannot read"
        entry.update(judged_with=self.knowledge, unread=data.decode("utf-8"), shows=[], holds=[])
        self._record(entry)
        return "unread", f"the pack cannot {what} yet, kept until the pack changes"

    def claim(self, entry):
        """Judge a new claim and record it if it holds a flaw or has to wait. Returns (decision, reason)."""
        data, worlds = json.dumps(entry["strategy"]), self.find_worlds(entry["pack"], entry["round_id"], entry["block_hash"])
        gains = self._in_time(entry, data, self.gains(data, worlds, entry["pack"]))
        if not gains:
            entry.update(shows=[], holds=[])
            return "rejected", "its fix was on chain before this commitment"
        holds = self._first(data, worlds, gains)
        shows = [flaw for flaw, gain in gains.items() if gain >= MIN_GAIN] or holds
        entry.update(judged_with=self.knowledge, shows=shows, holds=holds, waits=self.waits(entry))
        if holds and entry["waits"]:
            if any(claim.get("waits") and (claim["hotkey"], claim["pack"]) == (entry["hotkey"], entry["pack"]) for claim in self.claims):
                return "rejected", "this hotkey already has a claim on this version that waits"
            entry["holds"] = []
            self._record(entry)
            return "pending", "recorded, waits for the pack that was named before it"
        if holds:
            self._record(entry)
            return "accepted", "first verified finding"
        if not shows:
            return "rejected", "no single flaw earns this alone, and one of them is paid already"
        if unknown := next((flaw for flaw in shows if flaw[1] == UNKNOWN), None):
            if any(claim["hotkey"] == entry["hotkey"] and unknown in map(tuple, claim["shows"]) for claim in self.claims):
                return "rejected", "this hotkey already has a claim on this version"
            self._record(entry)
            return "pending", "recorded, waits for the fix"
        if any(self.held[flaw]["round_id"] == entry["round_id"] for flaw in shows if flaw in self.held):
            return "duplicate", "same finding, committed earlier this round"
        return "rejected", "already in the ledger"


def _save(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    for wait in (0.1, 0.5, 2, None):
        try:
            return temporary.replace(path)
        except PermissionError:  # on Windows, while another program has the old file open
            if wait is None:
                raise
            time.sleep(wait)


def knowledge(target, pack_sha256, earlier=()):
    """What decides whether old claims need a new look: the pack, the fixes it names, and the hashes of the packs that
    have a say with it. One of those may be refused later."""
    return sha256(repr((pack_sha256, target.RULES, getattr(target, "FLAWS", {}), *earlier)).encode()).hexdigest()


def closed_by(target, older):
    """The flaws of a pack that an older one closes too.

    Names differ from pack to pack, so the examples decide. For each flaw there is one that shows it and nothing else,
    or `check_pack` refuses the pack. The older pack closes that flaw if it knows a fix for what the example does.
    """
    if older is target:
        return {(rule, name) for rule, fix in target.RULES.items() if fix for name in flaws_of(target, rule)}
    start, closed = ("check", "check-block-0"), set()  # any fixed worlds do, and `check_pack` has tried these
    now, then = Attribution(target), Attribution(older)
    for rule, examples in getattr(target, "EXAMPLES", {}).items():
        for data in (json.dumps(asdict(strategy)) for strategy in examples):
            if any(then.closes(data, name, *start) for name in covered_by(target, rule)):  # it may not know the newer names
                worlds = now.find_worlds(rule, *start) or start
                closed.update(flaw for flaw, gain in now.gains(data, worlds, rule).items() if gain >= MIN_GAIN)
    return closed


def covered_by(target, rule):
    """The rules whose listing pays for `rule`: itself, and every earlier version that its fixes lead to it."""
    rules = {rule}
    while more := {name for name, fix in target.RULES.items() if fix in rules} - rules:
        rules |= more
    return rules


def open_listing(chain, lister, rule, tao, alpha):
    """What a team does: burn for its rule, and name the pack that validators should hold."""
    chain.burn(lister, rule, pack_hash(rule), tao, alpha)


def read_ledger(chain):
    path = chain.root / "ledger.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def owed(chain, ledger=None):
    """Debts at the block the chain object is pinned to, oldest first."""
    ledger = read_ledger(chain) if ledger is None else ledger
    return debts(ledger, [(block, paid) for block, paid in chain.payouts if block <= chain.block])


def next_weights(chain, unpaid):
    """The oldest debts take the slot, the rest is burned. A hotkey without a UID waits for its turn."""
    uids = chain.uids
    return weights([debt for debt in unpaid if uids.get(debt[0]) is not None], chain.slot)[0]


def pay(chain):
    """One tempo without a round. A row stays on chain until it is replaced, so this has to run every tempo."""
    row = next_weights(chain, owed(chain))
    chain.set_weights(1, row)
    return row


class Round:
    """One logical block per commit, followed by a block opening reveals. Without slots it only settles old claims."""

    def __init__(self, chain: Chain, round_id: str, pack: str, slots: int):
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", round_id) or slots < 0:
            raise ValueError("invalid round ID or slot count")
        self.chain = chain
        self.round_id = round_id
        self.pack = pack
        self.directory = chain.root / round_id
        if self.directory.exists():
            raise FileExistsError(f"round already exists: {round_id}")
        chain.commitments.clear()
        self.deadline = chain.block + slots
        self.reveals = {}
        self.phase = "commit"
        if not slots:
            chain.advance()
            self.phase = "reveal"

    def commit(self, key, digest):
        if self.phase != "commit":
            raise ValueError("commit window closed")
        self.chain.commit(key, digest)
        if self.chain.block == self.deadline:
            self.chain.advance()
            self.phase = "reveal"

    def reveal(self, key, salt, data):
        if self.phase != "reveal" or key not in self.chain.commitments or key in self.reveals:
            raise ValueError("unexpected reveal")
        # Checked here so that junk sent in someone's name cannot use up their reveal.
        if len(data) > MAX_FILE or commitment(key, salt, data) != self.chain.commitments[key][1]:
            raise ValueError("reveal does not match the commitment")
        self.reveals[key] = data

    def version(self):
        """The pack that judges this round, and its hash."""
        return _here()["PACKS"].get(self.pack), pack_hash(self.pack)

    def burns(self):
        """The burns that count in this round."""
        return self.chain.burns

    def rule_of(self, key):
        """The rule that a hotkey's file is for."""
        return self.pack

    def named(self, target, pack_sha256):
        """[(the block in which a listing first named it, pack, its hash)] for every pack that counts or has counted."""
        return [(burn.block, target, pack_sha256) for burn in self.burns() if burn.pack_sha256 == pack_sha256][:1]

    def knows(self, target, pack_sha256):
        """What this round judges with. A claim that was judged with something else gets a new look."""
        return knowledge(target, pack_sha256)

    def refused(self):
        """The hashes of the packs that validators have refused by now. What they paid for may be nothing."""
        return ()

    def waits(self, claim):
        """Is this claim behind the naming of a pack that does not count yet?"""
        return False

    @property
    def award_block(self):
        """The date of this round's awards. The oldest debt is paid first."""
        return self.chain.block

    def unpaid(self, ledger):
        """The debts that the report shows and its row pays."""
        return owed(self.chain, ledger)

    def finish(self, on_report=None, submit=True):
        """Judge the round. A validator that catches up on old rounds passes submit=False."""
        if self.phase != "reveal":
            raise ValueError("round is not in reveal phase")
        chain = self.chain
        target, pack_sha256 = self.version()
        if target is None:
            raise ValueError("unknown target pack")
        ledger = read_ledger(chain)
        budget, uids = Budget(self.burns(), ledger, chain.floor), chain.uids
        flaws = Attribution(target, ledger, self.knows(target, pack_sha256), self.named(target, pack_sha256), self.waits, self.refused())

        # Older claims first, so that nobody can be paid now for a flaw that an earlier claim showed.
        budget.at(min((block for block, _ in chain.commitments.values()), default=chain.block))
        settled = [{"hotkey": claim["hotkey"], "round_id": claim["round_id"],
                    "paid_for": [name for _, name in claim["holds"]], "awards": awards}
                   for claim in flaws.claims if (awards := budget.settle(claim, pack_sha256, self.award_block))]
        findings = []

        def order(item):
            # Within one block a later hash decides, so nobody can prepare a key or digest that goes first.
            return item[1][0], sha256((chain.block_hash + item[0]).encode()).digest()

        for key, (block, digest) in sorted(chain.commitments.items(), key=order):
            rule = self.rule_of(key)
            row = {"hotkey": key, "uid": uids[key], "block": block, "rule": rule, "awards": [],
                   "commitment": digest, "decision": "rejected",
                   "per_world_g": [], "median": None, "lower_bound": None}
            findings.append(row)
            data = self.reveals.get(key)
            if data is None:
                row["reason"] = "no valid reveal"
                continue
            # Counted at the commit block. Without money nothing is replayed, and nothing is recorded
            # either, so the finding can still be paid once somebody lists the rule.
            funded = budget.funded(covered_by(target, rule), pack_sha256, block)
            if not funded:
                row["reason"] = "no funded listing for this rule and pack when it was committed"
                continue
            entry = {"round_id": self.round_id, "block_hash": chain.block_hash, "pack": rule,
                     "listings": [listing.id for listing in funded], "awards": []}

            worlds = flaws.find_worlds(rule, self.round_id, chain.block_hash)

            def honest(rule=rule, worlds=worlds):
                return target.Runner(*worlds, rule)

            strategy = attempt(lambda data=data: target.Strategy.parse(data), honest) if worlds else None
            if strategy is None:
                row["reason"] = "invalid strategy"
                if is_move(data):
                    entry = {**row, **entry}
                    row["decision"], row["reason"] = flaws.keep_unread(entry, data, "read this move" if worlds else "build any worlds")
                    entry.update(decision=row["decision"], reason=row["reason"])
                    if row["decision"] == "unread":
                        row["unread"] = entry["unread"]
                        ledger.append(entry)
                continue
            result = attempt(lambda rule=rule, strategy=strategy, worlds=worlds: flaws.runner(*worlds, rule).evaluate(strategy), honest)
            if result is None:
                row["reason"] = "invalid strategy"
                continue
            row.update(strategy=asdict(strategy), per_world_g=result.gains,
                       median=result.median, lower_bound=result.lower_bound)
            if result.lower_bound < MIN_GAIN:
                row["reason"] = f"no real gain: lower bound below {MIN_GAIN}"
                continue
            entry = {**row, **entry}
            decision, reason = flaws.claim(entry)
            entry.update(decision=decision, reason=reason)
            if decision in ("accepted", "pending"):
                ledger.append(entry)
            row.update(decision=decision, reason=reason, flaws=[name for _, name in entry["shows"]],
                       paid_for=[name for _, name in entry["holds"]],
                       awards=budget.settle(entry, pack_sha256, self.award_block))

        worlds = flaws.find_worlds(self.pack, self.round_id, chain.block_hash)
        runner = worlds and flaws.runner(*worlds, self.pack)
        rules = covered_by(target, self.pack).union(*(covered_by(target, row["rule"]) for row in findings))
        header = {"round_id": self.round_id, "pack": self.pack, "pack_sha256": pack_sha256,
                  "block": chain.block, "block_hash": chain.block_hash, "seeds": runner.seeds if runner else []}
        twin = runner and runner.twin  # none if the pack builds no worlds at all
        report = {**header, "honest_per_world_g": twin.gains if twin else [],
                  "honest_median": twin and twin.median, "honest_lower_bound": twin and twin.lower_bound,
                  "settled": settled, "findings": findings, "listings": budget.summary(rules, pack_sha256, chain.block)}
        unpaid = self.unpaid(ledger)
        # What no debt claims goes to the subnet owner's UID, which Bittensor burns.
        row = {OWNER: 0.0, **{row["hotkey"]: 0.0 for row in findings}, **next_weights(chain, unpaid)}
        report |= {"owed": unpaid, "slot": chain.slot, "weights": row}
        self.version()  # A pack may read its files until now. If they changed on the way, nothing of this is saved.
        self.directory.mkdir()
        _save(self.directory / "findings.json", report)
        _save(chain.root / "ledger.json", ledger)
        self.phase = "closed"
        if on_report is not None:
            on_report(report)
        if submit:
            chain.set_weights(1, row)
        return report


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path != "/phase":
            self.send_error(404)
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(self.server.audit.phase.encode())

    def do_POST(self):
        try:
            _, action, key = self.path.split("/")
            length = int(self.headers["Content-Length"])
            if not 0 < length <= SALT_BYTES + MAX_FILE:
                raise ValueError("invalid length")
            data = self.rfile.read(length)
            if action == "commit":
                self.server.audit.commit(unquote(key), data.decode("ascii"))
            elif action == "reveal":
                self.server.audit.reveal(unquote(key), data[:SALT_BYTES], data[SALT_BYTES:])
            else:
                raise ValueError("unknown action")
        except (TypeError, ValueError) as error:
            self.send_error(400, str(error))
            return
        self.send_response(200)
        self.end_headers()


def run_round(chain: Chain, round_id: str, pack: str, miners: dict[str, Path], *, on_report=None,
              timeout=30):
    """Start each child after its predecessor commits. Only the validator writes state.

    A miner that commits and never reveals costs itself its reward, not the round.
    """
    audit = Round(chain, round_id, pack, len(miners))
    children = []
    with HTTPServer(("127.0.0.1", 0), _Handler) as server:
        server.audit = audit
        server.timeout = 0.2

        def serve_until(ready):
            deadline = time.monotonic() + timeout
            while not ready():
                if time.monotonic() >= deadline or all(child.poll() is not None for child in children):
                    return ready()
                server.handle_request()
            return True

        try:
            for key, strategy in miners.items():
                children.append(subprocess.Popen([
                    sys.executable, "-m", "loophole.miner", "--port", str(server.server_port),
                    "--hotkey", key, "--strategy", str(strategy),
                ]))
                if not serve_until(lambda: key in chain.commitments):
                    raise TimeoutError(f"{key} did not commit")
            serve_until(lambda: len(audit.reveals) == len(miners))
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                    child.wait()
    return audit.finish(on_report=on_report)
