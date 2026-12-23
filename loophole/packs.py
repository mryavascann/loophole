"""Find target packs, load them and fingerprint their files.

Every folder targets/<name>/ with a pack.py is a target. Nothing else has to be edited to add one.
"""

from hashlib import sha256
from importlib import import_module
from pathlib import Path
import shutil
import sys
from types import ModuleType

TARGETS = Path(__file__).resolve().parent.parent / "targets"
SHARED = TARGETS / "common.py"  # every pack runs it, so it is part of every fingerprint
TEMPLATE = "TEMPLATE"           # an example to copy, never a target

MIN_GAIN = 1.2     # what the fourth-lowest world must reach
MAX_FILE = 4096    # bytes in one strategy file
UNKNOWN = "a flaw without a known fix"
REFUSED = (ValueError, TypeError, ArithmeticError, RecursionError)  # how a pack may turn down a strategy


def find(root=TARGETS):
    """The folders that hold a pack, in name order."""
    return sorted((path.parent for path in root.glob("*/pack.py") if path.parent.name != TEMPLATE),
                  key=lambda folder: folder.name)


def load(folder):
    """Import a pack. A folder outside targets/ works too, so a private rule can stay private."""
    folder = Path(folder).resolve()
    if not folder.name.isidentifier():
        raise ValueError(f"folder name {folder.name!r} must be letters, digits and underscores")
    package = f"targets.{folder.name}"
    if folder.parent != TARGETS and getattr(sys.modules.get(package), "__path__", None) != [str(folder)]:
        if (TARGETS / folder.name).exists():
            raise ValueError(f"targets/{folder.name} already exists, rename the folder")
        sys.modules.pop(f"{package}.pack", None)  # another folder of this name was loaded before
        sys.modules[package] = ModuleType(package)
        sys.modules[package].__path__ = [str(folder)]
    return import_module(f"{package}.pack")


def privacy(pack):
    """(the team's key, cycles that only the team can read a finding), or (None, 0) for open rules."""
    key, embargo = getattr(pack, "OWNER_KEY", None), getattr(pack, "EMBARGO", 0)
    if key is None and embargo == 0:
        return None, 0
    if type(key) is not str or len(bytes.fromhex(key)) != 32 or type(embargo) is not int or embargo < 1:
        raise ValueError("a private pack needs both OWNER_KEY, 32 bytes in hex, and EMBARGO, a number of cycles")
    return bytes.fromhex(key), embargo


def live_subnet(pack):
    """Number of the live subnet that uses this rule, or None."""
    number = getattr(pack, "SUBNET", None)
    if number is not None and (type(number) is not int or number < 0 or not privacy(pack)[0]):
        raise ValueError("SUBNET is the number of a live subnet, and its pack needs OWNER_KEY and EMBARGO too")
    return number


def variant(pack, folder, text, run=load):
    """Another version of a pack: a copy with `text` added to pack.py. Its files differ, so its hash does too.
    `run` decides how its code runs: loaded here, or in a `Cell`."""
    shutil.copytree(Path(pack.__file__).parent, folder, ignore=shutil.ignore_patterns("__pycache__"))
    with (Path(folder) / "pack.py").open("a", encoding="utf-8", newline="\n") as file:
        file.write("\n" + text)
    return run(folder)


def no_fix(rule):
    """Text for `variant`: what a team knows about its rule when it lists it, because a pack with a fix shows the flaw."""
    return f"RULES, FLAWS, EXAMPLES = {{{rule!r}: None}}, {{}}, {{}}\n"


def index(packs):
    """Map each rule name to its pack. Two packs that claim one name would make a round ambiguous."""
    found = {}
    for pack in packs:
        for rule in pack.RULES:
            if rule in found:
                raise ValueError(f"rule {rule!r} is defined by both {found[rule].__file__} and {pack.__file__}")
            found[rule] = pack
    return found


def flaws_of(target, rule):
    """{flaw: the version of a rule in which only this one is open}. A target that does not separate its flaws has one:
    whatever its fix closes."""
    return getattr(target, "FLAWS", {}).get(rule) or {target.RULES[rule]: rule}


def normal(path):
    """File content with LF line endings, so Windows and Linux checkouts agree. Binary files stay as they are."""
    data = path.read_bytes()
    return data if b"\0" in data else data.replace(b"\r\n", b"\n")


def compiled(path):
    """Files that Python leaves behind when it runs. They differ from machine to machine, and a `Cell` never reads them."""
    return path.suffix == ".pyc" and path.parent.name == "__pycache__"


def fingerprint(folder):
    """One hash over every file a pack is made of: SHA-256 of a sorted `sha256sum` style listing."""
    folder = Path(folder)
    files = {path.relative_to(folder).as_posix(): path for path in folder.rglob("*") if path.is_file() and not compiled(path)}
    listing = [f"{name}\n{sha256(normal(path)).hexdigest()}\n" for name, path in sorted(files.items())]
    listing.append(f"../common.py\n{sha256(normal(SHARED)).hexdigest()}\n")
    return sha256("".join(listing).encode()).hexdigest()
