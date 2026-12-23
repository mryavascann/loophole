"""A move the pack cannot read yet keeps its place, and is paid once the pack reads it.

The toy target has two flaws. Its first draft lets a miner use only one of them, as a team that writes
down what it can think of would do.
"""

from contextlib import contextmanager
from dataclasses import asdict
import json
from types import SimpleNamespace
from unittest.mock import patch

from loophole.selfaudit import versions
from loophole.validator import FINGERPRINTS, PACKS, read_ledger
from tests.test_listings import A, B, Listings
from tests.test_root_causes import TOY, parts

UNREAD, HASH = ("unread", 0), "f" * 64
BOTH = parts(a=0.3, b=0.3)


class Draft(TOY.Strategy):
    """The pack before the team thought of B."""

    @classmethod
    def parse(cls, data):
        strategy = super().parse(data)
        if asdict(strategy)["b"]:
            raise ValueError("this pack has no B")
        return strategy


class OpenMoves(Listings):
    @contextmanager
    def draft(self, fix=None):
        """Judge with the draft, whose hash is its own. Afterwards the pack is the full one again."""
        pack = SimpleNamespace(**{**vars(TOY), "Strategy": Draft})
        with patch.dict(PACKS, {"toy": pack, "toy_fixed": pack}), \
                patch("loophole.validator.pack_hash", lambda rule: HASH), versions(pack, {"toy": fix}):
            yield

    def setUp(self):
        super().setUp()
        self.list(pack_sha256=HASH)

    def adopt(self):
        """The team names the pack that reads the new move. Any burn does it."""
        self.list(alpha=1, tao=1)

    def settled(self):
        return [(claim["hotkey"], sum(award["rao"] for award in claim["awards"])) for claim in self.report["settled"]]

    def test_it_is_paid_when_the_pack_reads_it_and_a_copy_is_not(self):
        with self.draft():
            self.assertEqual(self.round(B), [UNREAD])
            self.assertIn("kept until the pack changes", self.report["findings"][0]["reason"])
            self.assertEqual(self.report["findings"][0]["unread"], B.decode())  # so the team can see what it left out
        self.adopt()
        self.assertEqual(self.round(B, who="copycat"), [("rejected", 0)])
        self.assertEqual(self.settled(), [("m0", 400)])
        self.round()
        self.assertEqual(self.settled(), [])

    def test_two_of_them_are_settled_in_commit_order(self):
        with self.draft():
            self.assertEqual(self.round(B, BOTH), [UNREAD, UNREAD])
        self.adopt()
        self.round()
        self.assertEqual(self.settled(), [("m0", 400), ("m1", 200)])  # m1 showed A first

    def test_it_does_not_get_ahead_of_a_claim_the_pack_could_read(self):
        with self.draft():
            self.assertEqual(self.round(A, BOTH), [("accepted", 400), UNREAD])
        self.adopt()
        self.round()
        self.assertEqual(self.settled(), [("m1", 200)])

    def test_a_pack_that_changes_without_reading_it_keeps_it_waiting(self):
        with self.draft():
            self.round(B)
            with patch("loophole.validator.pack_hash", lambda rule: "e" * 64):
                self.list(alpha=1, tao=1, pack_sha256="e" * 64)
                self.assertEqual(self.round(), [])
        self.adopt()
        self.round()
        self.assertEqual(self.settled(), [("m0", 400)])

    def test_ordinary_work_in_a_new_format_earns_nothing_once_it_is_read(self):
        with self.draft():
            self.assertEqual(self.round(parts(b=0.1)), [UNREAD])
        self.adopt()
        self.round()
        self.assertEqual(self.settled(), [])

    def test_a_hotkey_keeps_one_unread_file(self):
        with self.draft():
            self.assertEqual(self.round(B), [UNREAD])
            self.assertEqual(self.round(BOTH), [("rejected", 0)])
        self.assertEqual(len(read_ledger(self.chain)), 1)

    def test_junk_is_not_kept_and_cannot_stop_a_round(self):
        deep = b'{"a":' * 600 + b"1" + b"}" * 600
        junk = [b"", b"\xff", b"[1]", b"null", b'"b"', b"{", b"{}", b"[" * 4096]
        with self.draft():
            self.assertEqual(self.round(*junk), [("rejected", 0)] * len(junk))
            self.round(deep, b'{"b": 1e999}', b'{"b": NaN}', b'{"b": "\\ud800"}', who="odd")
            self.round()
        self.adopt()
        self.assertEqual(self.round(A), [("accepted", 400)])
        json.dumps(read_ledger(self.chain), allow_nan=False)

    def test_without_a_funded_listing_nothing_is_kept(self):
        self.reset()
        with self.draft():
            self.assertEqual(self.round(B), [("rejected", 0)])
        self.assertEqual(read_ledger(self.chain), [])
