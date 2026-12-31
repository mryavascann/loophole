"""The commands for the public test network, against a stand-in for the SDK. The real one is tried on a local node."""

from argparse import ArgumentTypeError
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from dataclasses import asdict, replace
from functools import partial
import io
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

try:
    from nacl.public import Box, PrivateKey, PublicKey
    from loophole.private import Lock, new_key, owner_copy, read_copy
except ModuleNotFoundError as error:
    if error.name != "nacl":
        raise
    raise unittest.SkipTest("needs PyNaCl") from error

from loophole import testnet
from loophole.budget import LIFE, TAO
from loophole.chain import OWNER, Burn, commitment
from loophole.live import NOTICE, Cycle, Version, accept, naming, opening
from loophole.packs import fingerprint, variant
from loophole.story import story
from loophole.votes import Outdated, ballot
from targets.bitmind_sn34 import pack as bitmind
from loophole.testnet import (HOTKEYS, MAINNET, PRIVATE, PRIVATE_RULE, RULE, TEAM, TESTNET, VERSIONS, CheckedChain,
                              PublicChain, Setup, main, plan, read, refusal, signer, submit, up)

DEFAULTS = {"Tempo": 360, "MinAllowedWeights": 8, "CommitRevealWeightsEnabled": True, "Burn": TAO // 1000}


def account(name):
    key = SimpleNamespace(ss58_address=name)
    return key


WALLETS = {**{hot: SimpleNamespace(coldkeypub=account(cold), coldkey=account(cold), hotkey=account(hot))
              for hot, cold in HOTKEYS.items()},
           TEAM: SimpleNamespace(coldkeypub=account(TEAM), coldkey=account(TEAM), hotkey=account("none"))}


def port():
    light = MagicMock()
    light.return_value.__enter__.return_value.configure_mock(endpoint="ws://127.0.0.1:1", until=None)
    return light


def connected(made):
    """Every command meets this chain instead of a real one, and `verify` needs no stand-in for a node."""
    return patch.multiple(testnet, PublicChain=made, CheckedChain=made, Light=port(), sources=MagicMock())


class Node:
    """A chain with one subnet of a stranger. `execute` changes its storage the way the real calls do."""

    def __init__(self):
        self.block, self.calls, self.burns, self.published = 1000, [], [], []
        self.store = {("SubnetOwnerHotkey", 5): "stranger", ("SubnetOwner", 5): "stranger"}
        self.keys = {5: {0: "stranger"}}
        self.refuse, self.opens = 0, None
        self.money = {"loophole-owner": 10 * TAO}  # all test TAO arrives here
        self.balances = SimpleNamespace(get=lambda address: SimpleNamespace(rao=self.money.get(address, 0)))

    def validators(self, votes, stake=100):
        """Permits, equal stake, and from block 1 on a vote for some rows of the list."""
        self.keys[6] |= {uid: key for uid, key in enumerate(votes, len(self.keys[6]))}
        self.store |= {("StakeWeight", 6): [stake if key in votes else 0 for key in self.keys[6].values()],
                       ("ValidatorPermit", 6): [key in votes for key in self.keys[6].values()]}
        self.published += [(key, 1, ballot(rows)) for key, rows in votes.items() if rows]

    @property
    def finalized_block(self):
        return self.block

    def wait_for_block(self, block=None):
        self.block = max(self.block + 1, block or 0)

    def query(self, item, params, block=None):
        name, params = item[1], tuple(params)
        if name == "Uids":
            return {key: uid for uid, key in self.keys[params[0]].items()}.get(params[1])
        return self.store.get((name, *params), DEFAULTS.get(name))

    def query_map(self, item, params=None, block=None):
        if item[1] == "Keys":
            return list(self.keys[params[0]].items())
        return [(key[1], value) for key, value in self.store.items() if key[0] == item[1]]

    def query_batch(self, item, params, block=None):
        return [self.store.get((item[1], *one)) for one in params]

    def runtime(self, method, params, block=None):
        return TAO if method == testnet.COST else 10**9  # a subnet costs 1 TAO, an alpha too

    def execute(self, intent, wallet):
        self.block += 1
        op, given, data = intent.op, intent.given, None
        if self.refuse or op == "SetHyperparameter" and self.opens is not None and self.block % 11 != self.opens:
            self.refuse = max(0, self.refuse - 1)
            return SimpleNamespace(success=False, data=None)
        self.calls.append((op, given.get("name") or given.get("hotkey_ss58") or given.get("dest_ss58")
                           or wallet.hotkey.ss58_address))
        if op == "RegisterSubnet":
            data = {"netuid": 6}
            self.store |= {("SubnetOwnerHotkey", 6): wallet.hotkey.ss58_address, ("SubnetOwner", 6): wallet.coldkey.ss58_address,
                           ("NetworkRegisteredAt", 6): self.block}
            self.keys[6] = {0: wallet.hotkey.ss58_address}
        elif op == "SetHyperparameter":
            self.store[testnet.SETTINGS[given["name"]][0], 6] = given["value"]
        elif op == "StartCall":
            self.store["FirstEmissionBlockNumber", 6] = self.block
        elif op == "SetSubnetIdentity":
            self.store["SubnetIdentitiesV3", 6] = given
        elif op == "Transfer":
            sent = round(given["amount_tao"] * TAO)
            self.money[wallet.coldkey.ss58_address] -= sent
            self.money[given["dest_ss58"]] = self.money.get(given["dest_ss58"], 0) + sent
        elif op == "AddStake":
            self.store["TotalHotkeyAlpha", given["hotkey_ss58"], 6] = round(given["amount_tao"] * TAO)
        elif op == "BurnedRegister":
            self.keys[6][len(self.keys[6])] = wallet.hotkey.ss58_address
        return SimpleNamespace(success=True, data=data)


class Intents:
    def __getattr__(self, op):
        return lambda **given: SimpleNamespace(op=op, given=given)


class TestChain(PublicChain):
    """Everything of PublicChain except the connection, the events and the receipts."""

    def __init__(self, node, netuid=None, root=Path("runs"), genesis=TESTNET, since=None):
        self.sub, self.netuid, self.root, self.genesis = node, netuid, root, genesis
        self.bt, self.floor, self.block, self.unread = Intents(), TAO, 0, None
        self.miners, self.payouts, self.extrinsics, self.burns = {}, [], [], []
        self.advance()
        self.unread = since or self.unread

    def eventful(self, first, last):
        return [burn.block for burn in self.sub.burns if first <= burn.block <= last]

    def read_events(self, block):
        self.burns += [burn for burn in self.sub.burns if burn.block == block]

    def query(self, item, *params, block=None):
        if item == "TotalHotkeyAlpha":
            return self.sub.store.get((item, *params), 0)
        return super().query(item, *params, block=block)

    def record(self, call, signer, result):
        self.wait_out(result)
        if not result.success:
            raise RuntimeError(call)
        self.extrinsics.append({"call": call, "block": self.sub.block})

    def list_rule(self, wallet, rule, pack_sha256, tao):
        self.sub.block += 1
        self.sub.calls.append(("list_rule", pack_sha256))
        self.sub.burns.append(Burn(self.sub.block, 0, wallet.coldkey.ss58_address, rule, pack_sha256, tao, 10**12, TAO))
        return {"block": self.sub.block}

    def publish(self, hotkey, data):
        self.sub.block += 1
        self.sub.published.append((hotkey, self.sub.block, data))
        self.extrinsics.append({"call": "publish", "block": self.sub.block})

    def read_commitment(self, hotkey, block=None):
        seen = [(at, data) for key, at, data in self.sub.published if key == hotkey and at <= block]
        return (seen[-1][0], "" if isinstance(seen[-1][1], Lock) else seen[-1][1].hex()) if seen else None

    def read_lock(self, hotkey, block):
        seen = [(at, data) for key, at, data in self.sub.published if key == hotkey and at <= block]
        return seen[-1] if seen and isinstance(seen[-1][1], Lock) else None

    def time_at(self, block):
        return 1_692_900_000_000 + 12_000 * block

    block_time = 12_000

    def rpc(self, method, *params):
        return "0x" + "ab" * 32

    def wait_final(self, block):
        if self.sub.block < block:
            self.sub.wait_for_block(block)
        return self.sub.block


def stop_after_publish(chain, *args, publish=TestChain.publish):
    publish(chain, *args)
    raise KeyboardInterrupt


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(f"test-{uuid4().hex}")
        self.root.mkdir()
        self.addCleanup(shutil.rmtree, self.root)
        self.node, self.output = Node(), io.StringIO()
        self.enterContext(redirect_stdout(self.output))

    def setup(self, netuid=None):
        args = SimpleNamespace(max_cost=3, max_burn=TAO // 50, record=self.root / "testnet.json", embargo=20,
                               team_key=self.root / "team-key.json", accept=lambda record: None,
                               listed={name: (testnet.RULES.get(name, RULE), letter * 64) for name, letter in zip(VERSIONS, "abcdef", strict=True)})
        chain = TestChain(self.node, netuid, self.root, since=netuid and 1)
        return Setup(chain, args, WALLETS)


class Refusing(unittest.TestCase):
    def test_nothing_is_signed_outside_the_test_network(self):
        local, public = "ws://127.0.0.1:9944", testnet.ENDPOINT
        for genesis, endpoint, dev, allowed in (
                (TESTNET, public, False, True), ("0x12", local, True, True), (MAINNET, public, False, False),
                (MAINNET, local, True, False), ("0x12", public, False, False), ("0x12", local, False, False),
                (TESTNET, public, True, False), ("0x12", "ws://127.0.0.1.example.org", True, False)):
            with self.subTest(genesis=genesis[:6], endpoint=endpoint, dev=dev):
                self.assertEqual(refusal(genesis, endpoint, dev) is None, allowed)

    def test_every_command_that_writes_asks_first(self):
        folder = Path(f"test-{uuid4().hex}")
        self.addCleanup(shutil.rmtree, folder)
        folder.mkdir()
        record = folder / "testnet.json"
        record.write_text(json.dumps({"genesis": MAINNET, "netuid": 6, "since": 1}), encoding="utf-8")
        node = Node()
        with connected(lambda *_: TestChain(node, 6, folder, MAINNET)), \
                patch.object(testnet, "dev_wallet", lambda *_: WALLETS["finder-1"]), \
                patch.object(testnet, "story", lambda *_: {"bitmind": [Version(None, "a")] * 3}):
            for command in (["up"], ["list", "with_fix"], ["vote", "--as", "validator-1"], ["submit", "strategies/honest.json", "--as", "finder-1", "--rule", RULE],
                            ["validate", "--as", "validator-1", "--once"], ["list", "private"]):
                with self.subTest(command=command[0]), self.assertRaisesRegex(SystemExit, "mainnet"):
                    main(["--dev", "--record", str(record), *command])
        self.assertEqual((node.calls, node.published), ([], []))

    def with_packs(self, packs, command, since=0, burns=(), refused=None, wallet=lambda *_: WALLETS[TEAM], money=5 * TAO):
        """Run one command where the record names these packs, and this checkout holds the packs a, b, c and d."""
        folder = Path(f"test-{uuid4().hex}")
        self.addCleanup(shutil.rmtree, folder)
        folder.mkdir()
        record = folder / "testnet.json"
        record.write_text(json.dumps({"genesis": TESTNET, "netuid": 6, "since": 1, "packs": packs}), encoding="utf-8")
        node = Node()
        node.store["SubnetOwner", 6] = "loophole-owner"
        node.keys[6] = {0: "validator-1"}
        node.burns += burns
        node.money[TEAM] = money
        with connected(lambda *_: TestChain(node, 6, folder)), \
                patch.object(testnet, "dev_wallet", wallet), \
                patch.object(testnet, "refusal", lambda *_: None), redirect_stdout(io.StringIO()) as self.output, \
                patch.object(testnet, "story", lambda *_: {"bitmind": [Version(None, "a"), Version(None, "b"), Version(None, "c", since, refused)],
                                                         "loophole": [Version(None, "e")], "taoshi": [Version(None, "d")]}):
            main(["--dev", "--record", str(record), *command])
        return node

    def test_a_read_waits_when_the_node_has_looked_up_enough_old_blocks(self):
        """The public node counts reads of old blocks. Every command but `validate` starts with thousands of them."""
        class Refused(Exception):
            def __init__(self, status_code=None, retry_after=None):
                self.status_code, self.retry_after = status_code, retry_after

        answers, asked, waits, closed = [], [], [], []

        def answer(*what, **where):
            asked.append((what, where))
            if isinstance(result := answers.pop(0), Exception):
                raise result
            return result

        view = SimpleNamespace(identity=SimpleNamespace(commitment=answer))
        nodes = iter([SimpleNamespace(query=answer, submit_call=answer, at=lambda block: view, block=number,
                                      close=partial(closed.append, number)) for number in range(200)])
        reader = testnet.Patient(next(nodes), partial(next, nodes), Refused)
        with patch.object(testnet.time, "sleep", waits.append), redirect_stdout(io.StringIO()) as output:
            answers += [Refused(), Refused(retry_after="5"), Refused(), "found"]
            self.assertEqual(reader.query("item", [1], block=3), "found")
            self.assertEqual((waits, asked), ([30, 5, 120], [(("item", [1]), {"block": 3})] * 4))
            self.assertEqual((closed, reader.block), ([0, 1, 2], 3))  # it goes on with a new connection
            self.assertIn("waiting 30 seconds", output.getvalue())
            answers += [Refused(), "stored"]
            self.assertEqual(reader.at(3).identity.commitment(netuid=6), "stored")
            for method, error in ((reader.submit_call, Refused()), (reader.query, Refused(status_code=403)), (reader.query, KeyError())):
                answers.append(error)
                with self.assertRaises(type(error)):  # a transaction is sent once, and no wait helps against a closed door
                    method()
            answers += [Refused() for _ in range(100)]
            with self.assertRaises(Refused):
                reader.query()
        self.assertLess(sum(waits), 2 * 3600)

    def test_a_checkout_whose_packs_changed_is_refused(self):
        """Burns name packs by hash. With other files every old listing would mean nothing, and all debts be gone."""
        with self.assertRaisesRegex(SystemExit, "not those"):
            self.with_packs(["a", "b", "older c"], ["list", "with_fix"])
        self.assertEqual(self.with_packs(["a", "b"], ["list", "with_fix"]).calls, [("list_rule", "c")])

    def test_a_command_knows_the_burns_from_before_it_started(self):
        """A listing that is open costs next to nothing to add to. Whoever does not see it pays the full fee again."""
        first = Burn(500, 0, WALLETS[TEAM].coldkeypub.ss58_address, RULE, "a", 2 * TAO, 10**12, TAO)
        node = self.with_packs(["a", "b"], ["list", "with_fix"], burns=[first])
        self.assertEqual([burn.tao for burn in node.burns], [2 * TAO, testnet.RENAME])
        self.with_packs(["a", "b"], ["plan"], burns=[first])
        self.assertRegex(self.output.getvalue(), "first_draft.*done")

    def test_the_owner_lists_our_own_rule_and_the_example_team_lists_the_others(self):
        folder = Path(f"test-{uuid4().hex}")
        self.addCleanup(shutil.rmtree, folder)
        folder.mkdir()
        record = folder / "testnet.json"
        record.write_text(json.dumps({"genesis": TESTNET, "netuid": 6, "since": 1}), encoding="utf-8")

        def wallet(coldkey, _):
            address = account(coldkey.rpartition("/")[2])
            return SimpleNamespace(coldkey=address, coldkeypub=address)

        for pack, rule, payer in ((testnet.OWN, testnet.OWN_RULE, "loophole-owner"), (testnet.OWN_2, testnet.OWN_RULE, "loophole-owner"),
                                  ("first_draft", RULE, TEAM)):
            with self.subTest(pack), connected(lambda *_: TestChain(node, 6, folder)), \
                    patch.object(testnet, "dev_wallet", wallet), patch.object(testnet, "refusal", lambda *_: None), \
                    redirect_stdout(io.StringIO()):
                node = Node()
                node.store["SubnetOwner", 6] = "loophole-owner"
                node.keys[6] = {0: "validator-1"}
                node.money[TEAM] = 5 * TAO
                main(["--dev", "--record", str(record), "list", pack])
                self.assertEqual([(burn.lister, burn.rule) for burn in node.burns], [(payer, rule)])

    def test_any_team_lists_with_a_wallet_of_its_own(self):
        """A listing belongs to the coldkey that burned for it, so a customer must be able to name its own."""
        asked = []

        def wallet(coldkey, _):
            asked.append(coldkey.rpartition("/")[2])
            return WALLETS[TEAM]

        for command, coldkey in ((["--as", "acme/main"], "acme"), (["--as", "finder-1"], HOTKEYS["finder-1"]), ([], TEAM)):
            with self.subTest(command):
                node = self.with_packs(["a", "b"], ["list", "with_fix", *command], wallet=wallet)
                self.assertEqual((asked.pop(), asked, node.calls), (coldkey, [], [("list_rule", "c")]))

    def test_a_list_command_that_cannot_work_says_so_before_it_reads_the_history(self):
        """Reading takes 20 minutes on the public node, so a wrong folder or an empty wallet must not show after it."""
        def nothing_was_read(chain, *_):
            raise AssertionError("it read the history first")

        poor = account("new-customer")
        empty = SimpleNamespace(coldkey=poor, coldkeypub=poor)
        for words, given, error in ((["no/such/folder"], {}, "no pack.py"), (["with_fix"], {"refused": 2}, "refused"),
                                    (["with_fix", "--as", "acme/main"], {"wallet": lambda *_: empty}, "new-customer has 0 TAO")):
            with self.subTest(error), patch.object(testnet, "read_up", nothing_was_read), self.assertRaisesRegex(SystemExit, error):
                self.with_packs(["a"], ["list", *words], **given)

    def with_files(self, node, until, connect=None):
        """A live chain whose history up to `until` is in files, and the blocks that it asked the node about."""
        chain, asked = TestChain(node, 6, Path("runs"), since=1), []
        chain.eventful = lambda first, last: asked.append((first, last)) or TestChain.eventful(chain, first, last)
        light = port()
        light.return_value.__enter__.return_value.configure_mock(head=until, **{"prepare.return_value": 7})
        with patch.multiple(testnet, Light=light, kept_files=lambda netuid: (Path("evidence"), [Path("evidence/1.xz")])):
            chain.earlier = partial(testnet.from_files, chain, connect or (lambda *_: TestChain(node, 6, Path("runs"), since=1)), "ws://node")
            testnet.read_up(chain)
        return chain, asked

    def test_what_the_files_of_verify_hold_is_not_asked_again(self):
        """A miner and a customer waited 20 minutes for the history, although the check of it takes one."""
        node = Node()
        node.block = 5000
        node.burns = [Burn(at, 0, "team", RULE, "a", TAO, 10**12, TAO) for at in (500, 3000, 3001, 4900)]
        chain, asked = self.with_files(node, 3000)
        self.assertEqual([burn.block for burn in chain.burns], [500, 3000, 3001, 4900])
        self.assertEqual((asked[0][0], chain.unread), (3001, chain.block + 1))

    def test_a_second_look_keeps_what_the_first_one_read(self):
        node = Node()
        node.block = 5000
        node.burns = [Burn(at, 0, "team", RULE, "a", TAO, 10**12, TAO) for at in (500, 3001)]
        chain, _ = self.with_files(node, 3000)
        light = port()
        light.return_value.__enter__.return_value.configure_mock(head=chain.block + 200, **{"prepare.return_value": 7})
        node.block += 400
        node.burns.append(Burn(node.block - 300, 0, "team", RULE, "a", TAO, 10**12, TAO))
        with patch.multiple(testnet, Light=light, kept_files=lambda netuid: (Path("evidence"), [Path("evidence/1.xz")])):
            chain.earlier = partial(testnet.from_files, chain, lambda *_: TestChain(node, 6, Path("runs"), since=chain.unread), "ws://node")
            testnet.read_up(chain)
        self.assertEqual([burn.block for burn in chain.burns], [burn.block for burn in node.burns])

    def test_files_that_cannot_help_only_make_it_slower(self):
        def broken(*_):
            raise OSError("no port")

        node = Node()
        node.block = 5000
        node.burns = [Burn(at, 0, "team", RULE, "a", TAO, 10**12, TAO) for at in (500, 3000)]
        for until, connect in ((3000, broken), (0, None)):
            with self.subTest(until), redirect_stdout(io.StringIO()):
                chain, asked = self.with_files(node, until, connect)
                self.assertEqual(([burn.block for burn in chain.burns], asked[0][0]), ([500, 3000], 1))

    def test_a_wallet_that_cannot_pay_for_a_listing_is_told_the_price(self):
        """A little is enough to add to an open listing, so only the history can tell what is missing."""
        payer = WALLETS[TEAM].coldkeypub.ss58_address
        first = Burn(500, 0, payer, RULE, "a", 2 * TAO, 10**12, TAO)
        with self.assertRaisesRegex(SystemExit, f"{payer} has 1 TAO, and this burns 1.1"):
            self.with_packs(["a"], ["list", "with_fix"], money=TAO)
        with self.assertRaisesRegex(SystemExit, "and this burns 6 "):
            self.with_packs(["a"], ["list", "with_fix", "--tao", "6"])
        self.assertEqual(len(self.with_packs(["a"], ["list", "with_fix"], burns=[first], money=TAO).calls), 1)

    def test_a_listing_cannot_open_with_a_pack_that_validators_do_not_use_yet(self):
        """It would pay for nothing until then. The node is at block 1000, so a burn counts from cycle 3."""
        with self.assertRaisesRegex(SystemExit, "from cycle 4"):
            self.with_packs(["a"], ["list", "with_fix"], since=4)
        self.assertEqual(len(self.with_packs(["a"], ["list", "with_fix"], since=3).calls), 1)

    def test_nobody_pays_for_a_pack_that_validators_have_refused(self):
        first = Burn(500, 0, WALLETS[TEAM].coldkeypub.ss58_address, RULE, "a", 2 * TAO, 10**12, TAO)
        with self.assertRaisesRegex(SystemExit, "refused"):
            self.with_packs(["a"], ["list", "with_fix"], burns=[first], refused=2)
        with self.assertRaisesRegex(SystemExit, "refused"):
            self.with_packs(["a"], ["list", "with_fix"], refused=2)

    def test_whoever_lacks_an_approved_row_is_told_so_in_one_line(self):
        def missing(*_):
            raise Outdated("get the latest commit")
        with patch.object(testnet.Approved, "count", missing):
            for command in (["verify"], ["read"], ["list", "with_fix"], ["submit", "strategies/honest.json", "--as", "finder-1", "--rule", RULE]):
                with self.subTest(command[0]), self.assertRaisesRegex(SystemExit, "latest commit"):
                    self.with_packs(["a"], command)

    def test_an_open_listing_names_the_hash_of_a_fix_before_anybody_sees_the_pack(self):
        first = Burn(500, 0, WALLETS[TEAM].coldkeypub.ss58_address, RULE, "a", 2 * TAO, 10**12, TAO)
        node = self.with_packs(["a"], ["list", "with_fix"], since=4, burns=[first])
        self.assertEqual(node.calls, [("list_rule", "c")])
        self.assertIn("Publish the pack now", self.output.getvalue())
        folder = Path(f"test_{uuid4().hex}")
        self.addCleanup(shutil.rmtree, folder)
        pack = variant(bitmind, folder, "# a fix that only the team has\n")
        for burns, rule, error in (([first], [], "--rule"), ([first], ["--rule", "no_such_rule"], "--rule"),
                                   ([], ["--rule", "bitmind_before_fix"], "have not approved")):
            with self.subTest(error=error, rule=rule), self.assertRaisesRegex(SystemExit, error):
                self.with_packs(["a"], ["list", str(folder), *rule], burns=burns)
        node = self.with_packs(["a"], ["list", str(folder), "--rule", "bitmind_before_fix"],
                               burns=[Burn(500, 0, first.lister, "bitmind_before_fix", "a", 2 * TAO, 10**12, TAO)])
        self.assertEqual(node.calls, [("list_rule", accept(pack).digest)])
        with self.assertRaisesRegex(SystemExit, "no pack.py"):
            self.with_packs(["a"], ["list", "no/such/folder"], burns=[first])


class Wallets(unittest.TestCase):
    def test_a_wallet_may_lie_in_another_folder(self):
        folder, opened, node = Path(f"test-{uuid4().hex}"), [], Node()
        self.addCleanup(shutil.rmtree, folder)
        folder.mkdir()
        node.keys[6] = {}
        (record := folder / "testnet.json").write_text(json.dumps({"genesis": TESTNET, "netuid": 6, "since": 1}), encoding="utf-8")
        sdk = SimpleNamespace(Wallet=lambda *names, **more: opened.append((names, more)))
        done = {name: lambda *_: 0 for name in ("submit", "vote", "list_rule")}
        with patch.dict(sys.modules, bittensor=sdk), connected(lambda *_: TestChain(node, 6, folder)), \
                patch.multiple(testnet, story=lambda *_: {}, validate=lambda connect, *_: connect() and 0, **done), redirect_stdout(io.StringIO()):
            for command in (["submit", "found.json", "--rule", RULE], ["vote"], ["list", "with_fix"], ["validate"]):
                for place, path in (([], {}), (["--wallet-path", "keys"], {"path": "keys"}), (["--wallet-path", "~/keys"], {"path": str(Path.home() / "keys")})):
                    with self.subTest(command=command[0], place=place):
                        self.assertEqual(main(["--record", str(record), "--without-walls", *command, "--as", "alice/miner", *place]), 0)
                        self.assertEqual(opened.pop(), (("alice", "miner"), path))


class Files(unittest.TestCase):
    """`verify` stops where its files end, and says what it did not look at."""

    def stop(self, *options):
        folder = Path(f"test-{uuid4().hex}")
        self.addCleanup(shutil.rmtree, folder)
        folder.mkdir()
        (record := folder / "testnet.json").write_text(json.dumps({"genesis": TESTNET, "netuid": 6, "since": 1000}), encoding="utf-8")
        node = Node()
        node.keys[6] = {}
        light = port()
        light.return_value.__enter__.return_value.save.return_value = Path("a"), 1
        with connected(lambda *_: TestChain(node, 6, folder)), patch.object(testnet, "Light", light), \
                patch.object(testnet, "story", lambda *_: {"bitmind": [accept(bitmind)]}), redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--record", str(record), "--without-walls", "verify", *options]), 0)
        _, first, stop, files = light.call_args.args
        self.assertEqual((first, files), (998, []))
        return stop

    def test_the_last_block_of_a_check(self):
        end = 720 + 300 + testnet.SETTLED  # the first cycle that closed after block 1000
        for options, final, kept, last in (((), 9000, 3570, 3570 + 5 * 360), ((), 5000, 3570, 4650), ((), 5000, None, 5000), ((), 3000, 3570, 3000),
                                           # what a file says about its end cannot leave out half a cycle, or start before the subnet
                                           ((), 4200, 3569, 3930), ((), 3930, 3600, 3930), ((), 3929, 3570, 3570), ((), 9000, 1, end + 5 * 360),
                                           ((), 9000, 10**9, 9000), (("--newer", "2"), 9000, None, end + 2 * 360),
                                           (("--newer", "0"), 5000, 3570, 3570), (("--from-chain",), 5000, None, 5000),
                                           (("--newer", "2"), 5000, 3570, 4290), (("--newer", "99"), 5000, 3570, 4650), (("--newer", "99"), 3000, 3570, 3000),
                                           (("--save",), 5000, None, end + 10 * 360), (("--save",), 5000, 3570, 4650),
                                           (("--save", "--newer", "3"), 5000, 0, end + 3 * 360)):
            with self.subTest(options=options, final=final, kept=kept):
                self.assertEqual(self.stop(*options)(final, kept), last)
        for options in (("--newer", "-1"), ("--from-chain", "--newer", "3")):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(["verify", *options])

    def test_what_was_not_looked_at_is_said(self):
        for final, head, kept, opened, said, unsaid in (
                (5000, 3570, ["a piece"], set(), "Not looked at: the newest 3 cycles. `--newer 5`", "lack"),
                (3930, 3570, ["a piece"], set(), "Not looked at: the newest 1 cycle. `--newer 3` reads it", "closed at"),
                (3929, 3570, ["a piece"], set(), "Not looked at: the cycle that closed at block 3900. The validators have until block 3930", "newest"),
                (4289, 3930, ["a piece"], set(), "closed at block 4260", "newest"),
                (3899, 3570, ["a piece"], {1234, 1100, 3400}, "lack something at 2 blocks, the first is 1100", "Not looked"),
                (3899, 3899, [], {3400}, "7 pieces at 1 block, held", "Not looked"),
                (3929, 3929, [], set(), "3,500 state roots up to block 3,929", "Not looked"),
                (5000, 3570, [], set(), "3,500 state roots up to block 3,570", "from evidence")):
            light = SimpleNamespace(final=final, head=head, until=2850 if kept else None, kept=kept, blocks={1234}, opened=opened, told=2,
                                    counts=lambda: (3500, 60000, 7))
            with self.subTest(final=final, head=head), redirect_stdout(io.StringIO()) as output:
                testnet.sources(light, Path("evidence/testnet-6"), 2850)
            self.assertIn(said, output.getvalue())
            self.assertNotIn(unsaid, output.getvalue())

    def test_a_check_leaves_nothing_in_the_cache_of_the_sdk(self):
        for before in ({}, {testnet.SYMBOLS: "their own"}):
            with patch.dict(os.environ, before):
                if not before:
                    os.environ.pop(testnet.SYMBOLS, None)
                with testnet.no_symbols("ws://127.0.0.1:1"):
                    path = Path(os.environ[testnet.SYMBOLS])
                    self.assertEqual(json.loads(path.read_text())["ws://127.0.0.1:1"]["symbols"], {})
                self.assertEqual((os.environ.get(testnet.SYMBOLS), path.exists()), (before.get(testnet.SYMBOLS), False))


class Apart(unittest.TestCase):
    def test_no_pack_of_another_team_is_loaded_next_to_the_key(self):
        """Not even one in targets/. Four of ours are, because the packs of our own subnet are made from them."""
        said = subprocess.run([sys.executable, "-c", "import loophole.testnet, sys\nprint(*sorted(name for name in sys.modules "
                               "if name.startswith('targets.') and name.endswith('.pack')))"], capture_output=True, text=True)
        self.assertEqual(said.stdout.split(), [f"targets.{name}.pack" for name in ("bitmind_sn34", "loophole_payout", "reax_s1", "taoshi_sn8")],
                         said.stderr[-300:])

    def test_no_command_runs_them_where_the_kernel_cannot_hold_them(self):
        """Every command may hold a key, or run on the machine that has it."""
        folder = Path(f"test-{uuid4().hex}")
        self.addCleanup(shutil.rmtree, folder)
        folder.mkdir()
        record, accepted = folder / "testnet.json", folder / "accepted.json"
        record.write_text(json.dumps({"genesis": TESTNET, "netuid": 6, "since": 1}), encoding="utf-8")
        variant(bitmind, folder / "customer", "raise RuntimeError('its code ran')\n", run=lambda folder: None)
        rows = [{"target": "customer", "pack": "customer", "sha256": fingerprint(folder / "customer")}]
        accepted.write_text(json.dumps(rows), encoding="utf-8")
        files = ["--record", str(record), "--accepted", str(accepted)]
        with patch.object(testnet, "KERNEL", ("a wall that no system has",)), \
                patch.object(testnet, "story", lambda *_: {"bitmind": [Version(None, "a")] * 3}), redirect_stdout(io.StringIO()):
            for command in (["validate", "--as", "validator-1"], ["submit", "x.json", "--as", "finder-1", "--rule", RULE],
                            ["list", "with_fix"], ["up"], ["plan"], ["read"], ["verify"]):
                with self.subTest(command[0]), self.assertRaisesRegex(SystemExit, "no wall for.*Linux on x86-64"):
                    main([*files, *command])
        node = Node()
        node.keys[6] = {}
        with patch.object(testnet, "story", lambda *_: {"bitmind": [accept(bitmind)]}), redirect_stdout(io.StringIO()):
            for votes, error in (({}, None), ({"validator-1": rows}, "its code ran")):  # not before validators approve it
                node.validators(votes)
                (root := folder / f"votes-{len(votes)}").mkdir()
                with self.subTest(votes=len(votes)), connected(lambda *_, root=root: TestChain(node, 6, root)):
                    if error is None:
                        self.assertEqual(main([*files, "--without-walls", "verify"]), 0)
                    else:
                        with self.assertRaisesRegex(ValueError, error):
                            main([*files, "--without-walls", "verify"])


class Voting(Base):
    ROWS = [{"target": "customer", "pack": "packs/1", "sha256": "1" * 64}, {"refuse": "1" * 64, "since": None}]

    def vote(self, first=None, rows=ROWS, key="validator-1"):
        chain = TestChain(self.node, 6, self.root)
        approved = SimpleNamespace(rows=rows, approved=lambda chain, judging: rows[:1])
        testnet.vote(chain, SimpleNamespace(approved=approved, rows=first, accepted="accepted.json"), WALLETS[key])
        return self.node.published[-1:]

    def setUp(self):
        super().setUp()
        self.node.keys[6] = {0: "loophole-owner"}
        self.node.store["SubnetOwnerHotkey", 6] = "loophole-owner"
        self.node.validators({"validator-1": [], "validator-2": []})

    def test_a_vote_names_the_rows_of_the_list_and_is_sent_once(self):
        (key, _, data), = self.vote()
        self.assertEqual((key, data), ("validator-1", ballot(self.ROWS)))
        said = self.output.getvalue()
        for words in ("1. accept packs/1 for customer  (counts already)", f"2. refuse {'1' * 64}\n", "more than half of the stake"):
            self.assertIn(words, said)
        self.assertNotIn("no permit", said)
        self.node.store |= {("SubnetOwnerHotkey", 6): "validator-1", ("ValidatorPermit", 6): [False] * 3}
        self.vote(rows=self.ROWS[:1])  # the rows of an owner without a permit count, but its vote does not
        self.assertIn("no permit", self.output.getvalue())
        self.node.published.pop()
        self.vote()
        self.assertEqual(len(self.node.published), 1)
        (_, _, data), = self.vote(first=1)
        self.assertEqual(data, ballot(self.ROWS[:1]))

    def test_what_cannot_be_a_vote_is_not_sent(self):
        for key, rows, words in (("validator-1", [], "no rows"), ("finder-1", self.ROWS, "no place on the subnet")):
            with self.subTest(words), self.assertRaisesRegex(SystemExit, words):
                self.vote(rows=rows, key=key)
        self.assertEqual(self.node.published, [])

    def test_a_chain_tells_the_stake_and_the_vote_of_those_with_a_permit_only(self):
        self.node.keys[6][3], self.node.keys[6][4] = "finder-1", "finder-2"  # the last one came after the epoch
        self.node.store |= {("StakeWeight", 6): [0, 700, 300, 900], ("ValidatorPermit", 6): [False, True, True, False]}
        for key in ("validator-1", "finder-1", "finder-2"):
            self.node.published.append((key, 500, ballot(self.ROWS)))
        chain = TestChain(self.node, 6, self.root)
        self.assertEqual(chain.ballots(499), [(700, None), (300, None)])
        self.assertEqual(chain.ballots(500), [(700, ballot(self.ROWS)), (300, None)])


class Running(unittest.TestCase):
    """A validator runs for days, and connections do not."""

    def run_validator(self, *results, once=False, sent=None):
        """Each result is what one connection gives: an error, or a number of cycles after which it breaks."""
        waits, left = [], list(results)

        class Judge:
            def __init__(self, chain, *_):
                self.cycles, self.next = chain.cycles, Cycle(3)

            def update(self):
                pass

            def catch_up(self, submit):
                if not self.cycles:
                    raise ConnectionError("lost")
                self.cycles -= 1
                return []

            def save(self):
                pass

        def connect():
            if not left:
                raise KeyboardInterrupt
            if isinstance(left[0], Exception):
                raise left.pop(0)
            return SimpleNamespace(permitted=True, block=1, final=Cycle(3).closes, cycles=left.pop(0))

        folder = Path(f"test-{uuid4().hex}")
        self.addCleanup(shutil.rmtree, folder)
        folder.mkdir()
        if sent is not None:
            (folder / "state.json").write_text(json.dumps({"sent": sent}), encoding="utf-8")
        args = SimpleNamespace(approved={}, once=once, root=folder)
        with patch.object(testnet, "Validator", Judge), patch.object(testnet.time, "sleep", waits.append), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            try:
                testnet.validate(connect, args, 1)
            except KeyboardInterrupt:
                pass
        return waits

    def test_a_new_vote_is_looked_for_while_a_cycle_is_open(self):
        """Not only at its end: a refusal for past cycles changes what is owed now, and some nodes forget 256 blocks fast."""
        done, final = [], [Cycle(3).opens + 5]

        class Judge:
            next = Cycle(3)

            def __init__(self, *_):
                pass

            def catch_up(self, submit):
                if done:
                    raise KeyboardInterrupt
                return []

            def update(self):
                done.append("update")

            def save(self):
                done.append("save")

        class Waiting:
            permitted, block = True, 1
            final = property(lambda _: final[0])

            def advance(self, block):
                done.append(block)
                final[0] = block

        with patch.object(testnet, "Validator", Judge), patch.object(testnet, "has_sent", lambda _: False), \
                redirect_stdout(io.StringIO()), self.assertRaises(KeyboardInterrupt):
            testnet.validate(Waiting, SimpleNamespace(approved={}, once=False, root=None), 1)
        opens = Cycle(3).opens
        self.assertEqual(done, [opens + 105, "update", "save", opens + 205, "update", "save", Cycle(3).closes, "update", "save"])

    def test_a_long_outage_is_waited_out(self):
        waits = self.run_validator(1, *[ConnectionError("down")] * 40, 1)
        self.assertEqual(waits[:6], [30, 60, 120, 240, 480, 600])
        self.assertEqual(max(waits), 600)
        self.assertEqual(waits[-1], 30)  # it worked again, so the next outage starts from the beginning

    def test_a_restart_during_an_outage_goes_on_trying(self):
        """Its last row is on chain and pays again at every epoch until this process sends the next one."""
        self.assertEqual(self.run_validator(0, 0, 1, sent=True)[:2], [30, 60])
        self.assertEqual(self.run_validator(ConnectionError("down"), 0, 1, sent=True)[:2], [30, 60])

    def test_a_start_that_never_worked_says_so_at_once(self):
        with self.assertRaises(ValueError):
            self.run_validator(ValueError("wrong wallet"), 1)
        with self.assertRaises(ConnectionError):
            self.run_validator(0, once=True)
        with self.assertRaises(ConnectionError):
            self.run_validator(ConnectionError("down"), 1, sent=False)

    def test_verify_fails_for_a_wrong_row_in_any_cycle(self):
        chain = SimpleNamespace(burns=[], payouts=[], netuid=6)
        for rows, code in ((("same", "same"), 0), (("differs", "same"), 1), (("same", "differs"), 1), (("sent nothing", "same"), 0)):
            cycles = [(Cycle(number), [], {"ann": verdict}) for number, verdict in enumerate(rows, 1)]
            with self.subTest(rows=rows), patch.object(testnet, "audit", lambda *_: iter(cycles)), \
                    redirect_stdout(io.StringIO()) as output:
                self.assertEqual(testnet.verify(chain, SimpleNamespace(approved={}, json=None), 1), code)
                self.assertEqual("ann in cycle 1" in output.getvalue(), rows[0] == "differs")


class Naming(unittest.TestCase):
    def test_our_names_and_anybody_elses_wallet(self):
        self.assertEqual(signer("finder-1"), ("loophole-miners", "finder-1"))
        self.assertEqual(signer("alice/miner"), ("alice", "miner"))
        for wrong in ("alice", "alice/", "/miner", "a/b/c", ""):
            with self.subTest(wrong=wrong), self.assertRaises(ArgumentTypeError):
                signer(wrong)


class SettingUp(Base):
    EXPECTED = [("RegisterSubnet", "validator-1"), ("SetHyperparameter", "min_allowed_weights"),
                ("SetHyperparameter", "commit_reveal_weights_enabled"), ("StartCall", "validator-1"),
                ("SetSubnetIdentity", "validator-1"), ("AddStake", "validator-1"), ("Transfer", "loophole-validator"),
                ("Transfer", "loophole-miners"), ("Transfer", "loophole-team"), ("BurnedRegister", "validator-2"),
                ("BurnedRegister", "finder-1"), ("BurnedRegister", "finder-2"), ("BurnedRegister", "copycat"),
                ("AddStake", "validator-2"), ("list_rule", "a" * 64), ("list_rule", "f" * 64), ("list_rule", "d" * 64)]

    def test_up_does_everything_once_and_then_nothing(self):
        first = self.setup()
        up(first.chain, first)
        self.assertEqual(self.node.calls, self.EXPECTED)
        self.assertEqual(json.loads((self.root / "testnet.json").read_text())["netuid"], 6)
        self.node.money["loophole-team"] = 5 * TAO  # enough to pay for every listing again
        again = self.setup(6)
        up(again.chain, again)
        (self.root / "testnet.json").unlink()
        again = self.setup()
        up(again.chain, again)
        self.assertEqual(self.node.calls, self.EXPECTED)

    def test_a_stop_after_any_step_pays_for_nothing_twice(self):
        """Even if it stops before the record is written: the chain knows whose subnet it is."""
        class Stopped(Exception):
            pass

        for steps in range(1, len(self.EXPECTED) + 1):
            with self.subTest(stopped_after=steps):
                self.node = Node()
                (self.root / "testnet.json").unlink(missing_ok=True)
                original = Node.execute, TestChain.list_rule

                def stop(result):
                    if len(self.node.calls) == steps:
                        raise Stopped
                    return result

                with patch.object(Node, "execute", lambda *args: stop(original[0](*args))), \
                        patch.object(TestChain, "list_rule", lambda *args: stop(original[1](*args))), \
                        self.assertRaises(Stopped):
                    first = self.setup()
                    up(first.chain, first)
                again = self.setup()
                up(again.chain, again)
                self.assertEqual(self.node.calls, self.EXPECTED)

    def test_a_refused_call_is_repeated_but_an_unclear_subnet_purchase_is_not(self):
        first = self.setup()
        self.node.refuse = 1
        with self.assertRaises(RuntimeError):
            up(first.chain, first)
        self.assertEqual(self.node.calls, [])
        first.register_subnet()
        self.node.refuse = 40
        up(first.chain, first)
        self.assertEqual(self.node.calls, self.EXPECTED)

    def test_a_node_that_takes_settings_in_one_block_of_eleven_gets_them(self):
        """As the fast local node does. A fixed pause between two tries can miss that block every time."""
        for opens in range(11):
            with self.subTest(opens=opens):
                self.setUp()
                self.node.opens = opens
                random.seed(opens)
                first = self.setup()
                up(first.chain, first)
                self.assertEqual(self.node.calls, self.EXPECTED)

    def test_a_transaction_of_unknown_fate_is_waited_for(self):
        """The SDK may lose sight of one that still lands within 128 blocks. Sending it again would pay twice."""
        for lost in ("RegisterSubnet", "AddStake", "Transfer", "list_rule"):
            with self.subTest(lost=lost):
                self.node = Node()
                (self.root / "testnet.json").unlink(missing_ok=True)
                execute, list_rule, wait, landing = Node.execute, TestChain.list_rule, Node.wait_for_block, []

                def lose(send):
                    lost_now = SimpleNamespace(success=False, data={"submission_outcome_unknown": True})
                    if any(name == lost for name, _ in self.node.calls) or landing:
                        return send()
                    landing.append((self.node.block + 100, send))
                    return lost_now

                def later(node, block=None):
                    wait(node, block)
                    if landing and landing[0] and node.block >= landing[0][0]:
                        landing[0], (_, send) = None, landing[0]
                        send()

                def executed(node, intent, wallet):
                    send = lambda: execute(node, intent, wallet)
                    return lose(send) if intent.op == lost else send()

                def listed(chain, *args):
                    if lost != "list_rule":
                        return list_rule(chain, *args)
                    result = lose(lambda: list_rule(chain, *args))
                    if not isinstance(result, dict):
                        chain.record("list_rule", "team", result)
                    return result

                with patch.object(Node, "execute", executed), patch.object(Node, "wait_for_block", later), \
                        patch.object(TestChain, "list_rule", listed):
                    for _ in range(2):
                        again = self.setup()
                        try:
                            up(again.chain, again)
                        except RuntimeError:  # the command stops, and is simply started again
                            continue
                        break
                    self.node.wait_for_block(self.node.block + 200)  # whatever is still on its way lands now
                self.assertEqual(self.node.calls, self.EXPECTED)

    def test_a_subnet_that_lands_just_after_the_stop_is_found(self):
        first = self.setup()
        first.register_subnet()
        ours = {key: self.node.store.pop(key) for key in list(self.node.store) if key[1] == 6}
        (self.root / "testnet.json").unlink()
        again = self.setup()
        with patch.object(self.node, "wait_for_block", side_effect=lambda block=None: (
                self.node.store.update(ours), Node.wait_for_block(self.node, block))):
            up(again.chain, again)
        self.assertEqual(self.node.calls, self.EXPECTED)

    def test_a_registration_that_lands_after_the_stop_is_not_an_error(self):
        first = self.setup()
        up(first.chain, first)
        self.node.keys[6] = {uid: key for uid, key in self.node.keys[6].items() if key != "copycat"}

        def late(node, intent, wallet):
            node.keys[6][9] = "copycat"  # from the earlier run. This second try is refused
            return SimpleNamespace(success=False, data=None)

        with patch.object(Node, "execute", late):
            up(first.chain, first)
        self.assertEqual(self.node.calls, self.EXPECTED)

    def test_a_burn_that_does_not_show_is_not_repeated(self):
        first = self.setup()
        with patch.object(TestChain, "read_events", lambda *_: None), self.assertRaisesRegex(SystemExit, "does not show"):
            up(first.chain, first)
        self.assertEqual(self.node.calls, self.EXPECTED[:-2])

    def test_a_rule_whose_pack_changed_is_named_again(self):
        """Without its record `up` may build another private pack. The listing is still open, so this costs little."""
        first = self.setup()
        up(first.chain, first)
        again = self.setup(6)
        again.args.listed[PRIVATE] = PRIVATE_RULE, "g" * 64
        up(again.chain, again)
        self.assertEqual(self.node.calls, [*self.EXPECTED, ("list_rule", "g" * 64)])
        self.assertEqual(self.node.burns[-1].tao, testnet.RENAME)

    def test_an_embargo_has_at_least_one_cycle(self):
        for command in ("plan", "up"):
            with redirect_stderr(io.StringIO()) as error, self.assertRaises(SystemExit):
                main([command, "--embargo", "0"])
            self.assertIn("--embargo", error.getvalue())

    def test_a_dear_subnet_or_hotkey_is_not_bought(self):
        first = self.setup()
        first.args.max_cost = 0.5
        with self.assertRaisesRegex(SystemExit, "--max-cost"):
            up(first.chain, first)
        first.args.max_cost = 3
        prices = iter([TAO, TAO // 2, TAO // 100])
        first.register_subnet()
        with patch.dict(DEFAULTS, Burn=TAO), patch.object(self.node, "wait_for_block", side_effect=lambda block=None: (
                self.node.store.update({("Burn", 6): next(prices)}))):
            first.register_hotkey("finder-1")
        self.assertEqual(self.node.store["Burn", 6], TAO // 100)

    def test_the_plan_sends_nothing_and_says_how_much_to_ask_for(self):
        """1 for the subnet, 1 for each stake, 1.1 for each of three listings, 0.02 for each of four hotkeys, 0.5 to
        each wallet for fees."""
        first = self.setup()
        self.assertTrue(plan(first.chain, first))
        self.node.money["loophole-owner"] = 5 * TAO
        self.assertFalse(plan(first.chain, first))
        self.assertIn("needs 8.38 TAO and has 5", self.output.getvalue())
        self.assertEqual(self.node.calls, [])

    def test_the_team_key_is_made_once_and_its_secret_half_stays_out_of_the_record(self):
        self.setup().adopt(6)
        secret = (self.root / "team-key.json").read_text(encoding="utf-8")
        record = json.loads((self.root / "testnet.json").read_text(encoding="utf-8"))
        self.assertEqual(new_key(bytes.fromhex(json.loads(secret)["secret"]))[1].hex(), record["team_key"])
        self.assertNotIn(json.loads(secret)["secret"], json.dumps(record))
        self.assertEqual(record["embargo"], 20)
        self.assertEqual(record["packs"], [letter * 64 for letter in "abcdef"])
        (self.root / "testnet.json").unlink()
        self.setup().adopt(6)
        self.assertEqual(json.loads((self.root / "testnet.json").read_text(encoding="utf-8")), record)

    def test_a_wallet_gets_only_what_it_lacks(self):
        self.node.money |= {"loophole-team": 5 * TAO, "loophole-miners": TAO // 100}
        first = self.setup()
        up(first.chain, first)
        self.assertNotIn(("Transfer", "loophole-team"), self.node.calls)
        self.assertEqual(self.node.money["loophole-miners"], TAO // 2 + 3 * first.args.max_burn)


class Reading(Base):
    def setUp(self):
        super().setUp()
        self.node.keys[6] = {0: "validator-1", 1: "finder-1", 2: "second-key-of-the-owner"}
        self.node.store |= {("SubnetOwnerHotkey", 6): "validator-1", ("SubnetOwner", 6): "loophole-owner",
                            ("Owner", "validator-1"): "loophole-owner", ("Owner", "finder-1"): "loophole-miners",
                            ("Owner", "second-key-of-the-owner"): "loophole-owner",
                            ("LastUpdate", 6): [900, 0, 0]}
        self.chain = TestChain(self.node, 6, self.root, since=1)

    def test_the_owner_cannot_win_because_the_chain_would_never_settle_the_debt(self):
        self.chain.refresh()
        self.assertEqual(list(self.chain.miners), ["finder-1"])

    def test_a_validator_that_just_started_knows_everybody_it_owes(self):
        self.assertEqual(self.chain.uids, {OWNER: 0, "validator-1": 0, "finder-1": 1, "second-key-of-the-owner": 2})

    def test_who_may_send_a_row(self):
        for name, permits, allowed in (("validator-1", [], True), ("finder-1", [], False), ("finder-1", [False, True], True),
                                       ("copycat", [True, True, True], False)):
            with self.subTest(name=name, permits=permits):
                self.chain.validator = WALLETS[name]
                self.node.store["ValidatorPermit", 6] = permits
                self.assertEqual(self.chain.permitted, allowed)

    def test_whose_rows_count(self):
        """Anybody may put a weight on themselves. Without a permit it moves nothing, so it is nobody's lie."""
        for permits, voters in (([], {"validator-1"}), ([False, True], {"validator-1", "finder-1"})):
            with self.subTest(permits=permits):
                self.node.store["ValidatorPermit", 6] = permits
                self.assertEqual(self.chain.voters(1000), voters)

    def test_rows_name_the_sender_and_leave_out_empty_ones(self):
        with patch.object(self.node, "query_map", side_effect=lambda item, params, block: (
                list(self.node.keys[6].items()) if item[1] == "Keys" else [(0, [(0, 0), (1, 65535)]), (1, []), (9, [(0, 1)])])):
            self.assertEqual(self.chain.rows(1000), {"validator-1": (900, {1: 65535})})

    def test_events_are_read_only_where_a_counter_moved(self):
        moved = {("AlphaBurned", 700), ("SubnetEpochIndex", 720), ("SubnetEpochIndex", 1080)}

        def query(item, params, block=None):
            return sum(name == item[1] and at <= block for name, at in moved) or None

        with patch.object(self.node, "query", side_effect=query) as asked:
            self.assertEqual(PublicChain.eventful(self.chain, 1, 5000), [700, 720, 1080])
        self.assertLess(asked.call_count, 200)

    def test_verify_finds_the_same_events_in_fewer_blocks(self):
        """Epochs come once per tempo, but later if somebody starts one, and burns come at any time."""
        draw, few, many = random.Random(4), 0, 0
        for _ in range(60):
            since, final = draw.randrange(1, 800), draw.randrange(3000, 6000)
            epochs, block = [], since + draw.randrange(360)
            while block <= final:
                epochs.append(block)
                block += 360 if draw.random() < 0.9 else draw.randrange(1, 500)
            burns = {draw.randrange(since, final + 1) for _ in range(draw.randrange(12))}
            asked = set()

            def counters(block):
                asked.add(block)
                return sum(at <= block for at in burns), sum(at <= block for at in epochs)

            right = testnet.changes(counters, since - 1, final)
            many, asked = many + len(asked), set()
            chain = SimpleNamespace(counters=counters, since=since, final=final, moved_in={}, epoch=0)
            chain.moved = partial(CheckedChain.moved, chain)
            found, at = [], since
            while at <= final:  # `advance` asks for any stretch, a cycle or a part of one
                end = min(final, at + draw.randrange(700))
                found += CheckedChain.eventful(chain, at, end)
                at = end + 1
            self.assertEqual(found, right)
            self.assertEqual(found, sorted(burns | set(epochs)))
            few += len(asked)
        self.assertLess(few, 0.8 * many)


TRIM = Path("strategies/fee_trim.json").read_bytes()


class Listed(Base):
    """Three rules with an open listing each."""

    def setUp(self):
        super().setUp()
        self.node.keys[6] = {0: "validator-1", 1: "finder-1"}
        self.secret, public = new_key()
        self.targets = story(self.root / "packs", public.hex(), 20)
        self.private, = self.targets["taoshi"]
        self.name(self.targets["bitmind"][0].digest)
        self.name(self.private.digest, rule=PRIVATE_RULE)
        self.name(self.targets["loophole"][0].digest, rule=testnet.OWN_RULE)

    def name(self, digest, rule=RULE, block=500, tao=TAO):
        self.node.burns.append(Burn(block, len(self.node.burns), "team", rule, digest, tao, 10**12, TAO))


class Mining(Listed):
    FILE = Path("strategies/square_video.json")

    def submit(self, block, file=FILE, rule=RULE, key="finder-1", since=1):
        self.node.block = block
        (self.root / "submit").mkdir(exist_ok=True)
        chain = TestChain(self.node, 6, self.root / "submit", since=since)
        submit(chain, SimpleNamespace(file=file, rule=rule, approved=lambda _, number: self.targets_in(number), anyway=False), WALLETS[key])
        return chain

    def targets_in(self, number):
        """What validators have approved by then."""
        return self.targets

    def test_votes_that_pass_while_this_command_waits_count(self):
        """It starts at the end of cycle 3, and from cycle 4 on nobody judges with this pack any more."""
        refused = {name: [replace(version, refused=4) for version in versions] for name, versions in self.targets.items()}
        self.targets_in = lambda number: self.targets if number < 4 else refused
        with self.assertRaisesRegex(SystemExit, "no listing pays|accept no rule"):
            self.submit(Cycle(3).seed + 7)
        self.assertEqual(self.node.published, [])

    def test_the_rehearsal_on_a_node_sends_what_this_command_lets_through(self):
        spec = spec_from_file_location("rehearse_testnet", "scripts/localnet/rehearse_testnet.py")
        script = module_from_spec(spec)
        spec.loader.exec_module(script)
        self.node.keys[6] |= {2: "finder-2", 3: "copycat"}
        packs = dict(zip(VERSIONS, self.targets["bitmind"]))
        for number, (key, rule, file, _) in enumerate(script.SENT):
            opens = Cycle(3 + number).opens
            if number == len(script.NAMED):
                with self.assertRaisesRegex(SystemExit, "closes what .* does is on chain since"):
                    self.submit(opens, Path("strategies/square_video_copy.json"), RULE, key)
            with patch("loophole.testnet.seal", lambda *_: b"locked"):
                self.submit(opens, Path(f"strategies/{file}.json"), rule, key)
            if number < len(script.NAMED):
                self.name(packs[script.NAMED[number]].digest, block=self.node.block)
        self.assertEqual([key for key, *_ in self.node.published if key != "validator-1"][::2], [key for key, *_ in script.SENT])

    def seal(self, cycle, key="finder-1", data=TRIM, late=0, store=5, commit=True, copy=None):
        """What a miner stores for one finding on the private rule."""
        chain, salt = TestChain(self.node, 6, self.root, since=1), key.encode().ljust(32, b".")
        if commit:
            self.node.published.append((key, cycle.opens + 10, naming(commitment(key, salt, data), PRIVATE_RULE)))
        lock = Lock(copy or owner_copy(new_key(self.secret)[1], salt, data), b"locked", opening(chain, cycle, 20) + late)
        self.node.published.append((key, cycle.seed + store, lock))

    def told(self, block, targets=None):
        """What `read` prints at a block."""
        self.node.block = block
        self.node.store |= {("Owner", key): "somebody" for key in self.node.keys[6].values()}
        path = self.root / "team-key.json"
        path.write_text(json.dumps({"secret": self.secret.hex()}), encoding="utf-8")
        output = io.StringIO()
        with redirect_stdout(output):
            read(TestChain(self.node, 6, self.root, since=1), SimpleNamespace(team_key=path, targets=targets or self.targets), 1)
        return output.getvalue()

    def check(self, cycle):
        (_, sent, digest), (_, shown, data) = self.node.published
        self.assertTrue(cycle.opens <= sent < cycle.seed <= shown <= cycle.closes, (sent, shown))
        self.assertEqual(digest, naming(commitment("finder-1", data[:32], data[32:]), RULE))
        self.assertEqual(data[32:], self.FILE.read_bytes())

    def test_commit_then_reveal_in_the_same_cycle(self):
        self.submit(Cycle(3).opens + 20)
        self.check(Cycle(3))

    def test_the_last_line_says_where_the_claim_is_and_when_it_is_judged(self):
        """An outside miner saw the command end without a word and could not tell whether the reveal had landed."""
        sealed = lambda key, salt, data, round: Lock(owner_copy(key, salt, data), b"locked", round)
        for cycle, file, rule, judged in ((3, self.FILE, RULE, 3), (4, Path("strategies/fee_trim.json"), PRIVATE_RULE, 24)):
            with self.subTest(rule), patch("loophole.testnet.seal", sealed):
                self.submit(Cycle(cycle).opens + 20, file, rule)
                last = self.output.getvalue().splitlines()[-1]
                self.assertIn(f"on chain in block {self.node.published[-1][1]}", last)
                self.assertIn(f"counts for cycle {cycle}", last)
                self.assertIn(f"when cycle {judged} closes, at block {Cycle(judged).closes}", last)

    def test_too_late_for_this_cycle_waits_for_the_next(self):
        self.submit(Cycle(3).seed - 5)
        self.check(Cycle(4))

    def test_the_first_read_says_how_far_it_is(self):
        """On a slow line it takes 20 minutes, and nothing is sent before it ends."""
        for block in (2170, 2171):  # where the tenth part ends, and where the next one starts
            self.name(self.targets["bitmind"][0].digest, block=block)
        output = io.StringIO()
        with redirect_stdout(output):
            chain = self.submit(Cycle(12).opens + 20)
        told = output.getvalue()
        shares = [int(share) for share in re.findall(r"read (\d+)% of 4339 blocks", told)]
        self.assertGreater(len(shares), 9)
        self.assertEqual(shares, sorted(set(shares)))
        self.assertEqual(shares[-1], 100)
        self.assertLess(told.index("nothing is sent"), told.index("% of"))
        self.assertLess(told.rindex("% of"), told.index("the seed is block"))
        at_once = TestChain(self.node, 6, self.root, since=1)
        at_once.advance()
        self.assertEqual(chain.burns, at_once.burns)
        self.check(Cycle(12))

    def test_a_short_read_says_nothing(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.submit(Cycle(2).opens + 20, since=499)
        self.assertNotIn("% of", output.getvalue())

    def test_a_stop_between_the_halves_loses_nothing(self):
        with patch.object(TestChain, "publish", stop_after_publish), self.assertRaises(KeyboardInterrupt):
            self.submit(Cycle(3).opens + 20)
        self.submit(Cycle(3).seed + 7)
        self.check(Cycle(3))

    def test_a_second_start_does_not_store_the_same_thing_again(self):
        """The block of the commitment decides who was first, so writing it anew would give the place away."""
        with patch.object(TestChain, "publish", stop_after_publish), self.assertRaises(KeyboardInterrupt):
            self.submit(Cycle(3).opens + 20)
        self.submit(Cycle(3).opens + 150)
        self.check(Cycle(3))
        self.assertLess(self.node.published[0][1], Cycle(3).opens + 30)
        self.submit(Cycle(3).closes - 1)
        self.assertEqual(len(self.node.published), 2)

    def test_a_finding_on_a_private_rule_is_sent_to_the_team_and_locked_for_the_others(self):
        fee_trim = Path("strategies/fee_trim.json")

        def seal(key, salt, data, round):
            return Lock(owner_copy(key, salt, data), b"locked", round)

        with patch("loophole.testnet.seal", seal):
            chain = self.submit(Cycle(3).opens + 20, fee_trim, PRIVATE_RULE)
        (_, _, digest), (_, shown, lock) = self.node.published
        self.assertGreaterEqual(shown, Cycle(3).seed)
        self.assertEqual(lock.round, opening(chain, Cycle(3), 20))
        self.assertEqual(read_copy(self.secret, lock.copy)[1], fee_trim.read_bytes())
        # The team sees it now, with what it earns.
        self.node.keys[6][2] = "copycat"
        self.node.published += [("copycat", shown, b"x" * 40)]
        told = self.told(self.node.block)
        self.assertRegex(told, r"finder-1 +cycle 3 +taoshi_before_fix +G 1\.\d\d")
        self.assertIn(fee_trim.read_text(encoding="utf-8").strip(), told)
        self.assertIn("2023-", told)  # when everybody else can read it
        self.assertNotIn("copycat", told)

    def test_nothing_is_sent_when_no_listing_pays_in_that_cycle(self):
        """On a private rule the team would read the finding for free."""
        cycle = Cycle(3)
        for name, burns in (("no listing", []), ("for a pack that nobody has", [(500, TAO, "0" * 64)]),
                            ("made too late", [(cycle.opens, TAO, None)]), ("too small", [(500, TAO // 100, None)])):
            for rule, file, digest in ((RULE, self.FILE, self.targets["bitmind"][0].digest),
                                       (PRIVATE_RULE, Path("strategies/fee_trim.json"), self.private.digest)):
                with self.subTest(name, rule=rule):
                    self.node.burns.clear()
                    for block, tao, other in burns:
                        self.name(other or digest, rule, block, tao)
                    with self.assertRaisesRegex(SystemExit, "no listing pays"):
                        self.submit(cycle.opens + 20, file, rule)
                    self.assertEqual(self.node.published, [])

    def test_a_team_cannot_stop_paying_by_naming_a_pack_that_nobody_has(self):
        """The miner is told that its claim may wait, and until when."""
        self.name("0" * 64, block=Cycle(3).opens - 1, tao=TAO // 100)
        self.submit(Cycle(3).opens + 20)
        self.assertEqual(len(self.node.published), 2)
        self.assertRegex(self.output.getvalue(), "waits for it, at most until cycle 23")

    def test_a_second_file_is_not_shown_to_all_if_validators_would_refuse_it(self):
        """A hotkey can have one claim that waits for a pack, for a fix, or to be readable. Everybody could read the second."""
        copy, empty = Path("strategies/square_video_copy.json"), ("0" * 64, Cycle(3).opens - 1)
        for name, pack, named, why in (("a pack was named", 1, empty, "still waits"), ("no fix is known", 1, None, "waits for a fix"),
                                       ("the hash came between them", 1, ("0" * 64, Cycle(3).opens + 100), "waits for a fix"),
                                       ("the pack cannot read them", 0, None, "cannot be read yet")):
            with self.subTest(name):
                self.node.published.clear()
                self.node.burns.clear()
                shutil.rmtree(self.root / "submit", ignore_errors=True)
                self.name(self.targets["bitmind"][pack].digest)
                if named:
                    self.name(named[0], block=named[1], tao=TAO // 100)
                self.submit(Cycle(3).opens + 20)
                with self.assertRaisesRegex(SystemExit, f"sent in cycle 3 {why}.*another hotkey"):
                    self.submit(Cycle(4).opens + 20, copy)
                self.assertEqual(len(self.node.published), 2)

    def test_only_a_claim_is_in_the_way_of_a_second_file(self):
        plain = self.root / "plain.json"
        plain.write_text(json.dumps(asdict(self.targets["bitmind"][1].pack.HONEST)), encoding="utf-8")
        for name, publish, file in (("it never landed", lambda *_: None, self.FILE), ("it was never shown", stop_after_publish, self.FILE),
                                    ("it gained nothing", TestChain.publish, plain)):
            with self.subTest(name):
                self.node.published.clear()
                self.node.burns.clear()
                shutil.rmtree(self.root / "submit", ignore_errors=True)
                self.name(self.targets["bitmind"][1].digest)
                self.name("0" * 64, block=Cycle(3).opens - 1, tao=TAO // 100)
                with patch.object(TestChain, "publish", publish):
                    try:
                        self.submit(Cycle(3).opens + 20, file)
                    except (SystemExit, KeyboardInterrupt):
                        pass
                before = len(self.node.published)
                self.submit(Cycle(4).opens + 20)
                self.assertEqual(len(self.node.published), before + 2)

    def test_a_miner_does_not_give_a_finding_away_when_its_fix_was_first(self):
        fixed, cycle = self.targets["bitmind"][2], Cycle(3)
        self.name(fixed.digest, block=600, tao=TAO // 100)
        for since in (0, 5):  # also while validators cannot run it yet
            self.targets["bitmind"][2] = accept(fixed.pack, since=since)
            with self.subTest(since=since), self.assertRaisesRegex(SystemExit, "closes what .* does is on chain since block 600"):
                self.submit(cycle.opens + 20)
            self.assertEqual(self.node.published, [])

    def test_a_pack_that_counts_long_after_the_claim_is_judged_stops_no_miner(self):
        fixed = self.targets["bitmind"][2]
        self.name(fixed.digest, block=600, tao=TAO // 100)
        self.targets["bitmind"][2] = accept(fixed.pack, since=40)
        self.submit(Cycle(3).opens + 20)
        self.assertEqual(len(self.node.published), 2)

    def test_a_refused_pack_stops_no_miner(self):
        fixed = self.targets["bitmind"][2]
        self.name(fixed.digest, block=600, tao=TAO // 100)
        self.targets["bitmind"][2] = accept(fixed.pack, refused=4)  # until then it judges
        with self.assertRaisesRegex(SystemExit, "closes what .* does is on chain"):
            self.submit(Cycle(3).opens + 20)
        self.node.keys[6][2] = "finder-2"
        for number, refused in ((3, 3), (4, 0)):
            self.targets["bitmind"][2] = accept(fixed.pack, refused=refused)
            self.submit(Cycle(number).opens + 20, key=f"finder-{number - 2}")
            self.assertEqual(len(self.node.published), 2 * (number - 2))

    def test_who_committed_before_the_fix_can_go_on_after_it(self):
        fixed, cycle = self.targets["bitmind"][2], Cycle(3)
        with patch.object(TestChain, "publish", stop_after_publish), self.assertRaises(KeyboardInterrupt):
            self.submit(cycle.opens + 20)
        self.name(fixed.digest, block=cycle.opens + 30, tao=TAO // 100)
        self.submit(cycle.opens + 40)
        self.assertEqual(len(self.node.published), 2)

    def test_a_listing_that_ends_within_the_cycle_is_not_enough(self):
        """What counts is the block of the commitment, and nobody knows it before."""
        last = Cycle.at(500 + LIFE)
        with self.assertRaisesRegex(SystemExit, "no listing pays"):
            self.submit(last.opens + 5)
        self.assertEqual(self.node.published, [])

    def test_a_pack_that_waits_does_not_hide_the_rules_of_the_one_in_force(self):
        text = "RULES |= {rule + '_v2': fix and fix + '_v2' for rule, fix in RULES.items()}\n"
        renamed = accept(variant(self.private.pack, self.root / "packs" / "renamed", text))
        self.targets["taoshi"].append(renamed)
        self.name(renamed.digest, PRIVATE_RULE, Cycle(2).opens + 5)
        with patch("loophole.testnet.seal", lambda key, salt, data, round: Lock(owner_copy(key, salt, data), b"locked", round)):
            self.submit(Cycle(3).opens + 5, Path("strategies/fee_trim.json"), PRIVATE_RULE)
        self.assertEqual(len(self.node.published), 2)

    def test_a_wrong_rule_never_shows_a_finding_in_the_open(self):
        trim, start = Path("strategies/fee_trim.json"), Cycle(3).opens + 20
        with self.assertRaisesRegex(SystemExit, "taoshi_before_fix"):  # it says which rules there are
            self.submit(start, trim, "taoshi_before")
        with redirect_stderr(io.StringIO()) as error, self.assertRaises(SystemExit):
            main(["submit", str(trim), "--as", "finder-1"])
        self.assertIn("--rule", error.getvalue())
        with patch.object(TestChain, "publish", stop_after_publish), self.assertRaises(KeyboardInterrupt):
            self.submit(start, trim, PRIVATE_RULE)
        with self.assertRaisesRegex(SystemExit, "taoshi_before_fix"):  # started with this one
            self.submit(Cycle(3).seed + 5, trim, RULE)
        self.assertEqual(len(self.node.published), 1)

    def test_after_the_cycle_has_closed_nothing_is_shown(self):
        with patch.object(TestChain, "publish", stop_after_publish), self.assertRaises(KeyboardInterrupt):
            self.submit(Cycle(3).opens + 20)
        for block in (Cycle(3).closes - 3, Cycle(3).closes):  # a transaction needs a few blocks
            with self.subTest(block=block), self.assertRaisesRegex(SystemExit, "closes"):
                self.submit(block)
            self.assertEqual(len(self.node.published), 1)

    def test_a_reveal_that_lands_too_late_is_no_success(self):
        with patch.object(TestChain, "publish", stop_after_publish), self.assertRaises(KeyboardInterrupt):
            self.submit(Cycle(3).opens + 20)
        publish = TestChain.publish

        def slow(chain, *args):
            chain.sub.block += 100
            publish(chain, *args)

        with patch.object(TestChain, "publish", slow), self.assertRaisesRegex(SystemExit, "landed after"):
            self.submit(Cycle(3).seed + 5)

    def test_one_miner_cannot_keep_the_team_from_reading_the_others(self):
        self.node.keys[6] |= {2: "far", 3: "farther", 4: "unknown move"}
        self.seal(Cycle(3), "far", late=2**63)
        self.seal(Cycle(3), "farther", late=10**13)
        self.seal(Cycle(3), "unknown move", b'{"\x1b[2Jname": 1}')
        self.seal(Cycle(3))
        told = self.told(Cycle(3).closes)
        self.assertNotIn("far", told)  # a lock for another moment never counts
        self.assertRegex(told, "finder-1 +cycle 3")
        self.assertIn("the pack cannot read it", told)
        self.assertNotIn("\x1b", told)
        self.assertIn("\\x1b[2Jname", told)

    def test_the_team_sees_what_counts_and_nothing_else(self):
        self.node.keys[6] |= {2: "early", 3: "late", 4: "silent", 5: "another file", 6: "own key", 7: "empty", 8: "open rule"}
        public, salt = new_key(self.secret)[1], b"own key".ljust(32, b".")
        once = new_key()[0]  # not made from the file, so no validator can make this copy again
        sealed = new_key(once)[1] + Box(PrivateKey(once), PublicKey(public)).encrypt(salt + TRIM, bytes(24)).ciphertext
        self.seal(Cycle(3), "own key", copy=sealed)
        self.assertEqual(read_copy(self.secret, sealed), (salt, TRIM))
        self.node.published.append(("empty", Cycle(3).opens, naming(commitment("empty", bytes(32), b""), PRIVATE_RULE)))
        self.seal(Cycle(3), "empty", commit=False, copy=b"x" * 80)
        self.node.published.append(("open rule", Cycle(3).opens, naming(commitment("open rule", b"open rule".ljust(32, b"."), TRIM), RULE)))
        self.seal(Cycle(3), "open rule", commit=False)
        self.seal(Cycle(3), "another file", copy=owner_copy(new_key(self.secret)[1], b"another file".ljust(32, b"."), b"{}"))
        self.seal(Cycle(3), "early", store=-1)
        self.seal(Cycle(3), "late", store=61)
        self.seal(Cycle(3), "silent", commit=False)
        self.seal(Cycle(3))
        self.node.published.append(("finder-1", Cycle(3).closes + 5, b"something new"))  # hides nothing
        told = self.told(Cycle(4).opens)
        self.assertEqual([name for name in self.node.keys[6].values() if name in told], ["finder-1"])

    def test_the_team_reads_a_finding_of_a_miner_that_has_left(self):
        self.seal(Cycle(3))
        there = dict(self.node.keys[6])
        self.node.store["Owner", "finder-1"] = "somebody"
        with patch.object(TestChain, "keys", lambda chain, block: {
                key: uid for uid, key in there.items() if key != "finder-1" or block is None or block < Cycle(4).opens}):
            self.assertIn("finder-1", self.told(Cycle(5).opens))

    def test_any_team_reads_its_own_findings_with_its_own_key(self):
        self.seal(Cycle(3))
        others = story(self.root / "others", new_key()[1].hex(), 20)
        mine = {"bitmind": others["bitmind"], "another name": self.targets["taoshi"]}
        self.assertIn("finder-1", self.told(Cycle(4).opens, mine))
        self.name(others["taoshi"][0].digest, PRIVATE_RULE)
        self.assertNotIn("finder-1", self.told(Cycle(4).opens, others))

    def test_a_private_file_has_to_leave_room_for_the_lock(self):
        big = self.root / "big.json"
        big.write_bytes(b"x" * 433)
        with self.assertRaisesRegex(SystemExit, "432 fit"):
            self.submit(Cycle(3).opens, big, PRIVATE_RULE)
        self.assertEqual(self.node.published, [])

    def test_a_miner_without_a_uid_is_told_what_to_do(self):
        self.node.keys[6] = {0: "validator-1"}
        with self.assertRaisesRegex(SystemExit, "btcli subnets register --netuid 6"):
            self.submit(Cycle(3).opens)
        self.assertEqual(self.node.published, [])

    def test_a_file_that_does_not_fit_is_refused_before_anything_is_sent(self):
        big = self.root / "big.json"
        big.write_bytes(b"x" * 481)
        with self.assertRaises(SystemExit):
            self.submit(Cycle(3).opens, big)
        self.assertEqual(self.node.published, [])


if __name__ == "__main__":
    unittest.main()


class Searched(Listed):
    """What `verify` says about the search itself. An open listing alone does not tell whether anybody looked."""
    SQUARE = {"name": "a", "deliver": {tier: [640, 640] for tier in ("480p", "720p", "1080p")}}
    TRIM = json.loads(TRIM)

    def row(self, hotkey, gain, plan=None, rule=PRIVATE_RULE, **more):
        return {"hotkey": hotkey, "rule": rule, "lower_bound": gain, **({"strategy": plan} if plan else {}), **more}

    def said(self, *rows, target="taoshi", awards=(), last=9):
        """The lines about each listed rule."""
        self.node.block = Cycle(last + 1).opens + 50
        chain = TestChain(self.node, 6, self.root, since=1)
        chain.burns = [*self.node.burns]
        rounds = [{"cycle": 3 + n, "rounds": [{"round_id": f"{target}-{3 + n}", "block_hash": "ab" * 32, "findings": [row]}]}
                  for n, row in enumerate(rows)]
        lines = testnet.searched(chain, [{"awards": [{"listing": "500-1", "rao": rao} for rao in awards]}],
                                 [*rounds, {"cycle": last, "rounds": []}], self.targets)
        found = {}
        for line in lines:
            if not line.startswith(" "):
                about = found[line.partition(",")[0]] = []
            about.append(line.strip())
        return found

    def test_a_rule_that_nobody_tried_does_not_look_like_one_that_held(self):
        found = self.said()
        self.assertEqual(found.keys(), {RULE, PRIVATE_RULE, testnet.OWN_RULE})
        self.assertEqual(found[PRIVATE_RULE], [f"{PRIVATE_RULE}, 800.000 alpha on offer", "no plan opened yet"])

    def test_plans_count_once_and_the_best_one_is_named(self):
        same = {**self.TRIM, "name": "another"}  # a name changes nothing
        found = self.said(self.row("ann", 1.49, self.TRIM), self.row("bob", 1.49, same), self.row("ann", 0.8, {"name": "", "orders": [[0, 5]]}),
                          awards=[400 * 10**9])
        self.assertEqual(found[PRIVATE_RULE], [f"{PRIVATE_RULE}, 400.000 alpha on offer", "2 different plans opened by 2 hotkeys, best G 1.49"])

    def test_what_attacks_the_fix_belongs_to_the_listing_that_pays_for_it(self):
        self.name(self.targets["bitmind"][2].digest, block=501)
        found = self.said(self.row("ann", 1.11, self.SQUARE, rule="bitmind_after_fix"), target="bitmind")
        self.assertEqual(found.keys(), {RULE, PRIVATE_RULE, testnet.OWN_RULE})
        self.assertEqual(found[RULE][1:], ["no plan opened yet", "with its fix, bitmind_after_fix: 1 plan opened by 1 hotkey, best G 1.11"])

    def test_a_file_that_only_a_later_pack_can_read_gets_its_g(self):
        row = self.row("ann", None, rule=RULE, unread=json.dumps(self.SQUARE))
        self.assertEqual(self.said(row, target="bitmind")[RULE][1], "1 plan opened by 1 hotkey, none that the pack can read")
        self.name(self.targets["bitmind"][1].digest, block=501)
        self.assertRegex(self.said(row, target="bitmind")[RULE][1], r"^1 plan opened by 1 hotkey, best G 2\.\d\d$")

    def test_what_never_opened_is_no_try(self):
        self.assertEqual(self.said(self.row("ann", None, reason="no valid reveal"))[PRIVATE_RULE][1], "no plan opened yet")

    def test_a_listing_offers_nothing_if_it_ended_or_validators_do_not_know_its_pack(self):
        self.name("a" * 64, rule="no_such_rule")
        found = self.said(last=Cycle.at(500 + LIFE).number + 1)
        self.assertEqual(found.keys(), {RULE, PRIVATE_RULE, testnet.OWN_RULE})
        self.assertEqual(found[PRIVATE_RULE][0], f"{PRIVATE_RULE}, 0.000 alpha on offer")
