"""`submit` holds back a file that validators would not pay, because everybody could read it. Here it and a real validator
decide about the same file on the same record, so neither can change alone."""

from contextlib import redirect_stdout
import io
from pathlib import Path
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from tests.test_testnet import Node, TestChain  # skips this module without PyNaCl

from loophole import testnet
from loophole.chain import Burn
from loophole.live import Cycle, Validator, accept
from loophole.private import Lock, owner_copy
from loophole.validator import read_ledger
from tests.letters import letters, move, rule
from tests.test_live import FEE, POOL, History, Stored
from tests.test_private import EMBARGO, PUBLIC, PrivateHistory, PrivateStored

RULE, NOTICE = rule("abcd"), 5
SHOWN = TestChain.publish


def too_late(chain, key, data):
    if chain.sub.block >= Cycle.at(chain.sub.block).seed:
        chain.sub.block = Cycle.at(chain.sub.block).closes + 3
    SHOWN(chain, key, data)


def cut_off(chain, key, data):
    if chain.sub.block >= Cycle.at(chain.sub.block).seed:
        raise ConnectionError("no answer from the node")
    SHOWN(chain, key, data)


def stopped(chain, key, data):
    SHOWN(chain, key, data)
    if chain.sub.block >= Cycle.at(chain.sub.block).seed:
        raise KeyboardInterrupt


class Agreeing(unittest.TestCase):
    def setUp(self):
        self.root = Path(f"test-{uuid4().hex}")
        self.root.mkdir()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def pack(self, *args, tail="", **kwargs):
        return letters(self.root / f"pack_{uuid4().hex}", *args, tail=self.tail + tail, **kwargs)

    def play(self, versions, named, files):
        """What `submit` says about the last file, or None if it sends it, and what validators pay if it is sent all the
        same. `named` are (cycle, pack or hash), `files` are (cycle, file, rule, publish)."""
        digests = [(Cycle(cycle).opens + 5, pack if isinstance(pack, str) else accept(pack).digest) for cycle, pack in named]
        first, node, folder = accept(versions[0].pack).digest, Node(), self.root / uuid4().hex
        folder.mkdir()
        node.burns = [Burn(100, 0, "team", RULE, first, FEE, POOL, 0),
                      *(Burn(block, i, "team", RULE, digest, 1, 1, 0) for i, (block, digest) in enumerate(sorted(digests), 1))]
        node.keys[6] = {0: "validator", 1: "miner"}
        miner = SimpleNamespace(hotkey=SimpleNamespace(ss58_address="miner"))
        lock = lambda key, salt, data, due: Lock(owner_copy(key, salt, data), salt + data, due)
        said = None
        with (patch("loophole.live.NOTICE", NOTICE), patch.object(TestChain, "time_at", lambda _, block: 12_000 * block),
              patch.object(TestChain, "rpc", lambda _, method, block: f"0x{block:064x}"),  # the hashes that validators see
              patch("loophole.testnet.seal", lock), redirect_stdout(io.StringIO())):
            def submit(cycle, data, name, publish, anyway=False):
                node.block = Cycle(cycle).opens + 19
                path = folder / "file.json"
                path.write_bytes(data)
                with patch.object(TestChain, "publish", publish):
                    testnet.submit(TestChain(node, 6, folder, since=1),
                                   SimpleNamespace(file=path, rule=name, approved=lambda *_: {"letters": versions}, anyway=anyway), miner)

            for file in files[:-1]:
                try:
                    submit(*file)
                except (ConnectionError, KeyboardInterrupt, SystemExit):
                    pass
            before = len(node.published)
            try:
                submit(*files[-1])
            except SystemExit as stop:
                said = str(stop)
                self.assertEqual(len(node.published), before)
                self.assertIn("--anyway", said)
                submit(*files[-1], anyway=True)
            history = (PrivateHistory if self.tail else History)()
            history.burns, history.head = node.burns, Cycle(45).closes + 5
            history.stored = {"miner": [(block, data) for _, block, data in node.published]}
            chain = (PrivateStored if self.tail else Stored)(history, folder / "validator")
            validator = Validator(chain, {"letters": versions}, first=1)
            validator.catch_up()
        return said, sum(award["rao"] for claim in read_ledger(chain) for award in claim["awards"]
                         if Cycle.at(claim["block"]).number == files[-1][0])

    def test_submit_stops_what_validators_would_not_pay_and_nothing_else(self):
        a, b, c, both, nothing = move(a=.5), move(b=.5), move(c=.5), move(a=.5, b=.5), "0" * 64
        for self.tail in ("", f"OWNER_KEY = {PUBLIC.hex()!r}\nEMBARGO = {EMBARGO}\n"):
            plain, fixed = self.pack("abcd"), self.pack("abcd", "abcd", keeps=["bcd"])
            other = self.pack("abcd", "abcd", keeps=["bcd"], tail="# another one\n")
            half, blind = self.pack("abcd", "a"), self.pack("abcd", reads="bcd")
            drops = "Strategy.moves = property(lambda self: {%s}, lambda self, moves: self.__dict__.update(moves=moves))\n"
            wrong, narrow = self.pack("abcd", tail=drops % ""), self.pack(
                "abcd", tail=drops % "letter: gain for letter, gain in self.__dict__['moves'].items() if letter != 'b'")
            # Gains move with the worlds. What a file earned in those of its own cycle decides, not what it earns in others.
            luck = "class Runner(Runner):\n    def __init__(self, name, *args):\n        super().__init__(name, *args)\n        self.open -= {'a'} if %s else set()\n"
            unlucky, lucky = (self.pack("abcd", tail=luck % when) for when in ("name == 'letters-3'", "name != 'letters-3'"))
            one, late = [accept(plain), accept(fixed, since=30)], (29, fixed)
            for name, versions, named, files, stops in (
                    ("both for a flaw without a fix", one, [late], [(3, b, RULE, SHOWN), (4, c, RULE, SHOWN)], True),
                    ("neither can be read", [accept(blind), accept(fixed, since=30)], [late],
                     [(3, a, RULE, SHOWN), (4, both, RULE, SHOWN)], True),
                    ("both wait for a pack", one, [(2, nothing), late], [(3, b, RULE, SHOWN), (4, c, RULE, SHOWN)], True),
                    ("stopped right after the first was shown", one, [late], [(3, b, RULE, stopped), (4, c, RULE, SHOWN)], True),
                    ("the first waits, although the pack of its cycle does not see its flaw",
                     [accept(plain), accept(narrow, since=5), accept(fixed, since=30)], [(1, narrow), (2, nothing), late],
                     [(3, b, RULE, SHOWN), (5, c, RULE, SHOWN)], True),
                    ("a later pack cannot read the first, which holds its flaw", [accept(plain), accept(blind), accept(fixed, since=30)],
                     [(4, blind), late], [(3, a, RULE, SHOWN), (14, b, RULE, SHOWN)], True),
                    ("a later pack cannot read the first, which waited for it", [accept(plain), accept(blind), accept(fixed, since=30)],
                     [(3, blind), late], [(3, a, RULE, SHOWN), (13, b, RULE, SHOWN)], False),
                    ("the first won in its own worlds only", [accept(lucky), accept(fixed, since=30)], [late],
                     [(3, a, RULE, SHOWN), (4, b, RULE, SHOWN)], True),
                    ("the first won everywhere but in its own worlds", [accept(unlucky), accept(fixed, since=30)], [late],
                     [(3, a, RULE, SHOWN), (4, b, RULE, SHOWN)], False),
                    ("the first was shown too late", one, [late], [(3, b, RULE, too_late), (4, b, RULE, SHOWN)], False),
                    ("the first was never shown", one, [late], [(3, b, RULE, cut_off), (4, b, RULE, SHOWN)], False),
                    ("the first waits, the second cannot be read", [accept(blind), accept(fixed, since=30)], [(2, nothing), late],
                     [(3, b, RULE, SHOWN), (4, a, RULE, SHOWN)], False),
                    ("both wait, for two names", [accept(half), accept(fixed, since=30)], [(2, nothing), late],
                     [(3, b, RULE, SHOWN), (4, c, rule("bcd"), SHOWN)], False),
                    ("the pack that closes it counts one cycle later", [accept(plain), accept(fixed)], [(3, fixed)],
                     [(3, b, RULE, SHOWN)], True),
                    ("and it will be out after that", [accept(plain), accept(fixed, refused=6), accept(other, since=30)],
                     [(3, fixed)], [(3, b, RULE, SHOWN)], False),
                    # On an open rule this pack counts already when the claim is made. A private one gives everybody more time.
                    ("the pack that closes it will be out", [accept(plain), accept(fixed, since=5, refused=6),
                     accept(other, since=30)], [(1, fixed), (2, nothing)], [(5, b, RULE, SHOWN)], not self.tail),
                    ("a wrong pack turned the first down and is out", [accept(plain), accept(wrong, since=5, refused=12),
                     accept(fixed, since=30)], [(3, wrong), late], [(9, b, RULE, SHOWN), (13, b, RULE, SHOWN)], bool(self.tail))):
                with self.subTest(name, private=bool(self.tail)):
                    said, paid = self.play(versions, named, files)
                    self.assertEqual((said is not None, paid == 0), (stops, stops), said)


if __name__ == "__main__":
    unittest.main()
