"""Accept a team's pack: check it, and write it into the list that every validator reads.

    python -m loophole.accept packs/my_rule_1 --target my_rule --since 1300
    python -m loophole.accept packs/my_rule_1 --refuse

`accepted.json` says which packs count, from which cycle on and with which hash, so a new customer changes data and no
code. Validators have to agree on it, so the folder and the list travel together, in one commit. A pack runs in a
`Cell`, so nobody has to trust its code to accept it. What a person still has to read is whether it is fair.
"""

import argparse
import json
from pathlib import Path

from .cell import ROOT, Cell
from .check_pack import NOT_CHECKED, check
from .live import accept, check_privacy
from .packs import fingerprint, privacy
from .validator import _save

LIST = ROOT / "accepted.json"


def read_list(path=LIST, run=Cell):
    """{target: its accepted versions, oldest first}. A folder that is not the one that was accepted stops everything."""
    targets = {}
    for entry in entries(path):
        folder = (Path(path).parent / entry["pack"]).resolve()
        if fingerprint(folder) != entry["sha256"]:
            raise ValueError(f"{entry['pack']} is not the pack that {Path(path).name} names. Get both from one commit")
        targets.setdefault(entry["target"], []).append(accept(run(folder), entry["since"], entry["refused"]))
    return targets


def entries(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def add(path, folder, target, since, run=Cell):
    """A new entry at the end of the list, or the reason why not."""
    folder, known, targets = Path(folder).resolve(), entries(path), read_list(path, run)
    if any(entry["sha256"] == fingerprint(folder) for entry in known):
        raise ValueError("this pack is in the list already")
    if not folder.is_relative_to(Path(path).resolve().parent):
        raise ValueError(f"put the folder next to {Path(path).name} first, for example into packs/. Others need it too")
    if failed := [line for line in check(folder) if line.status == "FAIL"]:
        raise ValueError("\n".join(f"{line.subject}: {line.reason}" for line in failed))
    pack = run(folder)
    check_privacy(pack)
    for name, versions in targets.items():
        for version in versions:
            if name != target and (both := version.pack.RULES.keys() & pack.RULES.keys()):
                raise ValueError(f"{name} has a rule of the same name: {', '.join(sorted(both))}")
            if name == target and privacy(version.pack)[1] != privacy(pack)[1]:
                raise ValueError(f"all packs of {name} need the same embargo")
    entry = {"target": target, "pack": folder.relative_to(Path(path).resolve().parent).as_posix(),
             "sha256": fingerprint(folder), "since": since, "refused": False}
    _save(Path(path), [*known, entry])
    return entry


def refuse(path, folder):
    """A pack that turned out wrong before it counted stays in the list, so listings that name it go on with the one before."""
    known, digest = entries(path), fingerprint(folder)
    if digest not in [entry["sha256"] for entry in known]:
        raise ValueError("this pack is not in the list")
    _save(Path(path), [entry | {"refused": entry["refused"] or entry["sha256"] == digest} for entry in known])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pack", type=Path, help="the pack's folder")
    parser.add_argument("--target", help="a name for the rule and all its later versions")
    parser.add_argument("--since", type=int, help="the first cycle that may use it. Leave the other validators time to update")
    parser.add_argument("--refuse", action="store_true", help="it was accepted, does not count yet, and is wrong")
    parser.add_argument("--list", type=Path, default=LIST)
    args = parser.parse_args(argv)
    if not args.refuse and (args.target is None or args.since is None):
        parser.error("say --target and --since, or --refuse")
    try:
        if args.refuse:
            refuse(args.list, args.pack)
            print(f"refused. Commit {args.list.name}")
        else:
            entry = add(args.list, args.pack, args.target, args.since)
            print(f"accepted for {entry['target']} from cycle {entry['since']} on, pack {entry['sha256']}\n"
                  f"Commit {args.list.name} together with {entry['pack']}. Every validator needs both.\n\n{NOT_CHECKED}")
    except (OSError, ValueError) as error:
        raise SystemExit(f"not changed: {error}") from None


if __name__ == "__main__":
    main()
