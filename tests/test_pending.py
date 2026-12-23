"""Claims that wait for a fix: recorded, never forgotten, and settled in commit order when it arrives.

The first class replays three attacks from a fresh review, on BitMind's real code.
"""

from collections import Counter
from contextlib import nullcontext
from random import Random
from unittest.mock import patch

from loophole.budget import LIFE
from loophole.selfaudit import HALF_FIXED
from loophole.validator import UNKNOWN, Attribution, read_ledger
from targets.bitmind_sn34 import pack as bitmind
from tests.test_listings import A, B, NEW, Listings
from tests.test_root_causes import ALWAYS_480P, CHEAP, ONLY_SHAPE, RULE, SHAPE, SQUARE_COPY, TIER, TOY, plan, parts, versions

COPY_480P = plan((848, 480), (832, 480), "mine")
BOTH = plan((640, 640), (640, 640))
PENDING = ("pending", 0)


class Reviewer(Listings):
    rule = RULE

    def play(self, *files, rule=RULE, who="m"):
        return self.round(*files, rule=rule, who=who)

    def settled(self):
        return [(claim["hotkey"], claim["paid_for"], sum(award["rao"] for award in claim["awards"]))
                for claim in self.report["settled"]]

    def test_a_the_second_flaw_is_recorded_and_paid_when_the_fix_arrives(self):
        self.list(rule=RULE)
        with versions(bitmind, {RULE: None}):
            self.assertEqual(self.play(ALWAYS_480P, BOTH, COPY_480P), [("accepted", 400), PENDING, PENDING])
            self.assertIn("waits for the fix", self.report["findings"][1]["reason"])
        self.assertEqual([(claim["hotkey"], claim["decision"]) for claim in read_ledger(self.chain)],
                         [("m0", "accepted"), ("m1", "pending"), ("m2", "pending")])
        self.assertEqual(self.play(rule="bitmind_after_fix"), [])
        self.assertEqual(self.settled(), [("m1", [SHAPE], 200)])
        self.play(rule="bitmind_after_fix")
        self.assertEqual(self.settled(), [])

    def test_b_a_copycat_who_commits_first_after_the_fix_gets_nothing(self):
        self.list(rule=RULE)
        with versions(bitmind, {RULE: None}):
            self.assertEqual(self.play(ONLY_SHAPE, ALWAYS_480P), [("accepted", 400), PENDING])
        self.assertEqual(self.play(COPY_480P, ALWAYS_480P, who="copycat"), [("rejected", 0)] * 2)
        self.assertEqual(self.settled(), [("m1", [TIER], 200)])

    def test_c_a_plan_paid_on_one_version_is_not_paid_again_on_a_half_fixed_one(self):
        self.list(rule=RULE)
        with versions(bitmind, {RULE: None}):
            self.assertEqual(self.play(ALWAYS_480P), [("accepted", 400)])
        with versions(bitmind, {RULE: HALF_FIXED, HALF_FIXED: None}):
            self.assertEqual(self.play(COPY_480P, ALWAYS_480P, rule=HALF_FIXED, who="copycat"), [PENDING, PENDING])
        with versions(bitmind, {RULE: HALF_FIXED, HALF_FIXED: "bitmind_after_fix", "bitmind_after_fix": None}):
            self.assertEqual(self.play(COPY_480P, rule=HALF_FIXED, who="late"), [("rejected", 0)])
            self.assertEqual(self.settled(), [])


class Waiting(Listings):
    """The same rules on the toy target. `toy` leads to `toy_fixed`, or to `toy_only_b` where A is fixed and B is not."""
    unknown = {"toy": None}
    half = {"toy": "toy_only_b", "toy_only_b": None}
    settled = Reviewer.settled

    def setUp(self):
        super().setUp()
        self.list()

    def test_whenever_the_fix_arrives_each_flaw_pays_the_first_who_showed_it(self):
        for seed in range(40):
            rng, first = Random(seed), {}
            self.reset()
            self.list(alpha=10**6)
            rounds = rng.randint(2, 4)
            fixed_from = rng.randint(1, rounds)
            for number in range(rounds):
                shown = [rng.choice(("A", "B", "AB", "")) for _ in range(rng.randint(1, 4))]
                files = [parts(a=0.3 * ("A" in flaws), b=rng.choice((0.25, 0.5)) * ("B" in flaws)) for flaws in shown]
                with versions(TOY, self.unknown) if number < fixed_from else nullcontext():
                    self.round(*files, who=f"round{number}-")
                for i, flaws in enumerate(shown):
                    for flaw in flaws:
                        first.setdefault(flaw, f"round{number}-{i}")
            self.round()  # settles what still waits
            paid = Counter({claim["hotkey"]: len(claim["awards"]) for claim in read_ledger(self.chain)})
            self.assertEqual(+paid, Counter(first.values()), f"seed {seed}")

    def test_the_first_payment_counts_as_one_of_the_flaws_it_shows(self):
        with versions(TOY, self.unknown):
            self.assertEqual(self.round(parts(a=0.3, b=0.3), A, B), [("accepted", 400), PENDING, PENDING])
        self.round()
        self.assertEqual(self.settled(), [("m0", ["A", "B"], 200)])

    def test_a_paid_mix_that_no_flaw_explains_settles_only_one(self):
        """It earned one payment, so it holds one flaw. A weak mix must not block a clear finding."""
        with versions(TOY, self.unknown):
            self.assertEqual(self.round(parts(a=0.12, b=0.15), A, B), [("accepted", 400), PENDING, PENDING])
        self.round()
        self.assertEqual(self.settled(), [("m1", ["A"], 200)])
        self.assertEqual(self.round(A, B), [("rejected", 0)] * 2)

    def test_a_slightly_better_copy_of_a_waiting_claim_gets_nothing(self):
        with versions(TOY, self.unknown):
            self.round(A, B, parts(b=0.31))
            self.assertEqual(self.round(parts(b=0.32), who="copycat"), [PENDING])
        self.assertEqual(self.round(parts(b=0.33)), [("rejected", 0)])
        self.assertEqual(self.settled(), [("m1", ["B"], 200)])

    def test_a_flaw_still_open_in_the_next_version_is_the_same_finding(self):
        with versions(TOY, self.unknown):
            self.assertEqual(self.round(B, A), [("accepted", 400), PENDING])
        with versions(TOY, self.half):
            self.assertEqual(self.round(B, NEW, rule="toy_only_b", who="new"), [PENDING, PENDING])  # NEW waits: B is open
            self.assertEqual(self.settled(), [("m1", ["A"], 200)])  # A was closed, so it can be told apart
        with versions(TOY, {"toy": "toy_only_b", "toy_only_b": "toy_fixed", "toy_fixed": None}):
            self.assertEqual(self.round(NEW, B, rule="toy_fixed", who="x"), [PENDING, ("rejected", 0)])
            self.assertEqual(self.settled(), [("new1", [UNKNOWN], 100)])

    def test_a_fix_that_is_lost_again_later_is_not_a_new_finding(self):
        with versions(TOY, {"toy": "toy_fixed", "toy_fixed": "toy_only_a", "toy_only_a": None}):
            self.assertEqual(self.round(A), [("accepted", 400)])
            self.assertEqual(self.round(parts(a=0.4), rule="toy_only_a", who="copycat"), [PENDING])

    def test_a_claim_made_in_time_is_settled_after_the_listing_expired(self):
        with versions(TOY, self.unknown):
            self.round(A, B)
        self.chain.block = 2 * LIFE
        self.assertEqual(self.round(parts(b=0.5)), [("rejected", 0)])
        self.assertEqual(self.settled(), [("m1", ["B"], 200)])

    def test_an_expired_listing_can_still_name_the_pack_with_the_fix(self):
        with versions(TOY, self.unknown):
            self.round(A, B)
        self.list(alpha=1, tao=1, pack_sha256="0" * 64)
        self.round()
        self.assertEqual(self.settled(), [])     # the listing does not name the pack this validator holds
        self.chain.block = 2 * LIFE
        self.list(alpha=1, tao=1)
        self.chain.advance()
        self.round()
        self.assertEqual(self.settled(), [("m1", ["B"], 200)])

    def test_without_a_fix_nothing_more_is_ever_paid(self):
        """Works for a team that only wants to deny the second finder. It gets nothing back for that."""
        with versions(TOY, self.unknown):
            self.round(A, B)
            self.chain.block = 2 * LIFE
            self.round()
        self.assertEqual((self.settled(), self.report["listings"][0]["left"]), ([], 400))

    def test_works_one_fix_for_two_flaws_pays_one_finding(self):
        with versions(TOY, self.unknown):
            self.round(A, B)
        with patch.dict(TOY.FLAWS, clear=True):
            self.round()
            self.assertEqual(self.settled(), [])
        self.round()                              # until somebody separates them in the pack
        self.assertEqual(self.settled(), [("m1", ["B"], 200)])

    def test_one_waiting_claim_per_hotkey(self):
        with versions(TOY, self.unknown):
            self.round(A, parts(b=0.3))
            for _ in range(5):
                self.assertEqual(self.round(parts(b=0.4), parts(b=0.4)), [("rejected", 0)] * 2)
            self.assertIn("already has a claim", self.report["findings"][0]["reason"])

    def test_a_flood_is_replayed_once_per_pack_version(self):
        with versions(TOY, self.unknown):
            self.round(*[parts(b=0.3 + i / 1000) for i in range(100)])
        replays = []
        measure = Attribution._lower_bound

        def count(*args):
            replays.append(args)
            return measure(*args)

        with patch.object(Attribution, "_lower_bound", count):
            self.round()
            self.assertLessEqual(len(replays), 5 * 100)
            replays.clear()
            self.round()
            self.assertEqual(replays, [])


del Listings
