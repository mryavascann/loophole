"""Commit and reveal rounds, first-finder accounting, and paying finders from listings."""

from dataclasses import asdict
from functools import cache, lru_cache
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
from .packs import MAX_FILE, MIN_GAIN, REFUSED, UNKNOWN, find, fingerprint, index, load


PACKS = index(map(load, find()))
# Taken when the packs are loaded, so it names the code this process runs.
FINGERPRINTS = {rule: fingerprint(Path(pack.__file__).parent) for rule, pack in PACKS.items()}


def pack_hash(rule):
    """The hash every validator of a round should share. Refuses files that changed under a running process."""
    known = FINGERPRINTS.get(rule)
    if known and fingerprint(Path(PACKS[rule].__file__).parent) != known:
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
    When the pack changes, all recorded claims are judged again, in order, on their own worlds.

    A pack that holds a fix also shows everybody how to use the flaw. So a flaw is paid only to a claim that was
    committed before the first pack that closes it was named on chain: `closed` has that block for each flaw. A claim
    that came after the naming of a pack that does not count yet `waits` for it, because that pack may close its flaw.

    A move the pack cannot read is recorded too, as the text the miner sent. The team learns from it
    what its pack leaves out. Once a pack reads the move, it is judged like every other claim.
    """

    def __init__(self, target, worlds, ledger, knowledge, closed, waits):
        self.target, self.worlds, self.knowledge, self.closed, self.waits = target, worlds, knowledge, closed, waits
        self.lower_bound = cache(self._lower_bound)
        self.runner = cache(target.Runner)
        self.held = {}      # flaw -> the claim that holds it
        self.claims = []
        for claim in (entry for entry in ledger if entry["pack"] in target.RULES):
            if claim["judged_with"] != knowledge or claim.get("waits") and not waits(claim):
                self._judge_again(claim)
            self._record(claim)

    def _lower_bound(self, data, worlds, rule):
        return self.runner(*worlds, rule).evaluate(self.target.Strategy.parse(data.encode())).lower_bound

    def _open(self, flaw):
        """The version of the rule in which only this flaw is open."""
        rule, name = flaw
        fix = self.target.RULES[rule]
        # A target that does not separate its flaws has one: whatever its fix closes.
        return getattr(self.target, "FLAWS", {}).get(rule, {fix: rule})[name] if fix else rule

    def latest(self, data, worlds, rule):
        """The latest version of a rule that a strategy still beats, or None."""
        line = [rule]
        while fix := self.target.RULES[line[-1]]:
            line.append(fix)
        return next((later for later in reversed(line) if self._earns(data, worlds, later) >= MIN_GAIN), None)

    def gains(self, data, worlds, rule):
        """What a strategy earns from each flaw of the latest version it still beats."""
        rule = self.latest(data, worlds, rule) or rule
        fix = self.target.RULES[rule]
        names = getattr(self.target, "FLAWS", {}).get(rule, {fix: rule}) if fix else {UNKNOWN: rule}
        return {(rule, name): self._earns(data, worlds, self._open((rule, name))) for name in sorted(names)}

    def _first(self, data, worlds, gains):
        """The flaws this claim is the first to show. A paid strategy just below the line can clear it on
        another block, and its copy then does too. So a claim must also beat every holder on its own worlds."""
        holders = {json.dumps(claim["strategy"]) for claim in self.held.values()}

        def first(rule, gain):
            return gain >= MIN_GAIN and all(self._earns(holder, worlds, rule) < gain for holder in holders)

        if any(flaw in self.held or gain >= MIN_GAIN for flaw, gain in gains.items()):
            return [flaw for flaw, gain in gains.items() if flaw not in self.held and first(self._open(flaw), gain)]
        rule, _ = most = max(gains, key=gains.get)
        return [most] if first(rule, self._earns(data, worlds, rule)) else []

    def _in_time(self, claim, gains):
        """Without the flaws whose fix was on chain before this claim. What is left has to be enough by itself."""
        late = {flaw for flaw in gains if claim["block"] > self.closed.get(flaw, inf)}
        return {flaw: gain for flaw, gain in gains.items() if flaw not in late and gain >= MIN_GAIN} if late else gains

    def _earns(self, data, worlds, rule):
        """0 if this version of the rule, or an updated pack, does not take the file."""
        return attempt(lambda: self.lower_bound(data, worlds, rule), lambda: self.target.Runner(*worlds, rule)) or 0.0

    def _judge_again(self, claim):
        data, worlds = claim.get("unread") or json.dumps(claim["strategy"]), (claim["round_id"], claim["block_hash"])
        claim["judged_with"], claim["waits"] = self.knowledge, not claim["awards"] and self.waits(claim)

        def reread():
            strategy = asdict(self.target.Strategy.parse(data.encode())) if "unread" in claim else claim["strategy"]
            self.lower_bound(json.dumps(strategy), worlds, claim["pack"])
            return strategy

        strategy = attempt(reread, lambda: self.target.Runner(*worlds, claim["pack"]))
        if strategy is None:
            return  # Not readable now. It keeps what it had, and stops nobody.
        claim["strategy"], data = strategy, json.dumps(strategy)
        gains = self.gains(data, worlds, claim["pack"])
        if not claim["awards"] and not claim["waits"]:
            gains = self._in_time(claim, gains)
        claim["holds"] = self._first(data, worlds, gains) if gains and not claim["waits"] else []
        claim["shows"] = [flaw for flaw, gain in gains.items() if gain >= MIN_GAIN] or claim["holds"]
        claim.pop("unread", None)
        if claim["awards"] and not claim["shows"]:
            # Paid before the fix was known, and no single flaw explains it. One payment settles one flaw.
            claim["holds"] = [max(gains, key=gains.get)]

    def _record(self, claim):
        self.claims.append(claim)
        for flaw in claim["holds"]:
            self.held.setdefault(tuple(flaw), claim)

    def keep_unread(self, entry, data):
        """Give a move the pack cannot read its place in the order. One per hotkey, so places cost registrations."""
        if any("unread" in claim and claim["hotkey"] == entry["hotkey"] for claim in self.claims):
            return "rejected", "this hotkey already has a file the pack cannot read"
        entry.update(judged_with=self.knowledge, unread=data.decode("utf-8"), shows=[], holds=[])
        self._record(entry)
        return "unread", "the pack cannot read this move yet, kept until the pack changes"

    def claim(self, entry):
        """Judge a new claim and record it if it holds a flaw or has to wait. Returns (decision, reason)."""
        data = json.dumps(entry["strategy"])
        gains = self._in_time(entry, self.gains(data, self.worlds, entry["pack"]))
        if not gains:
            entry.update(shows=[], holds=[])
            return "rejected", "its fix was on chain before this commitment"
        holds = self._first(data, self.worlds, gains)
        shows = [flaw for flaw, gain in gains.items() if gain >= MIN_GAIN] or holds
        entry.update(judged_with=self.knowledge, shows=shows, holds=holds, waits=self.waits(entry))
        if holds and entry["waits"]:
            entry["holds"] = []
            self._record(entry)
            return "pending", "recorded, waits for the pack that was named before it"
        if holds:
            self._record(entry)
            return "accepted", "first verified finding"
        if not shows:
            return "rejected", "no single flaw earns this alone, and one of them is paid already"
        if shows[0][1] == UNKNOWN:
            if any(claim["hotkey"] == entry["hotkey"] and tuple(shows[0]) in map(tuple, claim["shows"])
                   for claim in self.claims):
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


def knowledge(target, pack_sha256):
    """What decides whether old claims need a new look: the pack, and the fixes it names."""
    return sha256(repr((pack_sha256, target.RULES, getattr(target, "FLAWS", {}))).encode()).hexdigest()


@lru_cache(maxsize=64)
def closed_by(target, older):
    """The flaws of a pack that an older one closes too.

    Names differ from pack to pack, so the examples decide. For each flaw there is one that shows it and nothing else,
    or `check_pack` refuses the pack. The older pack closes that flaw if it knows a fix for what the example does.
    """
    if older is target:
        return {(rule, name) for rule, fix in target.RULES.items() if fix
                for name in getattr(target, "FLAWS", {}).get(rule, [fix])}
    worlds, closed = ("check", "check-block-0"), set()  # any fixed worlds do, and `check_pack` has tried these
    now, then = (Attribution(pack, worlds, [], "", {}, None) for pack in (target, older))
    for rule, examples in getattr(target, "EXAMPLES", {}).items():
        for data in (json.dumps(asdict(strategy)) for strategy in examples if rule in older.RULES):
            shown = [flaw for flaw, gain in now.gains(data, worlds, rule).items() if gain >= MIN_GAIN]
            if len(shown) == 1 and older.RULES.get(then.latest(data, worlds, rule)):
                closed.add(shown[0])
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
        return PACKS.get(self.pack), pack_hash(self.pack)

    def burns(self):
        """The burns that count in this round."""
        return self.chain.burns

    def rule_of(self, key):
        """The rule that a hotkey's file is for."""
        return self.pack

    def closed(self, target, pack_sha256):
        """{flaw: the block in which a pack that closes it was named}"""
        first = min((burn.block for burn in self.burns() if burn.pack_sha256 == pack_sha256), default=inf)
        return dict.fromkeys(closed_by(target, target), first)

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
        runners = cache(lambda rule: target.Runner(self.round_id, chain.block_hash, rule))
        ledger = read_ledger(chain)
        budget, uids = Budget(self.burns(), ledger, chain.floor), chain.uids
        flaws = Attribution(target, (self.round_id, chain.block_hash), ledger, knowledge(target, pack_sha256),
                            self.closed(target, pack_sha256), self.waits)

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

            def honest(rule=rule):
                return target.Runner(self.round_id, chain.block_hash, rule)

            strategy = attempt(lambda data=data: target.Strategy.parse(data), honest)
            if strategy is None:
                row["reason"] = "invalid strategy"
                if is_move(data):
                    entry = {**row, **entry}
                    row["decision"], row["reason"] = flaws.keep_unread(entry, data)
                    entry.update(decision=row["decision"], reason=row["reason"])
                    if row["decision"] == "unread":
                        row["unread"] = entry["unread"]
                        ledger.append(entry)
                continue
            result = attempt(lambda rule=rule, strategy=strategy: runners(rule).evaluate(strategy), honest)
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

        runner = runners(self.pack)
        rules = covered_by(target, self.pack).union(*(covered_by(target, row["rule"]) for row in findings))
        header = {"round_id": self.round_id, "pack": self.pack, "pack_sha256": pack_sha256,
                  "block": chain.block, "block_hash": chain.block_hash, "seeds": runner.seeds}
        report = {**header, "honest_per_world_g": runner.twin.gains,
                  "honest_median": runner.twin.median, "honest_lower_bound": runner.twin.lower_bound,
                  "settled": settled, "findings": findings, "listings": budget.summary(rules, pack_sha256, chain.block)}
        unpaid = self.unpaid(ledger)
        # What no debt claims goes to the subnet owner's UID, which Bittensor burns.
        row = {OWNER: 0.0, **{row["hotkey"]: 0.0 for row in findings}, **next_weights(chain, unpaid)}
        report |= {"owed": unpaid, "slot": chain.slot, "weights": row}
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
