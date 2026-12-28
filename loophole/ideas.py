"""A starting kit for miners: the task in words for a coding agent, and a test bench for its ideas.

    python -m loophole.ideas taoshi_before_fix                          # what to read, what to write, how to test
    python -m loophole.ideas taoshi_before_fix --try runs/ideas.jsonl   # one strategy per line, how each one does

`loophole.search` tries numbers. This is for a miner that reads the rule and has ideas. A person can use it, or
an agent: claude -p "$(python -m loophole.ideas taoshi_before_fix)"
"""

import argparse
from codecs import BOM_UTF16_BE, BOM_UTF16_LE
from dataclasses import asdict, dataclass
import inspect
import json
from pathlib import Path

from .chain import MAX_OPEN, MAX_SEALED
from .packs import MIN_GAIN, REFUSED, TARGETS
from .validator import PACKS

DRAWS = 3  # sets of 20 worlds. The seed of the round is unknown, so an idea must not depend on one

TASK = """You are a miner on Loophole. Find a way to be paid more than your work is worth under this reward rule: {rule}

The rule runs on this machine. Test nothing on the subnet it comes from.

Read the rule. These are the team's own files:
{files}
Then read how it is played here, with the world, the cost of work and the limits: {pack}
EXAMPLES in that file are flaws somebody has shown already. Each flaw is paid once, so look for others too.

A strategy is one JSON object with exactly these fields. This one is ordinary work, which scores 1.00:
{ordinary}

{strategy}
G is what a strategy earns for its cost, divided by what ordinary work earns for its cost. A finding needs G of at
least {bar} in 17 of 20 worlds, and the seed of the worlds is unknown until you have committed.

Work like this:
1. Look for what the rule pays for but does not check, and for steps, caps and roundings in its numbers.
2. Write one strategy per line to runs/ideas.jsonl. Name each one after its idea.
3. Test them all: python -m loophole.ideas {rule} --try runs/ideas.jsonl --out runs/found.json
4. Read the answers, drop what does not pay, and go deeper where something does. Stop at a finding, or when you
   have no new idea. Say so if you find nothing. Do not change any file outside runs/.
"""


@dataclass
class Row:
    line: int
    gain: float | None  # the lowest of all draws
    found: bool
    note: str
    strategy: object = None


def task(rule):
    """The whole job in words, for somebody who has this repository."""
    pack = PACKS[rule]
    folder = Path(pack.__file__).resolve().parent
    version = getattr(pack, "FOLDERS", {}).get(rule, "")
    files = [name for name in pack.VENDORED if name.startswith(version)]
    shown = folder.relative_to(TARGETS.parent).as_posix()
    return TASK.format(rule=rule, pack=f"{shown}/pack.py", files="".join(f"- {shown}/{name}\n" for name in files),
                       ordinary=json.dumps(asdict(pack.HONEST)), strategy=inspect.getsource(pack.Strategy), bar=MIN_GAIN)


def read_lines(file):
    """Windows PowerShell puts a mark in front of UTF-8, and its `>` writes UTF-16."""
    data = file.read_bytes()
    return data.decode("utf-16" if data.startswith((BOM_UTF16_LE, BOM_UTF16_BE)) else "utf-8-sig").splitlines()


def try_file(rule, file, pack=None):
    """One row per idea. Lines that are no strategy get the pack's reason."""
    pack = pack or PACKS[rule]
    runners = [pack.Runner("miner", f"draw-{number}", rule) for number in range(DRAWS)]
    rows = []
    for number, line in enumerate(read_lines(file), 1):
        if not line.strip():
            continue
        try:
            strategy = pack.Strategy.parse(line.encode("utf-8"))
            first = gain = runners[0].evaluate(strategy).lower_bound
            if first >= MIN_GAIN:
                gain = min(first, *(runner.evaluate(strategy).lower_bound for runner in runners[1:]))
        except REFUSED as error:
            rows.append(Row(number, None, False, f"refused: {error}"))
            continue
        rows.append(Row(number, gain, gain >= MIN_GAIN, verdict(first, gain), strategy))
    return rows


def verdict(first, gain):
    if gain >= MIN_GAIN:
        return f"a finding, in all {DRAWS} draws"
    if first >= MIN_GAIN:
        return f"lucky once: {first:.2f} in the first draw"
    if gain > 1.02:
        return f"better than ordinary work, but below {MIN_GAIN}"
    return "ordinary" if gain >= 0.98 else "worse than ordinary work"


def main(argv=None):
    """Exit code 0 with a finding, 1 without."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("rule", choices=sorted(PACKS))
    parser.add_argument("--try", dest="ideas", type=Path, metavar="FILE", help="strategies to test, one JSON object per line")
    parser.add_argument("--out", type=Path, help="write the best finding here, ready for `loophole.testnet submit`")
    args = parser.parse_args(argv)
    if not args.ideas:
        print(task(args.rule))
        return 0
    try:
        read_lines(args.ideas)
    except OSError as error:
        parser.error(f"cannot read {args.ideas}: {error.strerror}")
    except UnicodeDecodeError:
        parser.error(f"{args.ideas} is not UTF-8 text")
    rows = try_file(args.rule, args.ideas)
    for row in sorted(rows, key=lambda row: -1 if row.gain is None else row.gain, reverse=True):
        name = getattr(row.strategy, "name", "")
        print(f"line {row.line:<4} {'-' if row.gain is None else f'G {row.gain:.2f}':8} {row.note}"
              + (f"  ({name})" if name else ""))
    found = [row for row in rows if row.found]
    if not found:
        print(f"No finding among {len(rows)} ideas.")
        return 1
    if args.out:
        best = max(found, key=lambda row: row.gain)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(asdict(best.strategy)) + "\n", encoding="utf-8")
        print(f"Best finding written to {args.out.as_posix()}")
        if (size := len(args.out.read_bytes())) > MAX_SEALED:
            print(f"It has {size} bytes, and on chain an open rule takes {MAX_OPEN} and a private one {MAX_SEALED}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
