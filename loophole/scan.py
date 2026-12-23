"""The free scan, for a team's own repository: does a known kind of move beat ordinary work on this rule?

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
from .packs import MIN_GAIN, fingerprint, load, normal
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
    (folder / "pack.py").write_text(text, encoding="utf-8", newline="\n")
    return folder


def scan(folder):
    """(exit code, report). Only rules without a fix are searched, because those are live."""
    pack = load(folder)
    lines = [f"## Loophole scan: {folder.name}", "", f"G is reward per cost, ordinary work is 1. A hole starts at {MIN_GAIN}.",
             "", "| Rule | Strategies tried | Best G | Result |", "| --- | ---: | ---: | --- |"]
    holes = []
    for rule in (rule for rule, fix in pack.RULES.items() if fix is None):
        ranked = search(rule, pack=pack)
        best, strategy = ranked[0]
        hole = best.lower_bound >= MIN_GAIN
        tried = len(ranked) if hasattr(pack, "candidates") else TRIES
        lines.append(f"| {rule} | {tried} | {best.median:.2f} | {'**hole**' if hole else 'nothing found'} |")
        if hole:
            holes += ["", f"This strategy beats ordinary work on `{rule}`:", "", "```json", json.dumps(asdict(strategy)), "```"]
    failed = [line for line in check(folder) if line.status == "FAIL"]
    if holes:
        return 1, "\n".join(lines + holes)
    if failed:
        return 2, "\n".join([*lines, "", "The pack is broken, so this result means nothing yet:", "",
                             *(f"- {line.subject}: {line.reason}" for line in failed)])
    return 0, "\n".join([*lines, "", "The scan tries the moves that the pack's `candidates()` lists. To pay miners for one that is "
                         f"not on that list, [list the rule]({DOCS}/economics.md). Pack hash `{fingerprint(folder)}`."])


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
        if ".." in Path(name).parts or not (folder / name).is_file():
            parser.error(f"--with {item}: the pack has no {name}")
        files.append((source, name))
    with TemporaryDirectory() as temporary:
        code, report = scan(swap(folder, Path(temporary).resolve() / folder.name, files) if files else folder)
    print(report)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as file:
            file.write(report + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
