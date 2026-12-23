"""A finding on a live rule: its team reads it first, everybody else after the embargo, and the pay is the same."""

from contextlib import redirect_stdout
from dataclasses import replace
import io
from pathlib import Path
import shutil
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from loophole.chain import commitment
from loophole.demo import ANY_FRAME, FIRST_DRAFT, WITH_FIX
from loophole.live import Cycle, Validator, accept, audit, naming
from loophole.packs import variant
from loophole.subtensor_chain import SubtensorChain
from loophole.validator import read_ledger
from targets.bitmind_sn34 import pack as bitmind
from tests.test_live import COPY, FEE, RULE, SALT, SQUARE, History, Live, Stored

try:
    from loophole.private import MAX_FILE, Lock, envelope, new_key, owner_copy, read_copy, round_at, seal, signature, time_of, unlock
except ModuleNotFoundError as error:
    if error.name != "nacl":
        raise
    raise unittest.SkipTest("needs PyNaCl") from error

EMBARGO = 3
SECRET, PUBLIC = new_key()


class PrivateHistory(History):
    """A block takes 12 seconds here, and locked bytes open when the head of the chain is late enough."""

    def play(self, key, cycle, data, rule=RULE, *, copy=None, locked=None, late=0, reveal=5):
        self.store(key, cycle.opens + 10, naming(commitment(key, SALT, data), rule))
        opens = round_at(1000 * 12 * (cycle.seed + EMBARGO * 360)) + late
        self.store(key, cycle.seed + reveal, Lock(owner_copy(PUBLIC, SALT, data) if copy is None else copy,
                                                  SALT + data if locked is None else locked, opens))


class PrivateStored(Stored):
    def read_commitment(self, key, block):
        seen = [(at, data) for at, data in self.history.stored[key] if at <= block]
        return (seen[-1][0], "" if isinstance(seen[-1][1], Lock) else seen[-1][1].hex()) if seen else None

    def read_lock(self, key, block):
        seen = [(at, data) for at, data in self.history.stored[key] if at <= block]
        return seen[-1] if seen and isinstance(seen[-1][1], Lock) else None

    def time_at(self, block):
        return 1000 * 12 * block

    block_time = 12_000

    def unlock(self, lock):
        if round_at(self.time_at(self.history.head)) < lock.round:
            raise ConnectionError("this round has no signature yet")
        return None if lock.locked == b"broken" else lock.locked


class Private(Live):
    def setUp(self):
        super().setUp()
        self.history = PrivateHistory()
        secret = f"\nOWNER_KEY = {PUBLIC.hex()!r}\nEMBARGO = {EMBARGO}\n"
        self.draft, self.any_frame, self.fixed = packs = [
            variant(bitmind, self.root / "packs" / name, text + secret) for name, text in
            (("private_first_draft", FIRST_DRAFT), ("private_any_frame", ANY_FRAME), ("private_with_fix", WITH_FIX))]
        self.targets = {"bitmind": [accept(pack) for pack in packs]}

    def validator(self, name):
        return Validator(PrivateStored(self.history, self.root / name), self.targets, first=1)

    def test_nothing_is_judged_before_the_embargo_ends_and_then_it_is_paid(self):
        self.list(100, self.any_frame)
        self.history.play("ann", Cycle(1), SQUARE)
        watcher = self.validator("watcher")
        self.run_until(watcher, Cycle(EMBARGO))
        self.assertEqual(self.awards(watcher), {})
        self.run_until(watcher, Cycle(1 + EMBARGO))
        self.assertGreater(self.awards(watcher)["ann"], 0)

    def test_the_team_reads_it_at_once_and_nobody_else_can(self):
        self.history.play("ann", Cycle(1), SQUARE)
        _, lock = self.history.stored["ann"][-1]
        self.assertEqual(read_copy(SECRET, lock.copy), (SALT, SQUARE))
        self.assertIsNone(read_copy(new_key()[0], lock.copy))
        self.assertNotIn(SQUARE[:16], lock.copy)

    def test_a_miner_that_sends_the_team_something_else_is_not_paid(self):
        """Everybody can make the team's copy again from the opened file, so a wrong one shows."""
        other = new_key()[1]
        for name, wrong in (("garbage", b"x" * 200), ("another file", owner_copy(PUBLIC, SALT, COPY)),
                            ("another key", owner_copy(other, SALT, SQUARE)), ("nothing", b"")):
            with self.subTest(name):
                self.history = PrivateHistory()
                self.list(100, self.any_frame)
                self.history.play("bob", Cycle(1), SQUARE, copy=wrong)
                self.history.play("cat", Cycle(1), SQUARE)
                watcher = self.validator(name.replace(" ", "-"))
                self.run_until(watcher, Cycle(1 + EMBARGO))
                self.assertEqual(set(self.awards(watcher)), {"cat"})

    def test_a_lock_that_is_broken_or_opens_at_another_time_does_not_count_and_stops_nobody(self):
        for name, change in (("broken", {"locked": b"broken"}), ("early", {"late": -1}), ("late", {"late": 10**6}),
                             ("short", {"locked": b"x"}), ("empty", {"locked": b""})):
            with self.subTest(name):
                self.history = PrivateHistory()
                self.list(100, self.any_frame)
                self.history.play("bob", Cycle(1), SQUARE, **change)
                self.history.play("cat", Cycle(1), SQUARE)
                watcher = self.validator(name)
                self.run_until(watcher, Cycle(1 + EMBARGO))
                self.assertEqual(set(self.awards(watcher)), {"cat"})

    def test_an_open_reveal_does_not_count_on_a_private_rule(self):
        self.list(100, self.any_frame)
        History.play(self.history, "ann", Cycle(1), SQUARE)
        watcher = self.validator("watcher")
        self.run_until(watcher, Cycle(1 + EMBARGO))
        self.assertEqual(self.awards(watcher), {})

    def test_the_order_of_commitments_decides_and_not_when_a_lock_opens(self):
        self.list(100, self.any_frame)
        self.history.play("ann", Cycle(1), SQUARE)
        self.history.play("copycat", Cycle(2), COPY)
        self.list(3 * 360 + 1, self.fixed, tao=10**7, alpha=1)
        watcher = self.validator("watcher")
        self.run_until(watcher, Cycle(5 + EMBARGO))
        awards = self.awards(watcher)
        self.assertGreater(awards["ann"], 0)
        self.assertFalse(awards.get("copycat"))

    def test_a_late_or_restarted_validator_reaches_the_same_ledger(self):
        self.list(100, self.any_frame)
        self.history.play("ann", Cycle(1), SQUARE)
        self.history.play("copycat", Cycle(2), COPY)
        steady, stopped = self.validator("steady"), "stopped"
        for number in range(1, 5 + EMBARGO):
            self.run_until(steady, Cycle(number))
            if number in (2, 1 + EMBARGO):
                self.run_until(self.validator(stopped), Cycle(number))
        self.run_until(self.validator(stopped), Cycle(4 + EMBARGO))
        late = self.validator("late")
        self.run_until(late, Cycle(4 + EMBARGO))
        self.assertTrue(read_ledger(steady.chain))
        self.assertEqual(read_ledger(steady.chain), read_ledger(late.chain))
        self.assertEqual(read_ledger(steady.chain), read_ledger(self.validator(stopped).chain))

    def test_a_crash_after_the_judging_is_repeated_from_the_last_saved_state(self):
        self.list(100, self.any_frame)
        self.history.play("ann", Cycle(1), SQUARE)
        crashing, steady = self.validator("crashing"), self.validator("steady")
        for one in (crashing, steady):
            self.run_until(one, Cycle(EMBARGO))
        with patch.object(Validator, "save", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.run_until(crashing, Cycle(1 + EMBARGO))
        self.run_until(steady, Cycle(1 + EMBARGO))
        again = self.validator("crashing")
        self.run_until(again, Cycle(1 + EMBARGO))
        self.assertEqual(read_ledger(again.chain), read_ledger(steady.chain))

    def test_a_beacon_that_does_not_answer_stops_the_round_instead_of_losing_the_claim(self):
        self.list(100, self.any_frame)
        self.history.play("ann", Cycle(1), SQUARE)
        watcher = self.validator("watcher")
        self.run_until(watcher, Cycle(EMBARGO))
        with patch.object(PrivateStored, "unlock", side_effect=ConnectionError), self.assertRaises(ConnectionError):
            self.run_until(watcher, Cycle(1 + EMBARGO))
        again = self.validator("watcher")
        self.run_until(again, Cycle(1 + EMBARGO))
        self.assertGreater(self.awards(again)["ann"], 0)

    def test_versions_of_one_rule_must_share_the_team_key_and_the_embargo(self):
        other = variant(bitmind, self.root / "packs" / "private_other", ANY_FRAME)
        self.targets["bitmind"].append(accept(other))
        with self.assertRaisesRegex(ValueError, "same key and embargo"):
            self.validator("x")

    def test_a_live_subnets_pack_counts_once_its_owner_has_named_it(self):
        """So its owner vouches for the key in the pack, and nobody else can put a live rule up for attack."""
        live = accept(variant(self.any_frame, self.root / "packs" / "live", "\nSUBNET = 34\n"))
        self.targets = {"bitmind": [live]}
        owners = {34: lambda block: "seller" if block < 1500 else "bitmind"}
        with patch.object(PrivateStored, "subnet_owner", lambda self, subnet, block: owners[subnet](block), create=True):
            self.list(100, live.pack, lister="stranger")
            self.list(200, live.pack, lister="bitmind")           # not the owner yet
            self.history.play("ann", Cycle(1), SQUARE)
            self.list(Cycle(5).opens + 5, live.pack, lister="bitmind")
            self.history.play("bob", Cycle(6), SQUARE)
            self.history.head = Cycle(6 + EMBARGO).closes + 5
            validator = self.validator("one")
            validator.catch_up()
        self.assertEqual([(claim["hotkey"], bool(claim["awards"])) for claim in read_ledger(validator.chain)], [("bob", True)])

    def test_a_live_rule_has_to_be_private(self):
        for text in ("\nSUBNET = 34\n", f"\nSUBNET = 'x'\nOWNER_KEY = {PUBLIC.hex()!r}\nEMBARGO = 3\n",
                     f"\nSUBNET = -1\nOWNER_KEY = {PUBLIC.hex()!r}\nEMBARGO = 3\n"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "SUBNET"):
                self.targets = {"bitmind": [accept(variant(bitmind, self.root / "packs" / f"p{uuid4().hex[:6]}", text))]}
                self.validator("one")

    def test_anybody_can_check_the_rows(self):
        self.list(100, self.any_frame)
        self.history.play("ann", Cycle(1), SQUARE)
        watcher = self.validator("watcher")
        for number in range(1, 4 + EMBARGO):
            self.run_until(watcher, Cycle(number))
        verdicts = [verdicts for _, _, verdicts in audit(PrivateStored(self.history, self.root / "audit"), self.targets, 1)]
        self.assertEqual({verdict for one in verdicts[:-1] for verdict in one.values()}, {"same"})


class FakeCore:
    """`bittensor_core` as far as we use it. Here a round opens with its number, and a lock is that number and the text."""

    def __init__(self, signature="7"):
        self.answer, self.asked = signature, 0

    def get_signature_for_round(self, round):
        self.asked += 1
        if self.answer is None:
            raise ValueError("Failed to get Drand round")
        return self.answer

    def encrypt_at_round(self, data, round):
        return envelope(str(round).encode() + b"|" + data, round), round

    def decrypt_with_signature(self, data, signature):
        size = int.from_bytes(data[:2], "little") >> 2 if data[0] & 3 else data[0] >> 2
        inner = data[2 if data[0] & 3 else 1:-8]
        assert len(inner) == size
        if inner == b"panic":
            raise BaseException("a Rust panic is no Exception")
        round, _, text = inner.partition(b"|")
        if round.decode() != signature:
            raise ValueError("Error decrypting ciphertext")
        return text


class Beacon(unittest.TestCase):
    def setUp(self):
        signature.cache_clear()
        self.addCleanup(signature.cache_clear)

    def unlock(self, locked, core):
        with patch.dict("sys.modules", bittensor_core=core):
            return unlock(Lock(b"", locked, 7))

    def test_a_lock_opens_and_the_beacon_is_asked_once_per_round(self):
        core = FakeCore()
        self.assertEqual([self.unlock(b"7|" + text, core) for text in (b"a", b"b" * 500)], [b"a", b"b" * 500])
        self.assertEqual(core.asked, 1)

    def test_a_broken_lock_counts_against_the_miner(self):
        for broken in (b"", b"x", b"8|a", b"panic"):
            with self.subTest(broken):
                self.assertIsNone(self.unlock(broken, FakeCore()))

    def test_a_silent_or_wrong_beacon_does_not(self):
        for answer in (None, "8"):
            with self.subTest(answer=answer), self.assertRaises(ConnectionError):
                self.unlock(b"7|a", FakeCore(answer))

    def test_the_real_library_agrees(self):
        """Needs Linux and `pip install bittensor`, and the beacon."""
        try:
            import bittensor_core as core
            from bittensor import timelock
        except ModuleNotFoundError:
            self.skipTest("needs the Bittensor SDK")
        largest = seal(PUBLIC, SALT, b"x" * MAX_FILE, timelock.current_round() + 1000)
        self.assertLessEqual(len(largest.copy), 512)
        self.assertLessEqual(len(largest.locked), 1024)
        past, _ = core.encrypt_at_round(SALT + SQUARE, 1000)
        inner = bytes(core.inner_ciphertext(past))
        self.assertEqual(envelope(inner, 1000), past)
        self.assertEqual(unlock(Lock(b"", inner, 1000)), SALT + SQUARE)
        self.assertIsNone(unlock(Lock(b"", inner[:-1] + b"x", 1000)))
        self.assertIsNone(unlock(Lock(b"", b"x" * 200, 1000)))


class Copies(unittest.TestCase):
    def test_a_copy_can_be_made_again_and_never_shows_two_equal_starts(self):
        self.assertEqual(owner_copy(PUBLIC, SALT, SQUARE), owner_copy(PUBLIC, SALT, SQUARE))
        first, second = owner_copy(PUBLIC, SALT, SQUARE), owner_copy(PUBLIC, b"t" * 32, SQUARE)
        self.assertNotEqual(first[32:48], second[32:48])
        self.assertEqual(len(first), len(SALT + SQUARE) + 48)

    def test_nothing_a_stranger_stores_stops_the_team(self):
        for blob in (b"", b"x", b"x" * 32, b"\0" * 80, b"\xff" * 512):
            with self.subTest(size=len(blob)):
                self.assertIsNone(read_copy(SECRET, blob))

    def test_the_round_is_the_first_one_at_or_after_the_moment(self):
        """drand quicknet: round 1 at 1692803367, then one every 3 seconds."""
        start = 1692803367000
        self.assertEqual([round_at(start + ms) for ms in (0, 1, 3000, 3001, 6000)], [1, 2, 2, 3, 3])
        self.assertEqual([round_at(time_of(round)) for round in (1, 2, 10**7)], [1, 2, 10**7])


del Live  # its own tests run in test_live



class OnTheChain(unittest.TestCase):
    """What the bridge writes is what it reads back, and any other shape is no lock."""

    LOCK = Lock(bytes(range(200)), b"\xff" * 300, 123)

    def setUp(self):
        self.fields, self.asked = [], []
        self.chain = object.__new__(SubtensorChain)
        self.chain.netuid, self.chain.sub = 6, SimpleNamespace(
            at=self.at, constant=lambda item: 6_000,
            query=lambda item, block: self.asked.append((item, block)) or 1_692_900_000_000)

    def at(self, block):
        stored = SimpleNamespace(block=7, fields=self.fields)
        return SimpleNamespace(identity=SimpleNamespace(commitment=lambda netuid, hotkey_ss58: self.fields and stored))

    def published(self, data):
        self.chain.bt = SimpleNamespace(calls=SimpleNamespace(Commitments=SimpleNamespace(
            set_commitment=lambda netuid, info: info["fields"])))
        self.chain.miners, self.chain.record = {"ann": None}, lambda *_: None
        with patch.object(self.chain, "sub", SimpleNamespace(submit_call=lambda call, *_, **__: self.fields.extend(call))):
            self.chain.publish("ann", data)
        return self.fields

    def shown(self, data):
        """The SDK shows bytes as text if they are text, and as hex if not."""
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = "0x"
        return "0x" + data.hex() if text.startswith("0x") else text

    def test_a_lock_is_two_fields_and_comes_back_whole(self):
        for copy in (self.LOCK.copy, bytes(range(156, 256)), bytes(100)):
            with self.subTest(copy=copy):
                self.fields.clear()
                (name, first), = self.published(replace(self.LOCK, copy=copy))[0].items()
                self.assertEqual((name, first), ("BigRaw" if len(copy) > 128 else "Raw100", copy))
                self.assertEqual(self.fields[1], {"TimelockEncrypted": {"encrypted": self.LOCK.locked, "reveal_round": 123}})
                self.fields[:] = [{name: self.shown(copy)},
                                  {"TimelockEncrypted": {"encrypted": self.shown(self.LOCK.locked), "reveal_round": 123}}]
                self.assertEqual(self.chain.read_lock("ann", 50), (7, replace(self.LOCK, copy=copy)))

    def test_plain_bytes_are_one_field(self):
        self.assertEqual(self.published(b"x" * 480), [{"BigRaw": b"x" * 480}])

    def test_any_other_shape_is_no_lock(self):
        lock = {"TimelockEncrypted": {"encrypted": "0xff", "reveal_round": 1}}
        for fields in ([], [{"Raw2": "ab"}], [lock], [lock, {"Raw2": "ab"}], [{"Raw2": "ab"}, lock, lock], ["None", lock],
                       [{"Sha256": "0xff"}, lock], [{"Raw2": "ab"}, {"Raw2": "ab"}]):
            with self.subTest(fields=fields):
                self.fields[:] = fields
                self.assertIsNone(self.chain.read_lock("ann", 50))

    def test_time_comes_from_the_chain(self):
        self.assertEqual((self.chain.time_at(40), self.chain.block_time), (1_692_900_000_000, 12_000))
        self.assertEqual(self.asked, [(("Timestamp", "Now"), 40)])

    def test_the_owner_is_read_at_the_block_of_the_burn(self):
        self.chain.query = lambda item, *params, block=None: (item, params, block)
        self.assertEqual(self.chain.subnet_owner(34, 40), ("SubnetOwner", (34,), 40))


if __name__ == "__main__":
    unittest.main()
