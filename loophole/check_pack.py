"""Check that a target pack is something validators can agree on.

    python -m loophole.check_pack taoshi_sn8
    python -m loophole.check_pack path/to/my_rule
    python -m loophole.check_pack path/to/my_rule --ledger runs/ledger.json

It runs the pack in two processes that differ in everything that should not matter: clock, time
zone, environment, working directory, hash seed, global random seed and the order of the work.
It loads the pack behind the walls of `cell.py`, but it cannot vouch for a pack that is written to fool it: such a
pack could print a clean report. It finds mistakes. Whether the code is honest, a person has to read.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
import datetime
import faulthandler
from hashlib import sha1
from itertools import islice
import json
from math import isfinite
import os
from pathlib import Path
import random
import re
from statistics import fmean
import subprocess
import sys
from tempfile import gettempdir
import time
from typing import NamedTuple

from targets.common import world_seeds
from .cell import KERNEL, NOWHERE, Cell, Guard, Lost, check_rules, confine
from .packs import (MAX_FILE, MIN_GAIN, REFUSED, SHARED, TARGETS, TEMPLATE, compiled, find, fingerprint, flaws_of, index, live_subnet,
                    load, normal, privacy)

BLOCKS = [f"check-block-{number}" for number in range(3)]
LIMIT = 5.0  # seconds of processor time to build the worlds, and to replay one strategy
HANG = 6     # times that in real time, and the process is stopped
KEEPS = 0.95  # of its G has a file to keep once a flaw is put back. The ordinary miner may earn a little more there
WHOLE = 1800  # seconds for one of the two processes, in case the pack turns that off
SUBJECTS = ("loads", "files", "rules", "ordinary work", "worlds", "flaws", "strategies", "real code", "speed", "isolated")
NEEDED = ("RULES", "VENDORED", "Strategy", "HONEST", "EXAMPLES", "Runner")
PLACEHOLDER = "REPLACE THIS"
NOT_CHECKED = """Not checked, because only a person can: whether the ordinary miner is what miners really do, whether
the costs are right, whether the simulated part is fair, whether a fix in RULES is the one the team really
runs, and whether the recorded hashes are the ones GitHub shows for the commits in SOURCE.md."""


class Line(NamedTuple):
    status: str   # PASS, FAIL, or NOTE for something a person should look at
    subject: str
    reason: str
    fix: str = ""


class Problem(Exception):
    def __init__(self, reason, fix):
        super().__init__(reason)
        self.reason, self.fix = reason, fix


def watch_clock(folder, shift):
    """Move the clock by `shift` seconds and remember which lines of the pack read it."""
    seen = {}

    def note():
        frame = sys._getframe(2)
        if Path(frame.f_code.co_filename).is_relative_to(folder):
            seen[f"{Path(frame.f_code.co_filename).name} line {frame.f_lineno} reads the clock"] = True

    def moved(real, unit):
        def read():
            note()
            return real() + type(real())(shift * unit)
        return read

    class Datetime(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            note()
            return super().now(tz) + datetime.timedelta(seconds=shift)

        @classmethod
        def utcnow(cls):
            note()
            return cls.now(datetime.UTC).replace(tzinfo=None)

        @classmethod
        def today(cls):
            note()
            return cls.now()

    class Date(datetime.date):
        @classmethod
        def today(cls):
            note()
            return super().today() + datetime.timedelta(seconds=shift)

    for name in ("time", "monotonic", "perf_counter", "process_time"):
        for full, unit in ((name, 1), (name + "_ns", 10 ** 9)):
            setattr(time, full, moved(getattr(time, full), unit))
    datetime.datetime, datetime.date = Datetime, Date
    return seen


# Strategy files nobody honest would send.

def leaves(value, path=()):
    """Every place in a strategy, containers included."""
    if path:
        yield path, value
    if isinstance(value, (dict, list)):
        for key, item in value.items() if isinstance(value, dict) else enumerate(value):
            yield from leaves(item, (*path, key))


def put(value, path, new):
    """A copy of `value` with one place changed."""
    if not path:
        return new
    changed = value.copy()
    changed[path[0]] = put(value[path[0]], path[1:], new)
    return changed


def malformed(plain):
    """Yield (what is wrong, file). A pack must refuse every one of these."""
    text = json.dumps(plain)
    for name, data in (("an empty file", b""), ("bytes that are not text", b"\xff"), ("broken JSON", text.encode() + b"}"),
                       ("4096 open brackets", b"[" * MAX_FILE), ("null", b"null"), ("a list", b"[]"),
                       ("an extra field", json.dumps({**plain, "extra": 1}).encode())):
        yield name, data
    for field in plain:
        yield f"no {field}", json.dumps({key: value for key, value in plain.items() if key != field}).encode()
    for path, value in leaves(plain):
        wrong = [None, float("nan"), float("inf"), float("-inf"), True, [], {}]
        wrong += [str(value)] if isinstance(value, (int, float)) else [5]
        wrong += [float(value)] if type(value) is int else []
        for new in wrong:
            if type(new) is not type(value) or new != new or new in (float("inf"), float("-inf")):
                yield f"{'.'.join(map(str, path))} = {json.dumps(new)}", json.dumps(put(plain, path, new)).encode()


def extreme(plain):
    """Yield (place, files that grow). A pack may refuse them or score them, but fast and as a number."""
    for path, value in leaves(plain):
        where = ".".join(map(str, path))
        if type(value) in (int, float):
            for sign in (1, -1):
                yield where, [(f"{where} = {'-' * (sign < 0)}1e{power}", put(plain, path, type(value)(sign * 10 ** power)))
                              for power in (0, 1, 2, 3, 4, 5, 6, 9, 18, 300 if type(value) is float else 400)]
        elif isinstance(value, (str, list)) and value:
            room = (MAX_FILE - len(json.dumps(plain))) // len(json.dumps(value))
            yield where, [(f"{where} repeated {times} times", put(plain, path, value * times))
                          for times in (10, 100, 1000) if times <= room]


# The checks. Each returns what it found, or raises Problem.

class Checks:
    def __init__(self, folder, limit, say):
        self.folder, self.limit, self.say = folder, limit, say
        self.slowest_build = self.slowest_replay = (0.0, "")
        self.runners, self.worlds = {}, {}
        self.clock = time.process_time  # the real one, before watch_clock moves it. A busy machine does not count

    def timed(self, what, action):
        """Run one step under a hard stop, so a pack that hangs is reported instead of waited for."""
        self.say({"now": what})
        faulthandler.dump_traceback_later(self.limit * HANG, exit=True)
        start = self.clock()
        try:
            return action(), self.clock() - start
        finally:
            faulthandler.cancel_dump_traceback_later()

    def runner(self, block, rule):
        """Built once per block and rule, as a validator does for all files of a round."""
        if (block, rule) not in self.runners:
            what = f"building the worlds of {rule}"
            self.runners[block, rule], seconds = self.timed(what, lambda: self.pack.Runner("check", block, rule))
            self.slowest_build = max(self.slowest_build, (seconds, what))
        return self.runners[block, rule]

    def replay(self, runner, strategy, what=None):
        what = what or f"replaying {strategy.name!r}"
        result, seconds = self.timed(what, lambda: runner.evaluate(strategy))
        self.slowest_replay = max(self.slowest_replay, (seconds, what))
        gains = result.gains
        if len(gains) != 20 or not all(isinstance(gain, (int, float)) and isfinite(gain) for gain in gains):
            raise Problem(f"{what} does not give 20 finite numbers", "evaluate() returns Result with one G per world")
        if result.lower_bound != sorted(gains)[3]:
            raise Problem(f"{what}: lower_bound is not the fourth-lowest world", "Use Result from targets/common.py")
        return result

    def loads(self):
        before = set(sys.modules)
        self.pack, _ = self.timed("importing pack.py", lambda: load(self.folder))
        missing = [name for name in NEEDED if not hasattr(self.pack, name)]
        if missing:
            raise Problem(f"pack.py has no {', '.join(missing)}", f"Copy the shape of targets/{TEMPLATE}/pack.py")
        for rule in self.pack.RULES:
            self.runner(BLOCKS[0], rule)
        own = ("targets", "loophole", "__mp_main__")
        left = {name.partition(".")[0] for name in set(sys.modules) - before} - set(sys.stdlib_module_names) - set(own)
        if left:
            raise Problem(f"needs or leaves behind modules outside the standard library: {', '.join(sorted(left))}",
                          "Load upstream files with load_files() and pass stand-ins for their imports as stubs")
        return f"rules: {', '.join(self.pack.RULES)}"

    def files(self):
        problems = []
        text = {path: normal(path).decode("utf-8", "replace") for path in sorted(self.folder.rglob("*"))
                if path.is_file() and not compiled(path)}
        names = {path.relative_to(self.folder).as_posix(): path for path in text}
        marked = [name for name, path in names.items() if PLACEHOLDER in text[path]]
        if marked and self.folder != TARGETS / TEMPLATE:
            problems.append(f"{PLACEHOLDER} is still in {', '.join(marked)}")
        cited = "\n".join(text[path] for path in names.values() if path.name == "SOURCE.md")
        if not re.search(r"https://\S+", cited) or not re.search(r"\b[0-9a-f]{7,40}\b", cited):
            problems.append("no SOURCE.md with a link and a commit id")
        if not any(path.name.startswith("LICENSE") for path in names.values()):
            problems.append("no LICENSE")
        for name in sorted({*self.pack.VENDORED, *(name for name in names if name.endswith(".py"))} - {"pack.py"}):
            data = normal(names[name]) if name in names else None
            blob = sha1(b"blob %d\0" % len(data) + data).hexdigest() if data is not None else "missing"
            if self.pack.VENDORED.get(name) != blob:
                problems.append(f"{name} is {blob}, VENDORED says {self.pack.VENDORED.get(name, 'nothing')}")
        if problems:
            raise Problem("; ".join(problems), "Restore the file from its commit. Record a hash only for a file you "
                                               "copied unchanged: `git hash-object <file>`")
        return f"{len(self.pack.VENDORED)} rule files match their recorded hashes, source and license are named"

    def rules(self):
        pack, rules, flaws = self.pack, self.pack.RULES, getattr(self.pack, "FLAWS", {})
        try:
            check_rules(rules)
        except ValueError as error:
            raise Problem(str(error), "Add the fixed rule to RULES, and let the last one have the fix None") from error
        for rule in {*flaws, *pack.EXAMPLES}:
            if not rules.get(rule):
                raise Problem(f"FLAWS or EXAMPLES lists {rule}, which has no fix in RULES", "Name its fix in RULES")
        for rule, versions in flaws.items():
            if not versions:
                raise Problem(f"FLAWS of {rule} is empty", "Name its flaws, or leave the rule out if it has one")
            taken = {rules[rule], *([rule] if len(versions) > 1 else [])}  # a rule with one flaw is its own open version
            if len(set(versions.values()) - taken) < len(versions):
                raise Problem(f"FLAWS of {rule} needs a separate rule for each flaw",
                              "Each version leaves one flaw open and fixes all others")
            for open_rule in versions.values():
                try:
                    self.runner(BLOCKS[0], open_rule)
                except Exception as error:
                    raise Problem(f"FLAWS names {open_rule}, which does not run: {error!r}",
                                  "Teach Runner this version of the rule") from error
        try:
            others, mine = [load(folder) for folder in find() if folder != self.folder], set(pack.VENDORED.values())
            # One with the same upstream files is an older version of this pack, and may have the same rules.
            index([*(other for other in others if not mine & set(other.VENDORED.values())), pack])
        except Exception as error:
            raise Problem(f"does not fit next to the other packs: {error}", "Give each rule its own name") from error
        try:
            key, embargo = privacy(pack)
            live_subnet(pack)
            if key:
                from .private import owner_copy
                owner_copy(key, bytes(32), b"{}")
        except Exception as error:
            raise Problem(f"OWNER_KEY, EMBARGO or SUBNET does not work: {error}",
                          "Make a key with loophole.private.new_key(), and `pip install pynacl`") from error
        if key and live_subnet(pack) is None:
            self.say(Line("NOTE", "rules", "it has an OWNER_KEY and no SUBNET, so anybody may list it and only the owner of that "
                          "key reads what miners send", "If the rule is live, name its subnet. If you review this pack and "
                          "know the rule from a live subnet, refuse it")._asdict())
        apart = f", with {sum(map(len, flaws.values()))} flaws told apart" if flaws else ""
        return f"{len(rules)} rules, {sum(map(bool, rules.values()))} of them fixed by another{apart}" + (
            f". For {embargo} cycles only the team can read a finding" if key else "")

    def versions(self):
        """Every rule a validator may have to run, once: the public ones and those with a single flaw open."""
        flaws = getattr(self.pack, "FLAWS", {})
        return [*dict.fromkeys([*self.pack.RULES, *(rule for versions in flaws.values() for rule in versions.values())])]

    def strategies(self):
        """The ordinary miner, the examples, and a few that the reference miner would try."""
        pack = self.pack
        tried = [pack.HONEST, *(strategy for group in pack.EXAMPLES.values() for strategy in group)]
        if hasattr(pack, "candidates"):
            tried += self.timed("listing candidates()", lambda: list(islice(pack.candidates(), 3)))[0]
        elif hasattr(pack, "sample"):
            tried += [pack.sample(random.Random(number)) for number in range(3)]
        return tried

    def replays(self, backwards):
        """Gains of every strategy under every rule. Another process does the same in the other order."""
        jobs = [(BLOCKS[0], rule) for rule in self.versions()]
        tried, gains = list(enumerate(self.strategies())), {}
        for block, rule in reversed(jobs) if backwards else jobs:
            runner, done = self.runner(block, rule), self.worlds.get((block, rule), [])
            for number, strategy in reversed(tried) if backwards else tried:
                gains[f"{block} {rule} {number} {strategy.name}"] = (
                    done[number] if number < len(done) else self.replay(runner, strategy).gains)
        return gains

    def ordinary_work(self):
        self.lows, spread, drift, twins = {}, [], [], []
        examples = [(rule, strategy) for rule, group in self.pack.EXAMPLES.items() for strategy in group]
        for block in BLOCKS:
            earned = {}
            for rule in self.versions():
                runner = self.runner(block, rule)
                if runner.seeds != world_seeds("check", block):
                    raise Problem("runner.seeds are not world_seeds(round_id, block_hash)", "Use world_seeds()")
                spread += self.replay(runner, self.pack.HONEST).gains
                twins.append(runner.twin.gains == spread[-20:])
                earned[rule] = getattr(runner, "honest", None)
                self.worlds[block, rule] = [spread[-20:]]
                for number, (owner, strategy) in enumerate(examples):
                    result = self.replay(runner, strategy)
                    self.worlds[block, rule].append(result.gains)
                    self.lows.setdefault((rule, number), []).append(result.lower_bound)
            drift += [(fmean(earned[fix]) / fmean(earned[rule]), rule)
                      for rule, fix in self.pack.RULES.items() if fix and earned[rule] and earned[fix]]
        if min(spread) < 0.9 or max(spread) > 1.1:
            raise Problem(f"G is between {min(spread):.2f} and {max(spread):.2f} in {len(spread)} worlds, not near 1",
                          "G is reward per cost over the ordinary miner's reward per cost in the same world")
        if not all(twins):
            raise Problem("runner.twin is not the ordinary miner's own result", "twin = evaluate(HONEST)")
        for change, rule in drift:
            if not 0.9 <= change <= 1.1:
                self.say(Line("NOTE", "ordinary work", f"it earns {change:.2f} times as much once {rule} is fixed",
                              "Either the fix changes pay for everybody, or your ordinary miner uses the flaw")._asdict())
                break
        compared = "" if drift else ". Its pay before and after a fix was not compared: no fix, or no runner.honest"
        return f"G is between {min(spread):.2f} and {max(spread):.2f} in {len(spread)} worlds{compared}"

    def different_worlds(self):
        for rule in self.versions():
            seen = [json.dumps([getattr(self.runners[block, rule], "honest", None), self.worlds[block, rule]])
                    for block in BLOCKS]
            earned = getattr(self.runners[BLOCKS[0], rule], "honest", None)
            if len(set(seen)) < len(BLOCKS) or earned and len(set(earned)) == 1:
                raise Problem(f"{rule} gives the same worlds for different blocks or seeds",
                              "Draw everything random in a world from the Random(seed) of that world")
        return f"{len(BLOCKS)} blocks gave {len(BLOCKS)} different sets of worlds"

    def flaws(self):
        pack, found, shown = self.pack, [], []
        examples = [(rule, strategy.name) for rule, group in pack.EXAMPLES.items() for strategy in group]
        for rule, fix in pack.RULES.items():
            if not fix:
                continue
            versions = flaws_of(pack, rule)
            mine = [number for number, (owner, _) in enumerate(examples) if owner == rule]
            step, closed_later = fix, []
            while step:
                closed_later += [number for number, (owner, _) in enumerate(examples) if owner == step]
                step = pack.RULES[step]
            for number in mine:
                if max(self.lows[fix, number]) >= MIN_GAIN:
                    raise Problem(f"{examples[number][1]!r} still scores {max(self.lows[fix, number]):.2f} after the "
                                  f"fix {fix}", "Point RULES at the version that really closes it")
            for flaw, open_rule in versions.items():
                others = set(versions.values()) - {open_rule}
                alone = [number for number in mine if min(*self.lows[rule, number], *self.lows[open_rule, number])
                         >= MIN_GAIN > max((low for other in others for low in self.lows[other, number]), default=0)]
                if not alone:
                    scores = ", ".join(f"{examples[n][1]!r} {min(self.lows[open_rule, n]):.2f}" for n in mine)
                    raise Problem(f"no example shows {flaw!r} and nothing else (lowest scores with only it open: "
                                  f"{scores or 'no examples'})", f"Add a strategy to EXAMPLES that reaches {MIN_GAIN} "
                                                                 "on every block through this flaw alone")
                # Without FLAWS that version is the rule as it was, and a flaw that only its fix opened is not in there.
                # If a file that beats the fixed version earns less in this one, more than the other flaws is closed in it.
                lost = next(((number, low, fixed) for number in closed_later
                             for low, fixed in zip(self.lows[open_rule, number], self.lows[fix, number])
                             if fixed >= MIN_GAIN and low < max(MIN_GAIN, KEEPS * fixed)), None)
                if lost and open_rule != rule:
                    number, low, fixed = lost
                    raise Problem(f"{examples[number][1]!r} shows a flaw that only a later fix closes, and scores {low:.2f} in "
                                  f"{open_rule}, the version for {flaw!r}, but {fixed:.2f} in {fix}",
                                  f"That version is {fix} with only this one flaw put back. Leave open in it what {fix} leaves open")
                best = max(alone, key=lambda number: min(self.lows[open_rule, number]))
                shown.append((rule, flaw, open_rule, best))
                found.append(f"{flaw!r}: {examples[best][1]!r} scores {min(self.lows[open_rule, best]):.2f}, "
                             f"and {max(self.lows[fix, best]):.2f} after the fix")
        for rule, flaw, open_rule, best in shown:
            line = [rule]
            while pack.RULES[line[-1]]:
                line.append(pack.RULES[line[-1]])
            for number, (owner, name) in enumerate(examples):
                if owner in line or max(self.lows[owner, best]) >= MIN_GAIN:
                    continue  # the flaw is still open there
                later = [max(lows) for lows in zip(*(self.lows[version, number] for version in line[1:]))]
                if all(low - (left - 1 if left >= MIN_GAIN else 0) >= MIN_GAIN for low, left in zip(self.lows[open_rule, number], later)):
                    self.say(Line("NOTE", "flaws", f"the example {name!r} of {owner} also uses {flaw!r} of {rule}, which {owner} does "
                                  "not have", f"Leave only what works on {owner}. Else its flaw does not count as a new one")._asdict())
        return "; ".join(found) or "no fixed flaw listed, so nothing to show"

    def try_file(self, runner, what, data):
        """What a round does with a stranger's file. None means refused."""
        try:
            strategy, _ = self.timed(f"reading {what}", lambda: self.pack.Strategy.parse(data))
            return self.replay(runner, strategy, f"replaying a file with {what}")
        except REFUSED:
            return None

    def strict(self):
        """Files are data from strangers: read them strictly, and never let one stop a round."""
        problems, tried, high = [], 0, (0.0, "")
        closed = next(rule for rule, fix in self.pack.RULES.items() if not fix)
        runner = self.runner(BLOCKS[0], closed)
        for strategy in self.strategies():
            data = json.dumps(asdict(strategy), allow_nan=False).encode()
            again = self.pack.Strategy.parse(data)
            if len(data) > MAX_FILE or again != strategy:
                changed = [key for key, value in asdict(strategy).items() if asdict(again)[key] != value]
                problems.append(f"{strategy.name!r} does not survive saving and reading: {', '.join(changed)}")
        plain = json.loads(json.dumps(asdict(self.pack.HONEST)))
        groups = [("must be refused", [item]) for item in malformed(plain)]
        groups += [("", [(name, json.dumps(new).encode()) for name, new in files]) for _, files in extreme(plain)]
        for must, files in groups:
            for what, data in files:
                tried += 1
                start = self.clock()
                try:
                    result = self.try_file(runner, what, data)
                except Exception as error:
                    problems.append(f"{what} would stop the round: {getattr(error, 'reason', repr(error))}")
                    break
                if result and must:
                    problems.append(f"{what} is accepted")
                elif result:
                    high = max(high, (result.lower_bound, what))
                if self.clock() - start > self.limit:
                    problems.append(f"{what} takes {self.clock() - start:.0f} s")
                    break  # the next size would be ten times worse
        if problems:
            raise Problem("; ".join(problems[:6]), "Check every field in Strategy.__post_init__: exact type, then range. "
                                                   "Raise ValueError")
        if high[0] >= MIN_GAIN:
            self.say(Line("NOTE", "strategies", f"a file with {high[1]} scores {high[0]:.2f} on {closed}, which has no "
                          "known fix", "Either this is a real flaw, or Strategy allows what no miner can do")._asdict())
        return f"{tried} broken or extreme files were refused or scored without trouble"

    def real_code(self):
        """The mistake we made with REAX: a simplified copy of the rule made a claim look good."""
        ran, watch = set(), sys.monitoring

        def started(code, offset):
            ran.add(code.co_filename)
            return watch.DISABLE  # one report per function is enough, and keeps this fast

        watch.use_tool_id(watch.PROFILER_ID, "check_pack")
        watch.register_callback(watch.PROFILER_ID, watch.events.PY_START, started)
        for rule in self.pack.RULES:
            runner, strategy = self.runner(BLOCKS[0], rule), self.strategies()[-1]
            watch.set_events(watch.PROFILER_ID, watch.events.PY_START)
            try:
                runner.evaluate(strategy)
            finally:
                watch.set_events(watch.PROFILER_ID, 0)
        watch.free_tool_id(watch.PROFILER_ID)
        used = sorted(name for name in self.pack.VENDORED if str(self.folder / name) in ran)
        if not used:
            raise Problem("the recorded rule files never run while a strategy is scored",
                          "Call the target's own functions. A simplified copy can invent a gain")
        return f"scoring runs {', '.join(used)}"

    def speed(self):
        for limit, (seconds, what) in ((self.limit, self.slowest_build), (self.limit, self.slowest_replay)):
            if seconds > limit:
                raise Problem(f"{what} took {seconds:.1f} s, the limit is {limit:.0f} s",
                              "Use fewer or smaller worlds, or lower the largest strategy you accept")
        return f"worlds built in {self.slowest_build[0]:.2f} s, slowest replay {self.slowest_replay[0]:.2f} s"


def child(folder, limit, second):
    """Runs in its own process and writes one JSON object per line."""
    pipe, sys.stdout = sys.stdout, sys.stderr  # a pack that prints must not mix with the report

    def say(item):
        print(json.dumps(item), file=pipe, flush=True)

    sys.pycache_prefix = NOWHERE
    checks = Checks(folder, limit, say)
    if second:
        random.seed(1)
    dice = random.getstate()
    clock = watch_clock(folder, 1000 * 86400 + 4321.5 if second else 0)
    walls = confine(folder, guard=False)  # the kernel blocks what our own guard only sees
    guard = Guard([folder, SHARED, Path(__file__).parent, sys.base_prefix, sys.prefix], pack=folder)

    def run(subject, action, private=False):
        guard.on = not private
        try:
            result = action()
        except Problem as problem:
            line = Line("FAIL", subject, problem.reason, problem.fix)
        except Exception as error:
            line = Line("FAIL", subject, f"{type(error).__name__}: {error}", "Run the pack's own tests, then try again")
        else:
            return result
        finally:
            guard.on = False
        say(line._asdict())

    def step(subject, action, **options):
        result = run(subject, action, **options)
        if result is not None:
            say(Line("PASS", subject, result)._asdict())
        return result is not None

    if second:
        if run("loads", checks.loads) is not None:
            say({"gains": run("repeatable", lambda: checks.replays(True))})
        return
    if step("loads", checks.loads):
        step("files", checks.files)
        if step("rules", checks.rules, private=True) and step("ordinary work", checks.ordinary_work):
            step("worlds", checks.different_worlds)
            step("flaws", checks.flaws)
            step("strategies", checks.strict)
            step("real code", checks.real_code)
            step("speed", checks.speed)
            gains = run("repeatable", lambda: checks.replays(False))
            say({"gains": gains, "hints": [*clock, *["uses the global random state"] * (random.getstate() != dice)]})
    if guard.seen:
        say(Line("FAIL", "isolated", "; ".join(list(guard.seen)[:5]),
                 "A pack reads its own folder and nothing else. Replace network calls with recorded data")._asdict())
    else:
        say(Line("PASS", "isolated", "no network, no writes, no processes, no reads outside the pack")._asdict())
        if not second and not set(KERNEL) <= set(walls):
            say(Line("NOTE", "isolated", "this kernel does not hold a pack, only Python does",
                     "Read a stranger's pack before you check it here, or check it on Linux on x86-64 with Landlock")._asdict())


def start(folder, limit, second):
    """Run one of the two processes. Returns what it said and how it ended."""
    env = {"PYTHONPATH": str(TARGETS.parent), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}
    if second:
        env |= {name: os.environ[name] for name in ("SYSTEMROOT", "PATH") if name in os.environ}
    else:
        env = {**os.environ, **env}
    env |= {"PYTHONHASHSEED": str(int(second)), "TZ": "AAA-9" if second else "UTC0"}
    command = [sys.executable, "-P", "-m", "loophole.check_pack", str(folder),
               "--limit", str(limit), "--child", str(int(second))]
    try:
        done = subprocess.run(command, env=env, cwd=gettempdir() if second else TARGETS.parent, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, encoding="utf-8", timeout=WHOLE)
    except subprocess.TimeoutExpired:
        done = subprocess.CompletedProcess(command, 1, "", f"no end in {WHOLE} s")
    said = [json.loads(line) for line in done.stdout.splitlines()]
    return said, done


def check(folder, limit=LIMIT):
    """All lines for one pack. It is sound if none of them is a FAIL."""
    folder = Path(folder).resolve()
    with ThreadPoolExecutor(2) as pool:
        (first, one), (second, two) = pool.map(lambda second: start(folder, limit, second), (False, True))
    lines = [Line(**item) for item in first if "status" in item]
    for said, done in ((first, one), (second, two)):
        if done.returncode:
            at = [item["now"] for item in said if "now" in item]
            lines.append(Line("FAIL", "strategies" if "file with" in at[-1] else "speed",
                              f"stopped while {at[-1]}: no answer in {limit * HANG:.0f} s or the process died. "
                              + "".join(done.stderr.splitlines()[-1:]),
                              "Bound every number a strategy can hold, and the size of a world") if at else
                         Line("FAIL", "loads", done.stderr[-300:], "Run the command again"))
            return lines
    gains, again = ([item for item in said if "gains" in item] for said in (first, second))
    if gains and gains[0]["gains"] and not (again and again[0]["gains"] == gains[0]["gains"]):
        hints = gains[0]["hints"] or ["maybe the order of a set, the environment, or state kept between two strategies"]
        failed = [item["reason"] for item in second if item.get("status") == "FAIL"]
        lines.append(Line("FAIL", "repeatable", "; ".join(["two processes differ on the same block", *failed, *hints]),
                          "Take every random number from the seed of its world, and keep nothing between replays"))
    elif gains and gains[0]["gains"]:
        lines.append(Line("PASS", "repeatable", f"two processes agree on {len(gains[0]['gains'])} replays, digit by digit"))
    said = {line.subject for line in lines}
    if not any(line.status == "FAIL" for line in lines) and (missing := [name for name in (*SUBJECTS, "repeatable") if name not in said]):
        lines.append(Line("FAIL", missing[0], "the check ended before it said anything about this",
                          "A pack must not end the process that runs it"))
    return lines


STUCK = "REFUSE THIS PACK. It builds no worlds for the claim of"


def readings(pack, ledger):
    """What a new pack makes of every file that waits for one, oldest first.

    A pack decides what a file means, and whoever writes it has seen them all. So look here before you accept
    it: a file that said nothing when it was sent must not turn into a finding that somebody else sent later,
    and a pack must not call a flaw fixed that the team's real rule still has.

    It must also build the worlds of every claim. One that it cannot judge is not known to hold any flaw of this pack,
    so somebody could be paid for the same flaw again.
    """
    from .validator import Attribution
    lines, worlds = [], Attribution(pack).find_worlds
    for claim in ledger:
        if claim["pack"] not in pack.RULES:
            continue
        where = worlds(claim["pack"], claim["round_id"], claim["block_hash"])
        if where is None:
            lines.append(f"{STUCK} {claim['hotkey']} at block {claim['block']}")
            continue
        if claim.get("waits"):
            rule = claim["pack"]
            while pack.RULES[rule]:
                rule = pack.RULES[rule]
            try:
                strategy = pack.Strategy.parse(json.dumps(claim["strategy"]).encode())
                gain = pack.Runner(*where, rule).evaluate(strategy).lower_bound
                reading = f"scores {gain:.2f} on {rule}, so it is {'' if gain >= MIN_GAIN else 'not '}paid if it came after this pack's hash"
            except (*REFUSED, Lost):
                reading = "not read any more"
            lines.append(f"{claim['hotkey']} at block {claim['block']} sent {json.dumps(claim['strategy'])}, {reading}")
        if "unread" in claim:
            try:
                reading = f"read as {json.dumps(asdict(pack.Strategy.parse(claim['unread'].encode())))}"
            except (*REFUSED, Lost):
                reading = "still not read"
            lines.append(f"{claim['hotkey']} at block {claim['block']} sent {claim['unread']}, {reading}")
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pack", help="a folder, or the name of one in targets/")
    parser.add_argument("--limit", type=float, default=LIMIT, help="processor seconds allowed per replay (default %(default)s)")
    parser.add_argument("--ledger", type=Path, help="a validator's ledger.json: also show what the pack makes of waiting files")
    parser.add_argument("--child", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    folder = next((path for path in (Path(args.pack), TARGETS / args.pack) if (path / "pack.py").is_file()), None)
    if folder is None:
        print(f"FAIL  no pack.py in {args.pack} or targets/{args.pack}\n      Fix: copy targets/{TEMPLATE} and start there")
        return 1
    if args.child is not None:
        return child(folder, args.limit, args.child)
    lines = check(folder, args.limit)
    for line in lines:
        print(f"{line.status}  {line.subject}: {line.reason}" + (f"\n      Fix: {line.fix}" if line.fix else ""))
    failed = sum(line.status == "FAIL" for line in lines)
    print(f"\n{folder.name}: " + (f"{failed} to fix" if failed else "sound") + f"\nPack hash {fingerprint(folder)}\n\n"
          + NOT_CHECKED)
    if args.ledger and not failed:
        waiting = readings(Cell(folder), json.loads(args.ledger.read_text(encoding="utf-8")))
        print("\n".join(["", f"{len(waiting)} files to look at", *waiting]))
        failed += sum(line.startswith(STUCK) for line in waiting)
    return int(failed > 0)


if __name__ == "__main__":
    sys.exit(main())
