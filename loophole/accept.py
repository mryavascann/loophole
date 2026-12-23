"""Accept a team's pack: check it, and write it into the list that validators vote on.

    python -m loophole.accept packs/my_rule_1 --target my_rule
    python -m loophole.accept packs/my_rule_1 --refuse

`accepted.json` says which packs may count and with which hash, so a new customer changes data and no code. A row is only
ever added at its end. It counts once validators with more than half of the stake approve it on chain, see `votes`. The
folder and the list travel together, in one commit. A pack runs in a `Cell`, away from the validator's key. A person still
reads its code before voting: whether it is fair, and whether it answers.

`--refuse` stops a pack once validators approve that. Its earlier cycles stand, because the chain has paid for them, and
whoever reads those again still runs it. If it hangs in a cycle that nobody can finish, say `--since` that cycle. If
nobody may run it any more, name its first cycle. Then all validators judge as if it had never counted, and what it made
them pay is not made up for.
"""

import argparse
from dataclasses import replace
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from targets.taoshi_sn8 import pack as taoshi
from .cell import ROOT, Cell
from .check_pack import NOT_CHECKED, check
from .live import Version, accept, check_targets
from .packs import fingerprint
from .story import story
from .validator import _save
from .votes import entries

LIST = ROOT / "accepted.json"
NAME = re.compile("[A-Za-z0-9_-]{1,64}")


def example(folder):
    """The targets of our example team, with every rule name that they use."""
    return story(folder) | {"taoshi": [accept(taoshi)]}  # `story` makes a version of this one for the key of that team


def check_rows(rows):
    """A row never changes once it is approved, so a wrong type in it would stop every validator for good."""
    known = set()
    for number, row in enumerate(rows, 1):
        match row:
            case {"target": str(target), "pack": str(pack), "sha256": str(digest), **rest} if not rest and NAME.fullmatch(target):
                if ".." not in Path(pack).parts and not Path(pack).is_absolute():
                    known.add(digest)
                    continue
            case {"refuse": str(digest), "since": None | int() as since, **rest} if not rest and digest in known:
                if since is None or since >= 0 and since is not True and since is not False:
                    continue
        raise ValueError(f"row {number} neither accepts a pack nor refuses one that is in the list: {row}")


def check_list(path, rows, run=Cell):
    """Refuse a list with which some validator could not start, whenever its rows are approved.

    Every pack here is taken as one that counts at once and is refused as late as the list says. A pack that was refused in
    an earlier row is out by the time a later one counts, because rows are approved in their order.
    """
    check_rows(rows)
    targets = {}
    for number, row in enumerate(rows):
        if "refuse" in row:
            targets = {name: [replace(one, refused=number) if one.digest == row["refuse"] and one.refused is None else one
                              for one in versions] for name, versions in targets.items()}
        else:
            folder = (Path(path).parent / row["pack"]).resolve()
            if fingerprint(folder) != row["sha256"]:
                raise ValueError(f"{row['pack']} is not the pack that {Path(path).name} names. Get both from one commit")
            targets.setdefault(row["target"], []).append(Version(run(folder), row["sha256"], number))
    with TemporaryDirectory(ignore_cleanup_errors=True) as copies:
        ours = example(copies)
        for target in targets.keys() & ours.keys():
            raise ValueError(f"{target} is a target of our example team")
        check_targets(ours | targets)


def add(path, folder, target, run=Cell):
    """A new row at the end of the list, or the reason why not."""
    if not NAME.fullmatch(target):
        raise ValueError(f"{target!r} is no name for a target: up to 64 letters, digits, - and _")
    folder, known = Path(folder).resolve(), entries(path)
    if any(row.get("sha256") == fingerprint(folder) for row in known):
        raise ValueError("this pack is in the list already")
    if not folder.is_relative_to(Path(path).resolve().parent):
        raise ValueError(f"put the folder next to {Path(path).name} first, for example into packs/. Others need it too")
    if failed := [line for line in check(folder) if line.status == "FAIL"]:
        raise ValueError("\n".join(f"{line.subject}: {line.reason}" for line in failed))
    row = {"target": target, "pack": folder.relative_to(Path(path).resolve().parent).as_posix(), "sha256": fingerprint(folder)}
    check_list(path, [*known, row], run)
    _save(Path(path), [*known, row])
    return row


def refuse(path, folder, since=None):
    """A pack that turned out wrong stays in the list, so listings that name it go on with the one before."""
    known, digest = entries(path), fingerprint(folder)
    if digest not in [row.get("sha256") for row in known]:
        raise ValueError("this pack is not in the list")
    rows = [*known, {"refuse": digest, "since": since}]
    check_rows(rows)
    _save(Path(path), rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pack", type=Path, help="the pack's folder")
    parser.add_argument("--target", help="a name for the rule and all its later versions")
    parser.add_argument("--refuse", action="store_true", help="it was accepted, and it is wrong or does not answer")
    parser.add_argument("--since", type=int, help="with --refuse: an earlier cycle from which it must not have judged")
    parser.add_argument("--list", type=Path, default=LIST)
    args = parser.parse_args(argv)
    if args.refuse == (args.target is not None):
        parser.error("say --target or --refuse")
    if args.since is not None and not args.refuse:
        parser.error("validators decide by their votes when a pack counts")
    try:
        if args.refuse:
            refuse(args.list, args.pack, args.since)
            print(f"written as refused. Commit {args.list.name}, then validators vote")
        else:
            row = add(args.list, args.pack, args.target)
            print(f"written for {row['target']}, pack {row['sha256']}\n"
                  f"Commit {args.list.name} together with {row['pack']}. It counts once validators approve it.\n\n{NOT_CHECKED}")
    except (OSError, ValueError) as error:
        raise SystemExit(f"not changed: {error}") from None


if __name__ == "__main__":
    main()
