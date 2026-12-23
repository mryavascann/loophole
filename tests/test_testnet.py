"""The commands for the public test network, against a stand-in for the SDK. The real one is tried on a local node."""

from argparse import ArgumentTypeError
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from loophole import testnet
from loophole.budget import TAO
from loophole.chain import OWNER, Burn, commitment
from loophole.live import Cycle, Version, naming
from loophole.testnet import (HOTKEYS, MAINNET, RULE, TEAM, TESTNET, VERSIONS, PublicChain, Setup, main, plan, refusal,
                              signer, submit, up)

DEFAULTS = {"Tempo": 360, "MinAllowedWeights": 8, "CommitRevealWeightsEnabled": True, "Burn": TAO // 1000}


def account(name):
    key = SimpleNamespace(ss58_address=name)
    return key


WALLETS = {**{hot: SimpleNamespace(coldkeypub=account(cold), coldkey=account(cold), hotkey=account(hot))
              for hot, cold in HOTKEYS.items()},
           TEAM: SimpleNamespace(coldkeypub=account(TEAM), coldkey=account(TEAM), hotkey=account("none"))}


class Node:
    """A chain with one subnet of a stranger. `execute` changes its storage the way the real calls do."""

    def __init__(self):
        self.block, self.calls, self.burns, self.published = 1000, [], [], []
        self.store = {("SubnetOwnerHotkey", 5): "stranger", ("SubnetOwner", 5): "stranger"}
        self.keys = {5: {0: "stranger"}}
        self.refuse = 0
        self.money = {"loophole-owner": 10 * TAO}  # all test TAO arrives here
        self.balances = SimpleNamespace(get=lambda address: SimpleNamespace(rao=self.money.get(address, 0)))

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
        if self.refuse:
            self.refuse -= 1
            return SimpleNamespace(success=False, data=None)
        op, given, data = intent.op, intent.given, None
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

    def __init__(self, node, netuid=None, root=Path("runs"), genesis=TESTNET):
        self.sub, self.netuid, self.root, self.genesis = node, netuid, root, genesis
        self.bt, self.floor, self.block, self.unread = Intents(), TAO, node.block, None
        self.miners, self.payouts, self.extrinsics = {}, [], []

    @property
    def burns(self):
        return self.sub.burns

    def advance(self, to=None):
        self.sub.wait_for_block(to)
        self.block = self.sub.block
        return self.block

    def query(self, item, *params, block=None):
        if item == "TotalHotkeyAlpha":
            return self.sub.store.get((item, *params), 0)
        return super().query(item, *params, block=block)

    def record(self, call, signer, result):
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
        seen = [(at, data.hex()) for key, at, data in self.sub.published if key == hotkey and at <= block]
        return seen[-1] if seen else None

    def wait_final(self, block):
        self.sub.wait_for_block(block)
        return self.sub.block


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(f"test-{uuid4().hex}")
        self.root.mkdir()
        self.addCleanup(shutil.rmtree, self.root)
        self.node, self.output = Node(), io.StringIO()
        self.enterContext(redirect_stdout(self.output))

    def setup(self, netuid=None):
        args = SimpleNamespace(max_cost=3, max_burn=TAO // 50, record=self.root / "testnet.json",
                               versions={name: Version(None, letter * 64) for name, letter in zip(VERSIONS, "abc")})
        chain = TestChain(self.node, netuid, self.root)
        found = Setup(chain, args, WALLETS)
        if netuid is None:
            found.find()
        return found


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
        with patch.object(testnet, "PublicChain", lambda *_: TestChain(node, 6, folder, MAINNET)), \
                patch.object(testnet, "dev_wallet", lambda *_: WALLETS["finder-1"]), \
                patch.object(testnet, "story", lambda folder: {"bitmind": [None] * 3}):
            for command in (["up"], ["list", "with_fix"], ["submit", "strategies/honest.json", "--as", "finder-1"],
                            ["validate", "--as", "validator-1", "--once"]):
                with self.subTest(command=command[0]), self.assertRaisesRegex(SystemExit, "mainnet"):
                    main(["--dev", "--record", str(record), *command])
        self.assertEqual((node.calls, node.published), ([], []))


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
                ("AddStake", "validator-2"), ("list_rule", "a" * 64)]

    def test_up_does_everything_once_and_then_nothing(self):
        first = self.setup()
        up(first.chain, first)
        self.assertEqual(self.node.calls, self.EXPECTED)
        self.assertEqual(json.loads((self.root / "testnet.json").read_text())["netuid"], 6)
        again = self.setup(6)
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
        self.node.refuse = 2
        up(first.chain, first)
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
        with patch.object(TestChain, "burns", []), self.assertRaisesRegex(SystemExit, "does not show"):
            up(first.chain, first)
        self.assertEqual(self.node.calls, self.EXPECTED)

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
        """1 for the subnet, 1 for each stake, 1.1 to list, 0.02 for each of four hotkeys, 0.5 to each wallet for fees."""
        first = self.setup()
        self.assertTrue(plan(first.chain, first))
        self.node.money["loophole-owner"] = 5 * TAO
        self.assertFalse(plan(first.chain, first))
        self.assertIn("needs 6.18 TAO and has 5", self.output.getvalue())
        self.assertEqual(self.node.calls, [])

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
        self.chain = TestChain(self.node, 6, self.root)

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


class Mining(Base):
    FILE = Path("strategies/square_video.json")

    def setUp(self):
        super().setUp()
        self.node.keys[6] = {0: "validator-1", 1: "finder-1"}

    def submit(self, block, file=FILE):
        self.node.block = block
        chain = TestChain(self.node, 6, self.root)
        submit(chain, SimpleNamespace(file=file, rule=RULE), WALLETS["finder-1"])

    def check(self, cycle):
        (_, sent, digest), (_, shown, data) = self.node.published
        self.assertTrue(cycle.opens <= sent < cycle.seed <= shown <= cycle.closes, (sent, shown))
        self.assertEqual(digest, naming(commitment("finder-1", data[:32], data[32:]), RULE))
        self.assertEqual(data[32:], self.FILE.read_bytes())

    def test_commit_then_reveal_in_the_same_cycle(self):
        self.submit(Cycle(3).opens + 20)
        self.check(Cycle(3))

    def test_too_late_for_this_cycle_waits_for_the_next(self):
        self.submit(Cycle(3).seed - 5)
        self.check(Cycle(4))

    def test_a_stop_between_the_halves_loses_nothing(self):
        with patch.object(TestChain, "wait_final", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.submit(Cycle(3).opens + 20)
        self.submit(Cycle(3).seed + 7)
        self.check(Cycle(3))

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
