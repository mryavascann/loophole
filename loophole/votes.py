"""Validators decide together which packs count. What they decided is on chain, and everybody counts it the same way.

`accepted.json` is a log. A row accepts a pack or refuses one, and no row ever changes. Each row has a hash that covers
all rows before it. A validator votes by storing the hashes of the latest rows it approves under its hotkey. A row
counts from the first cycle before which validators with more than half of the stake name its hash, and it stays.

The count uses nothing but the chain, so a validator with an old file finds the same hashes as one with a new file.
The file only says what a hash stands for. Whoever does not have a row that the others approved stops, and updates.
"""

from collections import Counter
from hashlib import sha256
import json
from math import inf
from pathlib import Path

from .chain import FIELD
from .live import CODE, Cycle, Version
from .packs import fingerprint
from .validator import _save

PREFIX, SIZE = b"loophole:packs:", 32
SHOWN = (FIELD - len(PREFIX)) // SIZE  # 15 rows. Whoever is further behind than that approves nothing new
# Hashes that were approved and that we go on without, as hex. More than half of the stake in one block can approve 32 bytes
# that no list explains, and what is approved stays. The way out is a commit that names them here: whoever runs it goes on.
VOID = frozenset()


class Outdated(Exception):
    """Validators approved something that is not in our list."""


def entries(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def heads(rows):
    """One hash per row, over that row and all before it."""
    found, head = [], bytes(SIZE)
    for row in rows:
        head = sha256(head + json.dumps(row, sort_keys=True, separators=(",", ":")).encode()).digest()
        found.append(head)
    return found


def ballot(rows):
    """What a validator stores to approve these rows."""
    return PREFIX + b"".join(heads(rows)[-SHOWN:])


def shown(data):
    """The hashes that a vote names. Anything else that a hotkey stores names none."""
    names = (data or b"").removeprefix(PREFIX)
    if not (data or b"").startswith(PREFIX) or len(names) % SIZE:
        return set()
    return {names[at:at + SIZE] for at in range(0, len(names), SIZE)}


def majority(ballots):
    """The hashes that more than half of the stake names. `ballots` has (stake, data) for every validator, voting or not."""
    names = Counter()
    for stake, data in ballots:
        for head in shown(data):
            names[head] += stake
    return {head for head, stake in names.items() if 2 * stake > sum(stake for stake, _ in ballots)}


class Approved:
    """What a validator judges with, whenever it asks: the targets in `ours`, and those that validators have approved."""

    def __init__(self, path, first, run, ours=()):
        self.path, self.first, self.run, self.ours = Path(path), first, run, dict(ours)
        self.rows, self.packs = entries(path), {}
        if VOID & {head.hex() for head in heads(self.rows)}:
            raise ValueError(f"VOID names a row of {self.path.name}. Everybody else counts that row, so nobody may leave it out")
        for row in self.rows:
            if "pack" in row and fingerprint(self.folder(row)) != row["sha256"]:
                raise ValueError(f"{row['pack']} is not the pack that {self.path.name} names. Get both from one commit")

    def folder(self, row):
        return (self.path.parent / row["pack"]).resolve()

    def count(self, chain):
        """{hash: the first cycle in which it counts}, from blocks that nobody can take back."""
        # Nobody could vote before the subnet was there, so its first cycle has only our own packs.
        state = {"code": CODE, "next": Cycle.at(self.first).number + 1, "cycles": {}}
        saved = chain.root / "votes.json"
        if saved.exists() and (before := entries(saved))["code"] == CODE:
            state = before
        for number in range(state["next"], Cycle.at(chain.final + 1).number + 1):
            for head in majority(chain.ballots(Cycle(number).opens - 1)):
                state["cycles"].setdefault(head.hex(), number)
            state["next"] = number + 1
            _save(saved, state)
        return {head: cycle for head, cycle in state["cycles"].items() if head not in VOID}

    def approved(self, chain, judging=0):
        """[(row, the first cycle in which it counts)] for the rows that do. No cycle can be judged if a row is missing."""
        cycles, ours = self.count(chain), [head.hex() for head in heads(self.rows)]
        missing = min((cycles[head] for head in cycles.keys() - set(ours)), default=inf)
        if missing <= judging:
            raise Outdated(f"from cycle {missing} on something counts that is not in {self.path.name}, because validators "
                           "approved it. Get the latest commit to update, then restart")
        since = [min([cycles[head] for head in ours[number:] if head in cycles], default=None) for number in range(len(ours))]
        return [(row, cycle) for row, cycle in zip(self.rows, since) if cycle is not None]

    def __call__(self, chain, judging=0):
        """{target: its versions, oldest first}. A refusal counts from its own cycle on if that is over already."""
        approved, out, targets = self.approved(chain, judging), {}, {}
        for row, cycle in approved:
            if "refuse" in row:
                out[row["refuse"]] = min(cycle, out.get(row["refuse"], inf), inf if row["since"] is None else row["since"])
        for row, cycle in approved:
            if "pack" in row:
                version = Version(None, row["sha256"], cycle, out.get(row["sha256"]))
                targets.setdefault(row["target"], []).append(
                    Version(self.pack(row), version.digest, version.since, version.refused) if version.runs else version)
        return self.ours | targets

    def pack(self, row):
        if row["sha256"] not in self.packs:
            self.packs[row["sha256"]] = self.run(self.folder(row))
        return self.packs[row["sha256"]]
