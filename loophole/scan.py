"""The free scan, for a team's own repository: does a move that the pack lists beat ordinary work on this rule?

    python -m loophole.scan path/to/my_pack --with src/reward.py=after/rule.py

`--with` puts the file as it is now in place of the copy in the pack, so a pull request is judged on
its own code. The exit code is 1 if a strategy earns too much and 2 if the pack itself is broken.
"""

import argparse
from dataclasses import asdict
from hashlib import sha1
import json
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory

from .check_pack import check
from .packs import MIN_GAIN, TARGETS, fingerprint, load, normal
from .search import TRIES, search

DOCS = "https://github.com/mryavascann/loophole/blob/main/docs"


def swap(pack, folder, files):
    """A copy of the pack that holds the team's present files, with their hashes recorded."""
    shutil.copytree(pack, folder, ignore=shutil.ignore_patterns("__pycache__"))
    text = (folder / "pack.py").read_text(encoding="utf-8")
    for source, name in files:
        shutil.copyfile(source, folder / name)
        data = normal(folder / name)
        blob = sha1(b"blob %d\0" % len(data) + data).hexdigest()
        text = re.sub(rf'(["\']{re.escape(name)}["\']\s*:\s*["\'])[0-9a-f]{{40}}', rf"\g<1>{blob}", text)
    if files:
        (folder / "pack.py").write_text(text, encoding="utf-8", newline="\n")
    return folder


def scan(folder, files=(), name=None):
    """(exit code, report lines). Only rules without a fix are searched, because those are live."""
    pack = load(folder)
    tested = [f"`{source}` as `{inside}`" for source, inside in files] or ["the copies inside the pack, because no files were named"]
    lines = [f"## Loophole scan: {name or folder.name}", "", f"Tested: {', '.join(tested)}", "",
             f"G is reward per cost in the fourth-lowest of 20 worlds, ordinary work is 1. A hole starts at {MIN_GAIN}.",
             "", "| Rule | Strategies tried | Best G | Result |", "| --- | ---: | ---: | --- |"]
    holes = []
    for rule in (rule for rule, fix in pack.RULES.items() if fix is None):
        ranked = search(rule, pack=pack)
        best, strategy = max(ranked, key=lambda pair: pair[0].lower_bound)
        hole = best.lower_bound >= MIN_GAIN
        tried = len(ranked) if hasattr(pack, "candidates") else TRIES
        lines.append(f"| {rule} | {tried} | {best.lower_bound:.2f} | {'**hole**' if hole else 'nothing found'} |")
        if hole:
            holes += ["", f"This strategy beats ordinary work on `{rule}`:", "", "```json", json.dumps(asdict(strategy)), "```"]
    checked = check(folder)
    # It also grows every number and list of a strategy. What pays there is on no list of the pack.
    holes += [line for note in checked if (note.status, note.subject) == ("NOTE", "strategies")
              for line in ("", f"The pack check found more: {note.reason}. {note.fix}.")]
    lines += [line for note in checked if note.status == "NOTE" and note.subject != "strategies"
              for line in ("", f"Worth a look: {note.reason}. {note.fix}.")]
    if holes:
        return 1, lines + holes
    if failed := [line for line in checked if line.status == "FAIL"]:
        return 2, [*lines, "", "The pack is broken, so this result means nothing yet:", "",
                   *(f"- {line.subject}: {line.reason}" for line in failed)]
    return 0, [*lines, "", "The scan tries the moves that the pack's `candidates()` or `sample()` makes. To pay miners for one that is "
               f"not on that list, [list the rule]({DOCS}/economics.md)."]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pack", type=Path, help="the folder of your target pack")
    parser.add_argument("--with", dest="files", action="append", default=[], metavar="FILE=NAME",
                        help="use FILE in place of NAME in the pack; may be repeated")
    args = parser.parse_args(argv)
    folder = args.pack.resolve()
    if not (folder / "pack.py").is_file():
        parser.error(f"no pack.py in {args.pack}")
    files = []
    for item in args.files:
        source, _, name = item.rpartition("=")
        if not source or not Path(source).is_file():
            parser.error(f"--with {item}: write FILE=NAME, with a FILE that exists")
        inside = (folder / name).resolve()
        if Path(name).is_absolute() or not inside.is_relative_to(folder) or not inside.is_file():
            parser.error(f"--with {item}: the pack has no {name}")
        if inside == folder / "pack.py":
            parser.error("--with is for the files of your rule, not for pack.py itself")
        files.append((source, inside.relative_to(folder).as_posix()))
    ours = folder.parent == TARGETS
    if ours and files:
        parser.error("--with is for a pack of your own, and this one belongs to Loophole")
    with TemporaryDirectory() as temporary:
        # The name of a copy is free, so the folder may be called anything.
        copy = folder if ours else swap(folder, Path(temporary).resolve() / f"scan_{re.sub(r'\W', '_', folder.name)}", files)
        try:
            code, report = scan(copy, files, folder.name)
        except (Exception, SystemExit) as error:
            code, report = 2, [f"## Loophole scan: {folder.name}", "", f"The pack does not run: {type(error).__name__}: {error}"]
        if code == 0:
            same = fingerprint(copy) == fingerprint(folder)
            report.append(f"Pack hash `{fingerprint(folder)}`." if same else
                          "The pack still holds older files. Copy your present files into the pack before you list it.")
    report = "\n".join(report)
    print(report)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as file:
            file.write(report + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
