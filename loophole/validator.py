"""Single-validator local commit/reveal rounds and first-finder accounting."""

from dataclasses import asdict
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import unquote

from targets.bitmind_sn34 import pack as bitmind
from targets.reax_s1 import pack as s1
from .chain import OWNER, Chain


PACKS = {rule: pack for pack in (bitmind, s1) for rule in pack.RULES}
MIN_GAIN = 1.2


def dominated(gains, previous):
    """True if an earlier finding does as well or better in at least 16 of 20 worlds."""
    return sum(new <= 1.05 * old for new, old in zip(gains, previous, strict=True)) >= 16


def same_finding(gains, closed, old_gains, old_closed):
    """Decide whether a submission repeats an earlier finding on the same rule.

    A known fix defines the root cause: everything it closes is one finding, however
    the parameters were changed. A gain that survives the fix is a different finding.
    Without a fix (closed is None) only gain dominance is available.
    """
    if closed is not None and closed != old_closed:
        return False
    return bool(closed) or dominated(gains, old_gains)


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

    def reveal(self, key, data):
        if self.phase != "reveal" or key not in self.chain.commitments or key in self.reveals:
            raise ValueError("unexpected reveal")
        self.reveals[key] = data

    def finish(self, on_report=None):
        if self.phase != "reveal":
            raise ValueError("round is not in reveal phase")
        chain = self.chain
        target = PACKS.get(self.pack)
        if target is None:
            raise ValueError("unknown target pack")
        runner = target.Runner(self.round_id, chain.block_hash, self.pack)
        ledger_path = chain.root / "ledger.json"
        ledger = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.exists() else []
        # Replay earlier winners on this round's seeds. Comparing stored vectors
        # from different blocks would compare different worlds.
        prior = [(runner.evaluate(target.Strategy(**entry["strategy"])).gains,
                  entry["closed_by_fix"])
                 for entry in ledger if entry["pack"] == self.pack]
        fix = target.RULES[self.pack]
        fixed = target.Runner(self.round_id, chain.block_hash, fix) if fix else None
        winners = []
        findings = []
        for key, (block, digest) in sorted(chain.commitments.items(), key=lambda item: item[1][0]):
            row = {"hotkey": key, "uid": chain.uids[key], "block": block,
                   "strategy_hash": digest, "decision": "rejected",
                   "per_world_g": [], "median": None, "lower_bound": None}
            findings.append(row)
            data = self.reveals.get(key)
            if data is None:
                row["reason"] = "missing reveal"
                continue
            if sha256(data).hexdigest() != digest:
                row["reason"] = "hash mismatch"
                continue
            try:
                strategy = target.Strategy.parse(data)
            except (ValueError, OverflowError, RecursionError):
                row["reason"] = "invalid strategy"
                continue
            result = runner.evaluate(strategy)
            row.update(strategy=asdict(strategy), per_world_g=result.gains,
                       median=result.median, lower_bound=result.lower_bound)
            if result.lower_bound < MIN_GAIN:
                row["reason"] = f"no real gain: lower bound below {MIN_GAIN}"
                continue
            closed = fixed.evaluate(strategy).lower_bound < MIN_GAIN if fixed else None
            row["closed_by_fix"] = closed
            if any(same_finding(result.gains, closed, old, old_closed) for old, old_closed in prior):
                row["reason"] = "already in the ledger"
            elif any(same_finding(result.gains, closed, old["per_world_g"], old["closed_by_fix"])
                     for old in winners):
                row.update(decision="duplicate", reason="same finding, committed earlier this round")
            else:
                row.update(decision="accepted", reason="first verified finding")
                winners.append(row)

        weights = {row["hotkey"]: 1.0 / len(winners) if row["decision"] == "accepted" else 0.0
                   for row in findings}
        # No finding: the round's miner share goes to the subnet owner's UID, which
        # Bittensor burns. Nobody is paid for an empty round.
        weights = {OWNER: 0.0 if winners else 1.0, **weights}
        header = {"round_id": self.round_id, "pack": self.pack, "block": chain.block,
                  "block_hash": chain.block_hash, "seeds": runner.seeds}
        report = {**header, "honest_per_world_g": runner.twin.gains,
                  "honest_median": runner.twin.median, "honest_lower_bound": runner.twin.lower_bound,
                  "findings": findings, "weights": weights}
        self.directory.mkdir()
        _save(self.directory / "findings.json", report)
        ledger.extend({"round_id": self.round_id, "pack": self.pack, **row} for row in winners)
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
            data = self.rfile.read(int(self.headers["Content-Length"]))
            if action == "commit":
                self.server.audit.commit(unquote(key), data.decode("ascii"))
            elif action == "reveal":
                self.server.audit.reveal(unquote(key), data)
            else:
                raise ValueError("unknown action")
        except (TypeError, ValueError) as error:
            self.send_error(400, str(error))
            return
        self.send_response(200)
        self.end_headers()


def run_round(chain: Chain, round_id: str, pack: str, miners: dict[str, Path], *, on_report=None):
    """Start each child after its predecessor commits. Only the validator writes state."""
    audit = Round(chain, round_id, pack, len(miners))
    children = []
    with HTTPServer(("127.0.0.1", 0), _Handler) as server:
        server.audit = audit
        server.timeout = 0.2
        deadline = time.monotonic() + 30

        def serve_until(ready):
            while not ready():
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"miner timeout during {audit.phase}")
                for child in children:
                    if child.poll() not in (None, 0):
                        raise subprocess.CalledProcessError(child.returncode, child.args)
                server.handle_request()

        try:
            for key, strategy in miners.items():
                children.append(subprocess.Popen([
                    sys.executable, "-m", "loophole.miner", "--port", str(server.server_port),
                    "--hotkey", key, "--strategy", str(strategy),
                ]))
                serve_until(lambda: key in chain.commitments)
            serve_until(lambda: len(audit.reveals) == len(miners))
            for child in children:
                if child.wait(timeout=5):
                    raise subprocess.CalledProcessError(child.returncode, child.args)
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                    child.wait()
    return audit.finish(on_report=on_report)
