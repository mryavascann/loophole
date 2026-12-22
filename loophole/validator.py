"""Single-validator local commit/reveal rounds and first-finder accounting."""

from dataclasses import asdict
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
from targets.taoshi_sn8 import pack as taoshi
from .chain import OWNER, SALT_BYTES, Chain, commitment


PACKS = {rule: pack for pack in (bitmind, s1, taoshi) for rule in pack.RULES}
MIN_GAIN = 1.2
MAX_FILE = 4096


def same_finding(closed, old_closed):
    """Decide whether a submission repeats an earlier finding on the same rule version.

    A known fix defines the root cause: everything it closes is one finding, however the
    parameters were changed, and a gain that survives the fix is a different one. While no
    fix is known (None), a rule version pays once. A strategy that really is different will
    still earn on the fixed version, where it competes again.
    """
    return closed == old_closed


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
        runner = target.Runner(self.round_id, chain.block_hash, self.pack)
        ledger_path = chain.root / "ledger.json"
        ledger = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.exists() else []
        fix = target.RULES[self.pack]
        fixed = target.Runner(self.round_id, chain.block_hash, fix) if fix else None

        def closes(strategy):
            return fixed.evaluate(strategy).lower_bound < MIN_GAIN if fixed else None

        # Recomputed every round: a fix may have been registered since the entry was paid.
        prior = [closes(target.Strategy(**entry["strategy"]))
                 for entry in ledger if entry["pack"] == self.pack]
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
            except (ValueError, TypeError, ArithmeticError, RecursionError):
                # One bad file must never stop the round for everybody else.
                row["reason"] = "invalid strategy"
                continue
            row.update(strategy=asdict(strategy), per_world_g=result.gains,
                       median=result.median, lower_bound=result.lower_bound)
            if result.lower_bound < MIN_GAIN:
                row["reason"] = f"no real gain: lower bound below {MIN_GAIN}"
                continue
            closed = closes(strategy)
            row["closed_by_fix"] = closed
            if any(same_finding(closed, old) for old in prior):
                row["reason"] = "already in the ledger"
            elif any(same_finding(closed, old["closed_by_fix"]) for old in winners):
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
