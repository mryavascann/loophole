"""What a validator reads from the chain, without a node.

`recorded_blocks.json` holds real blocks of a local subtensor v601 node, decoded by the SDK. Each one
carries one transaction made for this test. Long arguments of the block author's own calls are cut out.
"""

from copy import deepcopy
import json
from pathlib import Path
from random import Random
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from loophole.budget import ALPHA, TAO, Budget, minimum_fee
from loophole.burns import has_burn, listings, message, miner_pay
from loophole.chain import OWNER, Burn, Chain, commitment
from loophole.localnet_demo import holding, without_fix
from loophole.subtensor_chain import SubtensorChain, steps
from loophole.validator import PACKS, Round, open_listing, owed, pack_hash, pay

RECORDED = json.loads(Path(__file__).with_name("recorded_blocks.json").read_text(encoding="utf-8"))
NETUID, TEAM = RECORDED["netuid"], RECORDED["team"]
BLOCKS = RECORDED["blocks"]


def read(recorded, netuid=NETUID):
    return listings(recorded["block"], recorded["extrinsics"], recorded["events"], netuid, recorded["registration_cost"])


class RecordedBlocks(unittest.TestCase):
    def test_a_batch_with_a_burn_and_a_message_is_a_listing(self):
        good = BLOCKS["listing"]
        burns = read(good)
        self.assertEqual(burns, [Burn(good["block"], good["index"], TEAM, "bitmind_before_fix", "ab" * 32,
                                      110 * TAO, RECORDED["alpha"], good["registration_cost"])])
        self.assertGreaterEqual(burns[0].tao, minimum_fee(burns[0].registration_cost))
        budget = Budget(burns)
        budget.at(good["block"] + 1)
        self.assertEqual([listing.id for listing in budget.listings.values()], [f"{good['block']}-{good['index']}"])

    def test_everything_else_is_not_a_listing(self):
        burned = {name: has_burn(block["events"], NETUID) for name, block in BLOCKS.items() if name != "listing"}
        self.assertEqual(burned, {
            "malformed message": True, "burn without a message": True, "burn and message, not in a batch_all": True,
            "two listings in one batch": True, "burn after message": True, "through a proxy": True,
            "message without a burn": False, "failed batch": False, "failed batch, price limit": False,
            "another subnet": False})
        for name in burned:
            with self.subTest(name):
                self.assertEqual(read(BLOCKS[name]), [])

    def test_a_burn_on_another_subnet_counts_only_there(self):
        self.assertEqual(len(read(BLOCKS["another subnet"], netuid=7)), 1)

    def test_the_hotkey_in_the_burn_event_is_not_the_lister(self):
        """Anybody can name any hotkey there, for example the one of a team it wants to speak for."""
        event = next(e for e in BLOCKS["listing"]["events"] if e["event_id"] == "AddStakeBurn")
        self.assertNotEqual(event["attributes"]["hotkey"], TEAM)
        self.assertEqual(event["attributes"]["alpha"], RECORDED["alpha"] + 1)  # nor is its amount what was burned

    def test_two_listings_in_one_block_keep_their_order(self):
        block = deepcopy(BLOCKS["listing"])
        index, last = block["index"], len(block["extrinsics"])
        block["extrinsics"].append(block["extrinsics"][index])
        block["events"] += [{**e, "extrinsic_idx": last} for e in block["events"] if e["extrinsic_idx"] == index]
        Random(1).shuffle(block["events"])
        block["events"] = [e for e in block["events"] if e["event_id"] in ("AddStakeBurn", "AlphaBurned")]
        self.assertEqual([burn.index for burn in read(block)], [index, last])

    def test_message(self):
        self.assertEqual(message("rule_1", "0" * 64), "loophole:list:rule_1:" + "0" * 64)
        for rule, digest in (("a:b", "0" * 64), ("", "0" * 64), ("rule", "0" * 63), ("rule", "A" * 64), ("r" * 65, "0" * 64)):
            with self.assertRaises(ValueError):
                message(rule, digest)


class Node:
    """The answers of a node, by block."""

    def __init__(self, blocks, storage):
        self.blocks, self.storage, self.finalized_block = blocks, storage, max(blocks)

    def query(self, item, params=(), block=None):
        if item == ("System", "Events"):
            return self.blocks[block]["events"]
        value = self.storage[item[1]]
        return value(block, *params) if callable(value) else value

    def block_info(self, block):
        return SimpleNamespace(extrinsics=self.blocks[block]["extrinsics"])

    def runtime(self, method, params, block):
        return self.blocks[block]["registration_cost"]


def connect(node, since=None):
    with patch.dict("sys.modules", bittensor=SimpleNamespace(Subtensor=lambda endpoint: node)):
        chain = SubtensorChain("", NETUID, None, [], since=since)
    return chain


def epoch(*emissions):
    return {"events": [{"event_id": "IncentiveAlphaEmittedToMiners", "extrinsic_idx": None,
                        "attributes": {"netuid": index, "emissions": rao}} for index, rao in emissions]}


class ReadFromTheNode(unittest.TestCase):
    STORAGE = {"Keys": lambda block, netuid, uid: ("owner", "finder", "finder" if block < 12 else "newcomer", "owner-2")[uid],
               "Owner": lambda block, key: "alice" if key.startswith("owner") else "somebody", "SubnetOwner": "alice"}

    def setUp(self):
        self.enterContext(patch("pathlib.Path.mkdir"))

    def test_burns_come_with_the_cost_of_their_own_block(self):
        first, second = BLOCKS["listing"], deepcopy(BLOCKS["listing"])
        second["registration_cost"] += 1
        node = Node({7: first, 8: BLOCKS["failed batch"], 9: second}, {})
        self.assertEqual([(burn.block, burn.registration_cost - first["registration_cost"])
                          for burn in connect(node, since=7).burns], [(7, 0), (9, 1)])

    def test_every_block_is_read_once_whatever_the_steps(self):
        def step(chain, blocks):
            for block in blocks:
                chain.advance(block)
            return chain.burns

        node = Node({number: BLOCKS["listing"] for number in range(1, 9)}, {})
        whole = connect(node, since=3).burns
        node.finalized_block = 3
        chain = connect(node, since=3)
        node.finalized_block = 8
        self.assertEqual(step(chain, (5, 4, 8)), whole)
        self.assertEqual([burn.block for burn in whole], [3, 4, 5, 6, 7, 8])

    def test_pay_goes_to_the_uids_of_the_block_before_and_never_to_the_owner(self):
        """An epoch runs first in its block. UID 2 changes hands later in block 12."""
        node = Node({12: epoch((NETUID, [5, 0, 70, 9]))}, self.STORAGE)
        self.assertEqual(connect(node).payouts, [(12, {"finder": 70})])

    def test_epochs_without_pay_and_of_other_subnets_are_nothing(self):
        node = Node({12: epoch((NETUID, [0, 0, 0, 0])), 13: epoch((NETUID + 1, [0, 7, 0, 0]))}, self.STORAGE)
        self.assertEqual(connect(node, since=12).payouts, [])

    def test_pay_from_a_second_mechanism_of_the_subnet_counts(self):
        events = epoch((NETUID, [1, 2]), (NETUID + 4096, [0, 3]), (NETUID + 1, [9, 9]))["events"]
        self.assertEqual(miner_pay(events, NETUID), [1, 5])

    def test_slot(self):
        node = Node({12: {"events": []}}, {"SubnetEmissionWeights": [0, 0, 18, 41, 41], "Tempo": 360,
                                           "SubnetAlphaOutEmission": ALPHA})
        self.assertEqual(connect(node).slot, Chain.slot)
        node.storage["SubnetAlphaOutEmission"] = 0
        self.assertEqual(connect(node).slot, 1)  # nobody is paid, but the round must not stop

    def test_a_row_does_not_ask_again_for_what_was_paid_while_it_waited(self):
        """The rate limit holds a new row back until block 120. The epoch at 115 pays the whole debt."""
        node = Node({number: {"events": []} for number in range(12, 200)}, {**self.STORAGE, "LastUpdate": [20] * 4,
                    "WeightsSetRateLimit": 100, "Uids": 1})
        node.blocks[115] = epoch((NETUID, [0, 0, 70, 0]))
        node.finalized_block = 30
        chain = connect(node)
        chain.validator = SimpleNamespace(hotkey=SimpleNamespace(ss58_address="validator"))
        node.block = 32
        node.finalized_block = 199
        chain.wait_for_weights()
        self.assertEqual((chain.block, chain.payouts), (120, [(115, {"newcomer": 70})]))


class Steps(unittest.TestCase):
    def test_a_debt_is_never_rounded_down(self):
        self.assertEqual(steps({OWNER: 1.0, "a": 0.0}), {OWNER: 65535, "a": 0})
        self.assertEqual(steps({OWNER: 0.0, "a": 1.0}), {OWNER: 0, "a": 65535})
        self.assertEqual(steps({OWNER: 1 - 1e-12, "a": 1e-12}), {OWNER: 65535, "a": 1})
        rng = Random("steps")
        for _ in range(1000):
            share = rng.random()
            row = steps({OWNER: 1 - share, "a": share})
            self.assertGreaterEqual(row["a"] / sum(row.values()), share - 1e-15)
            self.assertLess(row["a"] / sum(row.values()), share + 2 / 65535)


class TheCustomersCase(unittest.TestCase):
    """The same case as `loophole.localnet_demo`, on the stand-in chain."""

    def test_the_fix_arrives_with_a_new_pack_hash_and_settles_the_second_finder(self):
        root = Path(f"test-{uuid4().hex}").resolve()
        self.addCleanup(shutil.rmtree, root)
        chain, rule, salt = Chain(root), "bitmind_before_fix", b"s" * 32
        files = {key: Path(f"strategies/{name}.json").read_bytes() for key, name in {
            "finder-1": "always_480p", "finder-2": "square_video", "copycat": "square_video_copy"}.items()}
        before = PACKS[rule], pack_hash(rule)
        with holding(without_fix(rule, root / "unfixed"), rule):
            self.assertNotEqual(pack_hash(rule), before[1])
            open_listing(chain, "team", rule, 15 * TAO, 100 * ALPHA)
            audit = Round(chain, "round-1", rule, 3)
            for key, data in files.items():
                audit.commit(key, commitment(key, salt, data))
            for key, data in files.items():
                audit.reveal(key, salt, data)
            report = audit.finish()
        self.assertEqual((PACKS[rule], pack_hash(rule)), before)
        self.assertEqual([row["decision"] for row in report["findings"]], ["accepted", "pending", "pending"])
        self.assertEqual(report["owed"], [["finder-1", 40 * ALPHA]])
        self.assertEqual(Round(chain, "too-early", "bitmind_after_fix", 0).finish()["settled"], [])
        open_listing(chain, "team", rule, TAO, 5 * ALPHA)
        report = Round(chain, "round-2", "bitmind_after_fix", 0).finish()
        self.assertEqual([(row["hotkey"], sum(award["rao"] for award in row["awards"])) for row in report["settled"]],
                         [("finder-2", 22 * ALPHA)])  # half of 80% of 105, minus the 40
        while owed(chain):
            chain.advance()
            pay(chain)
        self.assertEqual({key for _, paid in chain.payouts for key in paid}, {"finder-1", "finder-2"})


if __name__ == "__main__":
    unittest.main()
