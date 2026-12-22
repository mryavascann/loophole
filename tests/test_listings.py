"""Rounds are paid from listings. One test per way to abuse that, including the ones that work.

A toy target makes every size of gain available. Amounts are rao, listings here burn 1000 of them.
"""

import json
from random import Random
import time
from unittest.mock import patch

from loophole.budget import LIFE, Budget, minimum_fee
from loophole.chain import OWNER, Burn, Chain, commitment
from loophole.validator import PACKS, Attribution, Round, open_listing, owed, pay
from tests.test_root_causes import SALT, TOY, Rounds, parts

A, B, NEW = parts(a=0.3), parts(b=0.3), parts(other=0.3)
FEE = minimum_fee(Chain.registration_cost)


class Listings(Rounds):
    rule, listed = "toy", False

    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(PACKS, {"toy": TOY, "toy_fixed": TOY}))

    def list(self, lister="team", alpha=1000, tao=FEE, rule="toy", **other):
        if other:
            self.chain.burn(lister, rule, tao=tao, alpha=alpha, **other)
        else:
            open_listing(self.chain, lister, rule, tao, alpha)

    def round(self, *files, rule="toy", between=lambda: None, who="m"):
        """Miners m0, m1... commit in order. Returns [(decision, rao awarded)] and keeps the report."""
        self.rounds += 1
        audit = Round(self.chain, f"round-{self.rounds}", rule, len(files))
        for i, data in enumerate(files):
            audit.commit(f"{who}{i}", commitment(f"{who}{i}", SALT, data))
            between()
        for i, data in enumerate(files):
            audit.reveal(f"{who}{i}", SALT, data)
        self.report = audit.finish()
        self.assertAlmostEqual(sum(self.report["weights"].values()), 1)
        return [(row["decision"], sum(award["rao"] for award in row["awards"])) for row in self.report["findings"]]


class PaidFromTheListing(Listings):
    def test_each_flaw_takes_half_of_what_is_left(self):
        self.list()
        self.assertEqual(self.round(A, B, A), [("accepted", 400), ("accepted", 200), ("duplicate", 0)])
        self.assertEqual(self.report["listings"], [{"id": "0-0", "lister": "team", "left": 200, "state": "open"}])

    def test_the_budget_follows_the_rule_to_its_fixed_version_but_not_back(self):
        self.list()
        self.assertEqual(self.round(A), [("accepted", 400)])
        self.assertEqual(self.round(NEW, rule="toy_fixed"), [("accepted", 200)])
        self.reset()
        self.list(rule="toy_fixed")
        self.assertEqual(self.round(A), [("rejected", 0)])

    def test_nothing_is_replayed_or_recorded_without_a_funded_listing(self):
        with patch.object(Attribution, "claim") as claim:
            self.assertEqual(self.round(A), [("rejected", 0)])
        claim.assert_not_called()
        self.assertIsNone(self.report["findings"][0]["median"])
        self.assertIn("no funded listing", self.report["findings"][0]["reason"])
        self.assertEqual(self.report["weights"][OWNER], 1)
        self.list()  # so the same finding can still be paid once somebody lists the rule
        self.assertEqual(self.round(A), [("accepted", 400)])

    def test_expiry_counts_from_the_commit_block(self):
        self.list()
        self.chain.block = LIFE - 1
        self.assertEqual(self.round(A, B), [("accepted", 400), ("rejected", 0)])  # committed at LIFE and LIFE + 1
        self.assertEqual(self.report["listings"][0]["state"], "expired")

    def test_an_exhausted_listing_pays_nobody(self):
        self.list(alpha=2)  # 80% is 1 rao, and half of that is nothing
        self.assertEqual(self.round(A), [("rejected", 0)])

    def test_a_listing_for_another_version_of_the_pack_does_not_pay(self):
        self.list(pack_sha256="0" * 64)
        self.assertEqual(self.round(A), [("rejected", 0)])
        self.assertEqual(self.report["listings"][0]["state"], "names another pack")

    def test_a_listing_counts_only_for_later_commits(self):
        """The lister cannot see a commit first and then fund, top up or move the listing for it."""
        self.assertEqual(self.round(A, B, between=lambda: self.chain.burns or self.list()),
                         [("rejected", 0), ("accepted", 400)])
        self.reset()
        self.list()
        self.assertEqual(self.round(A, B, between=lambda: self.list(alpha=1000)), [("accepted", 400), ("accepted", 600)])
        self.reset()
        self.list()
        moved = lambda: self.list(alpha=1, tao=1, pack_sha256="0" * 64)  # noqa: E731
        self.assertEqual(self.round(A, B, between=moved), [("accepted", 400), ("rejected", 0)])


class TopUps(Listings):
    def test_it_adds_to_the_budget_but_not_to_the_ninety_days(self):
        self.list()
        self.chain.block = 10
        self.list(alpha=500, tao=1)
        self.assertEqual(self.round(A), [("accepted", 600)])
        self.chain.block = LIFE
        self.assertEqual(self.round(B), [("rejected", 0)])

    def test_it_moves_the_budget_to_the_pack_that_holds_the_fix(self):
        """A fix changes the pack, so its hash. The lister names the new one with any burn, however small."""
        self.list(pack_sha256="0" * 64)
        self.assertEqual(self.round(A), [("rejected", 0)])
        self.list(alpha=1, tao=1)
        self.assertEqual(self.round(A), [("accepted", 400)])

    def test_nobody_else_can_move_it(self):
        self.list()
        self.list("stranger", alpha=1, tao=1, pack_sha256="0" * 64)
        self.list("stranger", alpha=1000, pack_sha256="0" * 64)
        self.assertEqual(self.round(A), [("accepted", 400)])

    def test_after_the_ninety_days_it_is_a_new_listing_with_the_full_minimum(self):
        self.list()
        self.chain.block = LIFE + 1
        self.list(alpha=500, tao=1)
        self.assertEqual(self.round(A), [("rejected", 0)])
        self.list(alpha=500)
        self.assertEqual(self.round(A), [("accepted", 200)])


class Attacks(Listings):
    def test_a_second_cheap_listing_only_adds_money(self):
        """It cannot capture the finding or split the reward: every listing pays its own half."""
        for first, second in ((10, 100_000), (100_000, 10)):
            with self.subTest(first=first):
                self.reset()
                self.list("cheap" if first == 10 else "team", alpha=first)
                self.list("team" if first == 10 else "cheap", alpha=second)
                self.assertEqual(self.round(A), [("accepted", 40_000 + 4)])

    def test_dust_costs_validators_no_replay(self):
        for i in range(3000):
            self.list(f"dust-{i}", alpha=10**9, tao=FEE - 1)
        started = time.perf_counter()
        with patch.object(TOY.Runner, "evaluate") as replay:
            self.assertEqual(self.round(A), [("rejected", 0)])
        replay.assert_not_called()
        self.assertEqual(self.report["listings"], [])
        self.assertLess(time.perf_counter() - started, 1)

    def test_dust_top_ups_leave_one_listing(self):
        self.list()
        for _ in range(3000):
            self.list(alpha=1, tao=1)
        self.assertEqual(self.round(A), [("accepted", 1600)])
        self.assertEqual((len(self.report["listings"]), len(self.report["findings"][0]["awards"])), (1, 1))

    def test_a_lister_who_wins_everything_loses_a_fifth(self):
        rng = Random("planter")
        for _ in range(20):
            self.reset()
            burned = rng.randint(1000, 10**15)
            self.list(alpha=burned)
            won = sum(rao for _ in range(3) for _, rao in self.round(*rng.sample([A, B, NEW, parts(a=1, b=1)], 3)))
            self.assertGreater(won, 0)
            self.assertLessEqual(5 * won, 4 * burned)

    def test_a_paid_flaw_is_not_paid_again_by_a_new_listing(self):
        self.list()
        self.round(A)
        self.list("player")
        self.assertEqual(self.round(A), [("rejected", 0)])

    def test_one_finding_is_not_sold_again_on_the_next_version_of_the_rule(self):
        """It survives every known fix, so it also works on the fixed version. Same finding, one payment."""
        for first, second in (("toy", "toy_fixed"), ("toy_fixed", "toy")):
            with self.subTest(first=first):
                self.reset()
                self.list()
                self.assertEqual(self.round(NEW, rule=first), [("accepted", 400)])
                self.assertEqual(self.round(NEW, parts(other=0.4), rule=second, who="copycat"), [("pending", 0)] * 2)

    def test_a_pack_update_that_refuses_an_old_paid_file_does_not_stop_the_round(self):
        self.list()
        self.round(A)
        parse = TOY.Strategy.parse

        def stricter(data):
            if data == json.dumps(json.loads(A)).encode():
                raise ValueError("old format")
            return parse(data)

        with patch.object(TOY.Strategy, "parse", stricter), patch.dict(TOY.RULES, {"another rule": None}):
            self.assertEqual(self.round(parts(a=0.4), B), [("rejected", 0), ("accepted", 200)])

    def test_commits_in_one_block_are_ordered_by_a_later_block(self):
        """By arrival two validators could disagree, and by hotkey or digest a miner could grind its way to the front."""
        self.list()
        winners = set()
        for _ in range(12):
            with patch.object(self, "chain", Chain(self.root / f"tie-{len(winners)}-{_}")):
                self.list()
                original = Chain.commit

                def together(chain, key, digest):
                    original(chain, key, digest)
                    chain.commitments[key] = 1, digest

                with patch.object(Chain, "commit", together):
                    self.round(A, A)
                rows = self.report["findings"]
                self.assertEqual([row["decision"] for row in rows], ["accepted", "duplicate"])
                winners.add(rows[0]["hotkey"])
        self.assertEqual(winners, {"m0", "m1"})

    # These three work. docs/economics.md says so.

    def test_works_planting_a_hole_in_a_rule_that_somebody_else_sponsors(self):
        self.list("planter", alpha=1000)
        self.list("sponsor", alpha=4000)
        won = sum(rao for _, rao in self.round(A, B, NEW))
        self.assertEqual(won, 3500)          # burned 1000 itself
        self.assertLessEqual(5 * won, 4 * 5000)  # the network still pays out less than was burned

    def test_works_a_lister_that_knows_a_flaw_takes_the_larger_half_first(self):
        self.list("m0")
        self.assertEqual(self.round(A, B), [("accepted", 400), ("accepted", 200)])  # B alone would earn 400

    def test_works_moving_a_listing_away_before_a_finding_is_committed(self):
        self.list()
        self.list(alpha=1, tao=1, pack_sha256="0" * 64)
        self.assertEqual(self.round(A), [("rejected", 0)])  # the lister still lost its burn


class Debts(Listings):
    def setUp(self):
        super().setUp()
        self.chain.slot = 300

    def tempo(self):
        self.chain.advance()
        return {key: round(weight * 300) for key, weight in pay(self.chain).items() if weight}

    def test_a_debt_carries_over_and_the_rest_is_burned(self):
        self.list()
        self.round(A, B)
        self.assertEqual(self.report["owed"], [["m0", 400], ["m1", 200]])
        self.assertEqual(self.report["weights"], {OWNER: 0, "m0": 1, "m1": 0})
        self.round(A)  # a round with nothing new still pays the old debts
        self.assertEqual(self.report["owed"], [["m0", 100], ["m1", 200]])
        self.assertEqual(self.report["weights"], {OWNER: 0, "m0": 1 / 3, "m1": 2 / 3})
        self.assertEqual(self.tempo(), {OWNER: 300})

    def test_a_later_debt_never_delays_an_older_one(self):
        self.list()
        self.round(parts(b=0.1), A)
        self.list("whale", alpha=10**6)
        self.round(B)
        self.assertEqual(self.report["owed"][0], ["m1", 100])
        self.assertAlmostEqual(self.report["weights"]["m1"], 1 / 3)

    def test_a_debt_is_settled_only_by_what_the_chain_really_paid(self):
        """A majority sends one tempo to a friend. The finder is still owed all of it."""
        self.list()
        self.round(A)
        self.chain.payouts[-1] = (self.chain.payouts[-1][0], {"friend": 300})
        self.chain.advance()
        self.assertEqual(owed(self.chain), [["m0", 400]])
        self.assertEqual(self.tempo(), {"m0": 300})

    def test_earlier_income_does_not_count_against_a_new_debt(self):
        self.list()
        self.chain.payouts.append((0, {"m0": 1000}))
        self.round(A)
        self.assertEqual(self.report["owed"], [["m0", 400]])

    def test_a_finder_that_lost_its_uid_waits_and_blocks_nobody(self):
        self.list()
        self.round(A, B)
        uid = self.chain.uids.pop("m0")
        self.assertEqual(self.tempo(), {"m1": 200, OWNER: 100})
        self.chain.uids["m0"] = uid
        self.assertEqual(self.tempo(), {"m0": 100, OWNER: 200})

    def test_every_debt_is_paid_to_the_last_rao(self):
        self.chain.slot = Chain.slot
        self.list(alpha=3_636_999_999_999)
        self.round(A, B)
        due = {key: rao for key, rao in self.report["owed"]}
        while self.chain.advance() and owed(self.chain):
            pay(self.chain)
        paid = {key: sum(row.get(key, 0) for _, row in self.chain.payouts) for key in due}
        self.assertEqual(paid, due)


class SameStateEverywhere(Listings):
    def test_the_order_in_which_burns_are_read_does_not_matter(self):
        self.list()
        self.list(alpha=70, tao=1)
        self.list("other", alpha=500)
        self.assertEqual(self.round(A, B), [("accepted", 628), ("accepted", 314)])
        rows = [{"hotkey": row["hotkey"], "awards": row["awards"]} for row in self.report["findings"]]
        states = []
        for seed in range(5):
            burns = Random(seed).sample(self.chain.burns, len(self.chain.burns))
            budget = Budget(burns, Random(seed).sample(rows, len(rows)))
            budget.at(self.chain.block)
            states.append({name: listing.left for name, listing in budget.listings.items()})
        self.assertEqual(states, [{"0-0": 214, "0-2": 100}] * 5)

    def test_nonsense_in_a_burn_is_ignored(self):
        self.list()
        for burn in (Burn(0, 1, "x", "toy", "", FEE, 0, 0), Burn(0, 2, "x", "no such rule", "?", FEE, 5, 0)):
            self.chain.burns.append(burn)
        self.assertEqual(self.round(A), [("accepted", 400)])

