"""Run a target pack in a process of its own, away from the validator's key.

A pack is code from a team we may not know. `Cell(folder)` starts it apart and looks like the loaded pack, so a round
uses both the same way. The process gets questions on one pipe and answers on another, with numbers, with the fields of
a strategy, or with what went wrong. It has no key, no environment and no terminal.

On Linux on x86-64 the kernel holds it there: seccomp lets it compute and read, but not open a connection, write a file,
start a program or touch another process, and Landlock lets it read Python, this repository's code and its own folder
only. Elsewhere Python's own guard has to do, and that one a determined pack can get around. `needs` names the walls
without which the pack must not even be loaded.

What no wall can do is make a pack fair, or answer. One that hangs at a block stops every validator there until they
refuse it. So a person reads its code before anybody accepts it.
"""

import base64
from contextlib import suppress
from dataclasses import asdict, make_dataclass
from functools import lru_cache
import json
from math import isfinite
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
from threading import Timer

from targets.common import Result
from .packs import SHARED, compiled, fingerprint, load

ROOT = Path(__file__).resolve().parent.parent
PATIENCE = 120      # seconds for one answer. `check_pack` allows 5 seconds of work, so this is a hang, not a slow machine
LONGEST = 1 << 20   # bytes in one answer
FIELDS = 64         # in one strategy
MEMORY = 2 << 30    # bytes, on systems that can limit it
WORLDS = 16         # sets of worlds that a process keeps
MOST = 4            # processes at one time. The one that was not asked for longest stops, and starts again when it is
ABOUT = ("RULES", "FLAWS", "OWNER_KEY", "EMBARGO", "SUBNET")
NOWHERE = str(ROOT / "loophole" / "nothing-is-here")  # to look for compiled files. The pack's hash leaves them out
NAME = re.compile("[A-Za-z0-9_]{1,64}")  # of a rule, as it goes on chain
KERNEL = ("files", "system calls")  # the walls that only the kernel can put up
START = "import sys; sys.path.insert(0, sys.argv[1]); from loophole.cell import work; work(*sys.argv[2:])"


class Lost(OSError):
    """The process died or did not answer. Whoever asked may ask again, and a new one starts."""


class NoWalls(ValueError):
    """This system lacks a wall without which the pack must not run. None of its code did."""


class Cell:
    """A pack in a process of its own. It has what a round needs from a pack, and nothing else."""

    running = []  # all cells with a process, the one that was asked last at the end

    def __init__(self, folder, patience=PATIENCE, needs=()):
        self.folder, self.patience, self.needs, self.process = Path(folder).resolve(), patience, needs, None
        self.__file__, self.digest = str(self.folder / "pack.py"), fingerprint(self.folder)
        self.__name__ = f"cell of {self.folder.name}"
        about = self.ask("about")
        for name in ABOUT:
            if name in about["values"]:
                setattr(self, name, about["values"][name])
        check_rules(self.RULES)
        self.HONEST = move(about["honest"])
        self.EXAMPLES = {rule: [move(one) for one in group] for rule, group in about["examples"].items()}
        self.WALLS = about["walls"]
        self.Strategy = type("Strategy", (), {"parse": staticmethod(
            lambda data: move(self.ask("parse", data=base64.b64encode(data).decode())))})
        self.Runner = lambda round_id, block_hash, rule: Runner(self, [round_id, block_hash, rule])

    def unchanged(self):
        if fingerprint(self.folder) != self.digest:
            self.stop()
            raise Lost(f"the files of {self.folder} changed after this validator started, restart it")

    def start(self):
        self.unchanged()
        for idle in Cell.running[:1 - MOST or None]:
            idle.stop()
        # Windows needs the first of these to start Python at all, and a set has the same order everywhere with the second.
        # Nothing else of ours goes in.
        environment = {name: os.environ[name] for name in ("SYSTEMROOT",) if name in os.environ} | {"PYTHONHASHSEED": "0"}
        self.asked = 0
        self.process = subprocess.Popen(
            [sys.executable, "-P", "-s", "-B", "-c", START, str(ROOT), str(self.folder), *self.needs], cwd=ROOT, env=environment,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def stop(self):
        process, self.process = self.process, None
        if self in Cell.running:
            Cell.running.remove(self)
        if process:
            process.kill()
            process.wait()
            process.stdout.close()
            with suppress(OSError):  # a question that it never read
                process.stdin.close()

    def ask(self, what, **about):
        """One question, one answer with the same number. An error in the pack comes back as the same kind of error."""
        if self.process is None:
            self.start()
        else:
            Cell.running.remove(self)
        Cell.running.append(self)
        self.asked += 1
        late = Timer(self.patience, self.process.kill)
        late.daemon = True
        late.start()
        try:
            self.process.stdin.write(json.dumps({"what": what, "number": self.asked, **about}).encode() + b"\n")
            self.process.stdin.flush()
            line = self.process.stdout.readline(LONGEST)
        except OSError:
            line = b""
        finally:
            late.cancel()
        try:
            number, kind, value = json.loads(line) if line.endswith(b"\n") else (None, None, None)
        except (ValueError, TypeError, RecursionError):
            number = None
        if number != self.asked:  # it ended, or something in it wrote to our pipe, and then no later answer is safe
            self.stop()
            raise Lost(f"{self.__name__} ended or gave no answer in {self.patience} s")
        # What a round makes of an error depends on the kind: is it the file, or is this machine short of something?
        if known := {one.__name__: one for one in KINDS}.get(kind):
            self.stop()  # whoever asks again gets a process with nothing in its memory
            raise known(str(value))
        if kind != "answer":
            raise ValueError(str(value))
        return value


KINDS = MemoryError, OSError, NoWalls  # errors that are not about the file, and stay what they are on the way out


class Runner:
    def __init__(self, cell, world):
        self.cell, self.world = cell, world
        answer = cell.ask("world", world=world)
        cell.unchanged()  # a pack may read its files as late as now
        self.seeds, self.twin = [str(seed) for seed in answer["seeds"]], result(answer["twin"])

    def evaluate(self, strategy):
        return result(self.cell.ask("evaluate", world=self.world, strategy=asdict(strategy)))


def result(answer):
    gains, cost = answer
    if len(gains) < 4 or not all(type(one) in (int, float) and isfinite(one) for one in (*gains, 1 if cost is None else cost)):
        raise ValueError("the pack did not answer with numbers")
    return Result(gains, cost)


def check_rules(rules):
    """Rounds follow a rule to its fix and to the fix of that one, so every such line has to end."""
    if not isinstance(rules, dict) or not all(NAME.fullmatch(name) for name in rules):
        raise ValueError("RULES names each rule in up to 64 letters, digits and underscores")
    for rule in rules:
        line = [rule]
        while (fix := rules[line[-1]]) is not None:
            if not isinstance(fix, str) or fix not in rules or fix in line:
                raise ValueError(f"in RULES, {line[-1]} is fixed by {fix}, which is no later rule")
            line.append(fix)


def move(values):
    """A strategy as the pack read it. Rounds only save it and give it back."""
    if len(values) > FIELDS:
        raise ValueError(f"a strategy with {len(values)} fields")
    json.dumps(values, allow_nan=False)  # or the ledger could not be saved
    return shape(tuple(values))(**values)


@lru_cache(maxsize=64)
def shape(names):
    return make_dataclass("Move", names)


# From here on: what runs inside.

# A file that is not there, or that a wall keeps away, is missing on every machine. Other errors of this kind, for example
# too many open files, are this machine's own trouble, and then the validator has to stop instead of judging anybody.
PACKS_FAULT = FileNotFoundError, PermissionError, NotADirectoryError, IsADirectoryError

def work(folder, *needs):
    """Answer questions about one pack until the other side goes away."""
    questions, answers = os.fdopen(os.dup(0), "rb"), os.fdopen(os.dup(1), "wb")
    nothing = os.open(os.devnull, os.O_RDWR)
    for number in (0, 1):  # so whatever the pack prints is not an answer
        os.dup2(nothing, number)
    walls, pack, broken = [], None, None
    try:
        walls = confine(Path(folder))
        if missing := set(needs) - set(walls):  # said here, before any code of the pack runs
            raise NoWalls(f"this system cannot hold a pack, it has no wall for: {', '.join(sorted(missing))}. Use Linux on x86-64 "
                          "with Landlock")
        sys.pycache_prefix = NOWHERE
        pack = load(folder)
    except (Exception, SystemExit) as error:
        broken = error
    world = lru_cache(maxsize=WORLDS)(lambda *args: pack.Runner(*args))

    def about():
        return {"values": {name: getattr(pack, name) for name in ABOUT if hasattr(pack, name)}, "walls": walls,
                "honest": asdict(pack.HONEST),
                "examples": {rule: [asdict(one) for one in group] for rule, group in pack.EXAMPLES.items()}}

    def numbers(result):
        return result.gains, result.relative_cost

    def start(asked):
        runner = world(*asked["world"])
        return {"seeds": runner.seeds, "twin": numbers(runner.twin)}

    def evaluate(asked):
        strategy = pack.Strategy.parse(json.dumps(asked["strategy"]).encode())
        return numbers(world(*asked["world"]).evaluate(strategy))

    known = {"about": lambda asked: about(), "world": start, "evaluate": evaluate,
             "parse": lambda asked: asdict(pack.Strategy.parse(base64.b64decode(asked["data"])))}
    for line in questions:
        asked = json.loads(line)
        try:
            if broken:
                raise broken
            answer = json.dumps([asked["number"], "answer", known[asked["what"]](asked)])
        except (Exception, SystemExit) as error:
            kind = "ValueError"
            if not isinstance(error, PACKS_FAULT):
                kind = next((kind.__name__ for kind in KINDS if isinstance(error, kind)), kind)
            answer = json.dumps([asked["number"], kind, f"{type(error).__name__}: {error}"[:300]])
        answers.write(answer.encode() + b"\n")
        answers.flush()


def confine(folder, guard=True):
    """Put up every wall that this system has, before any code of the pack runs. Returns their names."""
    walls = []
    readable = [folder, ROOT / "loophole", SHARED.parent, *map(Path, (sys.base_prefix, sys.prefix)),
                *(Path(path) for path in sys.path if path.endswith(("site-packages", "dist-packages")))]
    if sys.platform == "linux":
        import resource
        from .walls import files, system_calls
        for limit, most in ((resource.RLIMIT_AS, MEMORY), (resource.RLIMIT_FSIZE, 0), (resource.RLIMIT_CORE, 0),
                            (resource.RLIMIT_NOFILE, 64)):
            resource.setrlimit(limit, (most, most))
        walls.append("limits")
        if files([*readable, *map(Path, ("/usr/lib", "/lib", "/lib64", "/etc/ld.so.cache", "/usr/share/zoneinfo"))]):
            walls.append("files")
        if platform.machine() == "x86_64":
            system_calls()
            walls.append("system calls")
    if guard:
        Guard(readable, block_reads=True, pack=folder).on = True
        walls.append("guard")
    return walls


# What a pack must leave alone. Everything it does is seen through Python's audit events.
TOUCHES = ("socket.", "subprocess.", "shutil.", "urllib.", "http.", "ftplib.", "smtplib.", "winreg.", "_winapi.",
           "ctypes.", "os.system", "os.exec", "os.fork", "os.posix_spawn", "os.spawn", "os.startfile", "os.remove",
           "os.rename", "os.mkdir", "os.rmdir", "os.link", "os.symlink", "os.truncate", "os.chmod", "os.kill")


class Guard:
    """Record and block network, writes and processes. Reads outside of what is `readable` are recorded, or blocked too."""

    def __init__(self, readable, block_reads=False, pack=None):
        self.on, self.seen, self.block_reads = False, {}, block_reads
        self.pack = pack and Path(os.path.realpath(pack))
        self.readable = [Path(os.path.realpath(path)) for path in readable]
        sys.addaudithook(self.hook)

    def hook(self, event, args):
        if not self.on:
            return
        if event.startswith(TOUCHES):
            self.block(f"{event} {args[-1] if args else ''}")
        elif event == "sqlite3.connect" and args[0] != ":memory:":
            self.block(f"opens the database {args[0]}")
        elif event == "open" and isinstance(args[0], (str, bytes)):
            name, mode, flags = args
            if set(mode or "") & set("wax+") or (flags or 0) & (os.O_WRONLY | os.O_RDWR):
                self.block(f"writes {os.fsdecode(name)}")
            path = Path(os.path.realpath(os.fsdecode(name)))
            if self.pack and compiled(path) and path.is_relative_to(self.pack):
                self.block(f"reads {path}, which is not part of the pack's hash")
            if not any(path.is_relative_to(root) for root in self.readable):
                if self.block_reads:
                    self.block(f"reads {path}")
                self.seen[f"reads {path}"] = True

    def block(self, what):
        self.seen[what] = True
        raise PermissionError(f"blocked: {what}")
