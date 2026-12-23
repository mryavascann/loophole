"""Accept a team's pack: check it, and write it into the list that every validator reads.

    python -m loophole.accept packs/my_rule_1 --target my_rule --since 1300
    python -m loophole.accept packs/my_rule_1 --refuse --since 1450

`accepted.json` says which packs count, from which cycle on and with which hash, so a new customer changes data and no
code. Validators have to agree on it, so the folder and the list travel together, in one commit. A pack runs in a
`Cell`, away from the validator's key. A person still reads its code first: whether it is fair, and whether it answers.

`--refuse` stops a pack from some cycle on, for example from the one at which it hangs. Its earlier cycles stand, because
the chain has paid for them, and whoever reads those again still runs it. If nobody may run it any more, refuse it from
its first cycle on. Then all validators judge as if it had never counted, and what it made them pay is not made up for.
"""

import argparse
from dataclasses import replace
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from targets.taoshi_sn8 import pack as taoshi
from .cell import ROOT, Cell
from .check_pack import NOT_CHECKED, check
from .live import Version, accept, check_targets, story
from .packs import fingerprint
from .validator import _save

LIST = ROOT / "accepted.json"


def read_list(path=LIST, run=Cell, known=None):
    """{target: its accepted versions, oldest first}. A folder that is not the one that was accepted stops everything.
    `known` is what to read in place of the entries that the file has now."""
    targets = {}
    for entry in entries(path) if known is None else known:
        if type(entry["since"]) is not int or type(entry["refused"]) not in (int, type(None)):
            raise ValueError(f"{entry['pack']}: `since` is the number of a cycle, and `refused` is one or null")
        folder = (Path(path).parent / entry["pack"]).resolve()
        if fingerprint(folder) != entry["sha256"]:
            raise ValueError(f"{entry['pack']} is not the pack that {Path(path).name} names. Get both from one commit")
        version = Version(None, entry["sha256"], entry["since"], entry["refused"])
        targets.setdefault(entry["target"], []).append(replace(version, pack=run(folder)) if version.runs else version)
    return targets


def entries(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def example(folder):
    """The targets of our example team, with every rule name that they use."""
    return story(folder) | {"taoshi": [accept(taoshi)]}  # `story` makes a version of this one for the key of that team


def approve(path, known, run=Cell):
    """Refuse a list with which no validator could start."""
    targets = read_list(path, run, known)
    with TemporaryDirectory(ignore_cleanup_errors=True) as copies:
        ours = example(copies)
        for target in targets.keys() & ours.keys():
            raise ValueError(f"{target} is a target of our example team")
        check_targets(ours | targets)


def add(path, folder, target, since, run=Cell):
    """A new entry at the end of the list, or the reason why not."""
    if not re.fullmatch("[A-Za-z0-9_-]{1,64}", target):
        raise ValueError(f"{target!r} is no name for a target: up to 64 letters, digits, - and _")
    folder, known = Path(folder).resolve(), entries(path)
    if any(entry["sha256"] == fingerprint(folder) for entry in known):
        raise ValueError("this pack is in the list already")
    if not folder.is_relative_to(Path(path).resolve().parent):
        raise ValueError(f"put the folder next to {Path(path).name} first, for example into packs/. Others need it too")
    if failed := [line for line in check(folder) if line.status == "FAIL"]:
        raise ValueError("\n".join(f"{line.subject}: {line.reason}" for line in failed))
    entry = {"target": target, "pack": folder.relative_to(Path(path).resolve().parent).as_posix(),
             "sha256": fingerprint(folder), "since": since, "refused": None}
    approve(path, [*known, entry], run)
    _save(Path(path), [*known, entry])
    return entry


def refuse(path, folder, since, run=Cell):
    """A pack that turned out wrong stays in the list, so listings that name it go on with the one before."""
    known, digest = entries(path), fingerprint(folder)
    if digest not in [entry["sha256"] for entry in known]:
        raise ValueError("this pack is not in the list")
    known = [entry | {"refused": since} if entry["sha256"] == digest else entry for entry in known]
    approve(path, known, run)
    _save(Path(path), known)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pack", type=Path, help="the pack's folder")
    parser.add_argument("--target", help="a name for the rule and all its later versions")
    parser.add_argument("--since", type=int, required=True,
                        help="the first cycle that may use it, or with --refuse the first one without it. Leave the other validators "
                             "time to update")
    parser.add_argument("--refuse", action="store_true", help="it was accepted, and it is wrong or does not answer")
    parser.add_argument("--list", type=Path, default=LIST)
    args = parser.parse_args(argv)
    if not args.refuse and args.target is None:
        parser.error("say --target or --refuse")
    try:
        if args.refuse:
            refuse(args.list, args.pack, args.since)
            print(f"refused from cycle {args.since} on. Commit {args.list.name}")
        else:
            entry = add(args.list, args.pack, args.target, args.since)
            print(f"accepted for {entry['target']} from cycle {entry['since']} on, pack {entry['sha256']}\n"
                  f"Commit {args.list.name} together with {entry['pack']}. Every validator needs both.\n\n{NOT_CHECKED}")
    except (OSError, ValueError) as error:
        raise SystemExit(f"not changed: {error}") from None


if __name__ == "__main__":
    main()
