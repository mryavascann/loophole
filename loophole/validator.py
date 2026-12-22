"""Single-validator local commit/reveal rounds and first-finder accounting."""

from dataclasses import asdict
from functools import cache
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import unquote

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


class Attribution:
    """Decide which flaws a strategy shows, so that each is paid once, to the first who shows it.

    A target lists its known flaws. For each there is a version of the rule in which every
    other known flaw is fixed and only that one is open. A strategy shows a flaw if it still
    earns MIN_GAIN there. So a mix of paid flaws shows nothing new, however it is built, and a
    new flaw stays visible behind a paid one. A gain that survives every fix is one finding of
    its own per rule version, and so is any gain while no fix is known.
    """

    def __init__(self, target, rule, round_id, block_hash, ledger):
        self.target, self.worlds = target, (round_id, block_hash)
        fix = target.RULES[rule]
        # A target that does not separate its flaws has one: whatever its fix closes.
        flaws = getattr(target, "FLAWS", {}).get(rule, {fix: rule}) if fix else {}
        self.known = sorted(flaws)
        self.open = {UNKNOWN: fix or rule, **flaws}
        self.lower_bound = cache(self._lower_bound)
        self.runner = cache(target.Runner)
        self.paid = set()
        self.best = dict.fromkeys(self.open, 0.0)  # most that a paid strategy earns from each flaw
        for entry in ledger:
            data = json.dumps(entry["strategy"])
            self.paid |= self._covers(entry, data)
            self._raise_bar(self._gains(data, self.worlds))

    def _lower_bound(self, data, worlds, rule):
        return self.runner(*worlds, rule).evaluate(self.target.Strategy.parse(data.encode())).lower_bound

    def _gains(self, data, worlds):
        return {flaw: self.lower_bound(data, worlds, rule) for flaw, rule in self.open.items()}

    def _shown(self, gains):
        if gains[UNKNOWN] >= MIN_GAIN:
            return {UNKNOWN}
        return {flaw for flaw, gain in gains.items() if gain >= MIN_GAIN}

    def _covers(self, entry, data):
        """The flaws an earlier payment settled, judged by the fixes known today, on its own worlds."""
        flaws = set(entry["flaws"])
        if entry["known_flaws"] != self.known:
            flaws.discard(UNKNOWN)
            flaws |= self._shown(self._gains(data, (entry["round_id"], entry["block_hash"])))
        # Paid before the fixes were known, and no single flaw explains it: it settles them all.
        return flaws or set(self.known)

    def _raise_bar(self, gains):
        self.best = {flaw: max(best, gains[flaw]) for flaw, best in self.best.items()}

    def claim(self, strategy):
        """Return the flaws a strategy shows and those it is the first to show, which it now holds."""
        gains = self._gains(json.dumps(asdict(strategy)), self.worlds)
        shown = self._shown(gains)
        # A paid strategy just below the line can clear it on today's worlds. Its copy then does too,
        # so a new claim must also earn more from the flaw than every strategy already paid.
        new = {flaw for flaw in shown - self.paid if gains[flaw] > self.best[flaw]}
        if new:
            self.paid |= new
            self._raise_bar(gains)
        return shown, new


def _save(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


class Round:
    """One logical block per commit, followed by a block opening reveals."""

    def __init__(self, chain: Chain, round_id: str, pack: str, slots: int):
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", round_id) or slots < 1:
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

    def finish(self, on_report=None):
        if self.phase != "reveal":
            raise ValueError("round is not in reveal phase")
        chain = self.chain
        target = PACKS.get(self.pack)
        if target is None:
            raise ValueError("unknown target pack")
        pack_sha256 = pack_hash(self.pack)
        runner = target.Runner(self.round_id, chain.block_hash, self.pack)
        ledger_path = chain.root / "ledger.json"
        ledger = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.exists() else []
        flaws = Attribution(target, self.pack, self.round_id, chain.block_hash,
                            [entry for entry in ledger if entry["pack"] == self.pack])
        paid_now = set()
        winners = []
        findings = []
        for key, (block, digest) in sorted(chain.commitments.items(), key=lambda item: item[1][0]):
            row = {"hotkey": key, "uid": chain.uids[key], "block": block,
                   "commitment": digest, "decision": "rejected",
                   "per_world_g": [], "median": None, "lower_bound": None}
            findings.append(row)
            data = self.reveals.get(key)
            if data is None:
                row["reason"] = "no valid reveal"
                continue
            try:
                strategy = target.Strategy.parse(data)
                result = runner.evaluate(strategy)
            except REFUSED:
                # One bad file must never stop the round for everybody else.
                row["reason"] = "invalid strategy"
                continue
            row.update(strategy=asdict(strategy), per_world_g=result.gains,
                       median=result.median, lower_bound=result.lower_bound)
            if result.lower_bound < MIN_GAIN:
                row["reason"] = f"no real gain: lower bound below {MIN_GAIN}"
                continue
            shown, new = flaws.claim(strategy)
            row.update(flaws=sorted(shown), known_flaws=flaws.known, paid_for=sorted(new))
            if new:
                row.update(decision="accepted", reason="first verified finding")
                paid_now |= new
                winners.append(row)
            elif not shown:
                row["reason"] = "no single flaw earns this alone, send each one separately"
            elif shown & paid_now:
                row.update(decision="duplicate", reason="same finding, committed earlier this round")
            else:
                row["reason"] = "already in the ledger"

        # Every flaw is worth the same share, so splitting or merging strategies changes nothing.
        weights = {row["hotkey"]: len(row.get("paid_for", ())) / max(1, len(paid_now)) for row in findings}
        # No finding: the round's miner share goes to the subnet owner's UID, which
        # Bittensor burns. Nobody is paid for an empty round.
        weights = {OWNER: 0.0 if winners else 1.0, **weights}
        header = {"round_id": self.round_id, "pack": self.pack, "pack_sha256": pack_sha256,
                  "block": chain.block, "block_hash": chain.block_hash, "seeds": runner.seeds}
        report = {**header, "honest_per_world_g": runner.twin.gains,
                  "honest_median": runner.twin.median, "honest_lower_bound": runner.twin.lower_bound,
                  "findings": findings, "weights": weights}
        self.directory.mkdir()
        _save(self.directory / "findings.json", report)
        ledger.extend({"round_id": self.round_id, "block_hash": chain.block_hash, "pack": self.pack, **row}
                      for row in winners)
        _save(ledger_path, ledger)
        self.phase = "closed"
        if on_report is not None:
            on_report(report)
        chain.set_weights(1, weights)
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
