"""The claims docs/economics.md makes. The first class is the one that matters most."""

from contextlib import redirect_stdout
import io
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from loophole import economics as e
from loophole.budget import ALPHA, LIFE, OWNER, TAO, Listing, weights
from loophole.chain import Chain
from loophole.economics import minimum_fee
from loophole.selfaudit import FINDING, OTHER_FLAW, RULE, plan, play, same
from loophole.validator import Round, open_listing
from tests.test_root_causes import CLAIMS_CAME_FIRST

DOC = (Path(__file__).parent.parent / "docs" / "economics.md").read_text(encoding="utf-8")
FEES = (10, 14.3, 50, 200, 1000)
POOLS = ({}, {"tao": 5000}, {"tao": 60000, "price": 0.03}, {"tao": 80, "price": 0.0005})


class PlantedHoles(unittest.TestCase):
    def test_planting_loses_everywhere_in_the_claimed_range(self):
        for fee in FEES:
            for pool in POOLS:
                for captured in (0, 0.25, 0.5, 0.75, 1):
                    for times in (0, 0.1, 1, 10):
                        held = times * e.Pool(**pool).alpha
                        with self.subTest(fee=fee, pool=pool, captured=captured, held=times):
                            self.assertLess(e.planter_profit(fee, captured, holdings=held, **pool), 0)

    def test_it_stops_being_true_exactly_when_the_whole_burn_can_come_back(self):
        for fee in FEES:
            for held in (0, 1e5):
                self.assertLess(e.planter_profit(fee, payable=0.999, holdings=held), 0)
                self.assertAlmostEqual(e.planter_profit(fee, payable=1, holdings=held), 0, places=6)
                self.assertGreater(e.planter_profit(fee, payable=1.001, holdings=held), 0)
            # Emission added on top of the burn does the same damage as a higher payable share.
            self.assertLess(e.planter_profit(fee, topup=0.199), 0)
            self.assertGreater(e.planter_profit(fee, topup=0.201), 0)

    def test_the_formula_in_the_document(self):
        for fee in FEES:
            for held in (0, 1e4, 1e6):
                pool = e.Pool()
                k, a, b = pool.tao * pool.alpha, pool.alpha, e.Pool().buy(fee)
                formula = -k * (1 / (a + held - 0.2 * b) - 1 / (a + held))
                self.assertAlmostEqual(e.planter_profit(fee, holdings=held), formula, places=6)

    def test_moving_the_price_around_the_burn_does_not_help(self):
        for fee in FEES:
            for dumped in (1e3, 1e5, 1e7):
                worth = e.Pool().quote(dumped)     # what its alpha would sell for without a listing
                pool = e.Pool()
                pool = e.Pool(pool.tao - worth, (pool.tao - worth) / (pool.alpha + dumped))
                burned = pool.buy(fee)             # more alpha for the same TAO, so a larger budget
                self.assertGreater(burned, e.Pool().buy(fee))
                self.assertLess(pool.quote(0.8 * burned) - fee, 0)

    def test_a_sponsored_fee_reopens_the_hole(self):
        fee = 14.3
        back = e.planter_profit(fee) + fee
        self.assertGreater(back / fee, 0.8)
        self.assertLess(e.planter_profit(fee, own_share=back / fee + 0.001), 0)
        self.assertGreater(e.planter_profit(fee, own_share=back / fee - 0.001), 0)

    def test_the_owner_share_pays_for_a_listing_of_our_own_rule(self):
        burned, a_day = e.Pool().buy(minimum_fee(286 * TAO) / TAO), e.BLOCKS_PER_DAY * .18
        self.assertIn(f"{burned:,.0f} alpha, as much as that share brings in {burned / a_day:.1f} days (at most {a_day:,.0f} alpha a day)", DOC)
        self.assertLess(burned / a_day, LIFE / e.BLOCKS_PER_DAY / 30)

    def test_a_listing_never_pays_more_than_four_fifths_of_its_burn(self):
        rng = Random(1)
        for _ in range(300):
            listing = Listing(rng.randint(1, 10 ** 16), 0)
            for step in range(rng.randint(1, 80)):
                listing.pay(step)
            self.assertLessEqual(5 * listing.paid, 4 * listing.burned)

    def test_a_listing_needs_a_burn_and_expires(self):
        self.assertRaises(ValueError, Listing, 0, 0)
        listing = Listing(1000, 50)
        self.assertEqual([listing.offer(b) for b in (49, 50, 50 + LIFE, 51 + LIFE)], [0, 400, 400, 0])


def awards(*entries):
    """One real round on a listing that burned 1000 rao: [(hotkey, rao)] for each flaw paid."""
    with TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
        chain = Chain(folder)
        open_listing(chain, "team", RULE, round(minimum_fee(e.REGISTRATION) * ALPHA), 1000)
        report = play(chain, "r", entries)
    return [(row["hotkey"], award["rao"]) for row in report["findings"] for award in row["awards"]], report


class Payouts(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(Round, *CLAIMS_CAME_FIRST))

    def test_copies_in_a_real_round_share_nothing(self):
        copies = [same(f"player-{i}", plan(f"v{h}", *[(w, h)] * 3))
                  for i, (w, h) in enumerate(((656, 624), (624, 656), (648, 632)))]
        # Square video for everything shows two flaws, so it is two findings: 400, then half of the rest.
        paid, report = awards(same("finder", FINDING.read_bytes()), *copies)
        self.assertEqual(paid, [("finder", 400), ("finder", 200)])
        self.assertEqual(report["listings"][0]["left"], 200)

    def test_two_flaws_cost_a_listing_the_same_from_one_miner_or_two(self):
        files = {"one": [("a", FINDING)], "two": [("a", OTHER_FLAW), ("b", FINDING)]}
        totals = {}
        for name, entries in files.items():
            totals[name] = sum(rao for _, rao in awards(*(same(key, path.read_bytes()) for key, path in entries))[0])
        self.assertEqual(totals, {"one": 600, "two": 600})

    def test_ordinary_work_earns_nothing_and_the_slot_is_burned(self):
        paid, report = awards(*(same(f"player-{i}", plan(f"close {i}", (854, 480), (1280, 720), (1920, 1080)))
                                for i in range(4)))
        self.assertEqual(paid, [])
        self.assertEqual(report["weights"][OWNER], 1)

    def test_weights_pay_every_debt_once_and_burn_the_rest(self):
        debts, paid, slot = [("a", 250), ("b", 30), ("a", 40)], {}, 100
        while debts:
            row, debts = weights(debts, slot)
            self.assertAlmostEqual(sum(row.values()), 1)
            for key, weight in row.items():
                paid[key] = paid.get(key, 0) + round(weight * slot)
        self.assertEqual(paid, {OWNER: 80, "a": 290, "b": 30})

    def test_a_month_of_older_debt_costs_more_than_the_starting_pool(self):
        month = 30 * 20 * Chain.slot / ALPHA
        self.assertIn(f"{month / 0.8:,.0f} alpha", DOC)
        self.assertGreater(month / 0.8, e.Pool().alpha)

    def test_the_local_chain_uses_the_numbers_of_the_simulation(self):
        self.assertEqual(Chain.slot, round(e.SLOT * ALPHA))
        self.assertEqual(Chain.registration_cost, round(e.REGISTRATION * ALPHA))

    def test_minimum_fee(self):
        self.assertEqual(minimum_fee(286), 14.3)
        self.assertEqual(minimum_fee(1), 10)


class MinersAndDisclosure(unittest.TestCase):
    def test_break_even_is_where_income_is_zero(self):
        for hole in (0.1, 0.3, 0.5):
            for search in (0.02, 0.1, 1):
                rivals = e.break_even_rivals(hole, search)
                self.assertAlmostEqual(e.miner_income(rivals, hole, search), 0)

    def test_a_team_that_takes_the_first_finding_itself_leaves_half_as_much(self):
        fee = minimum_fee(e.REGISTRATION)
        burned, first, _ = e.first_finding(fee)
        _, second, tao = e.first_finding(fee, taken=1)
        self.assertAlmostEqual(second, first / 2, places=6)
        self.assertLess(e.break_even_rivals(taken=1), e.break_even_rivals())
        self.assertIn(f"{-e.planter_profit(fee, 0.5):.2f} TAO instead of {fee:.2f}", DOC)
        self.assertIn(f"{second:,.0f} alpha, or {tao:.2f} TAO", DOC)
        self.assertIn("| 30%, and the team takes the first finding itself | " + " | ".join(
            f"{e.miner_income(rivals, taken=1):+.2f}" for rivals in (3, 5, 10, 20)) + f" | {e.break_even_rivals(taken=1):.0f} equal miners |", DOC)

    def test_patience_is_where_waiting_starts_to_pay(self):
        pay = e.MINER_DAY["median"]
        reward = e.first_finding(minimum_fee(e.REGISTRATION))[2]
        for share in (0.05, 0.1, 0.25, 0.5):
            for gain in (1.2, 2.0, 3):
                days = e.patience(pay, reward, share, gain)
                quick, slow = 1 / (days * 0.9), 1 / (days * 1.1)
                self.assertLess(e.tell_after(1, pay, reward, share, gain, quick), reward)
                self.assertGreater(e.tell_after(1, pay, reward, share, gain, slow), reward)

    def test_the_edge_dies_when_everybody_copies(self):
        self.assertAlmostEqual(e.quiet_gain(0.1, 2.0, 1), 0)
        self.assertGreater(e.quiet_gain(0.1, 2.0, 0), e.quiet_gain(0.1, 2.0, 0.5))


class Document(unittest.TestCase):
    def test_the_worked_example_matches_the_simulator(self):
        fee = minimum_fee(e.REGISTRATION)
        burned, reward, tao = e.first_finding(fee)
        pay = e.MINER_DAY["median"]
        for text in (f"block {e.NETWORK['block']:,}", f"{e.REGISTRATION:.1f} TAO", f"{e.PRICE:.6f}",
                     f"{fee:.2f} TAO", f"${fee * e.USD:,.0f}", f"{burned:,.0f} alpha", f"{reward:,.0f} alpha",
                     f"{tao:.2f} TAO", f"${tao * e.USD:,.0f}", f"{-e.planter_profit(fee):.2f} TAO",
                     f"{-e.planter_profit(fee, 0.5):.2f} TAO", f"{e.break_even_rivals():.0f} equal miners",
                     f"{e.patience(pay, tao, .1, 2.0):.1f} days", f"to {e.patience(pay, e.first_finding(30)[2], .1, 2.0):.1f}",
                     *("| " + " | ".join(f"{e.patience(pay, tao, share, gain):.1f}" for share in (.05, .1, .25, .5)) + " |"
                       for gain in (1.2, 2, 3.5)), f"worth {pay:.2f} TAO",
                     f"{e.registrations(20):.1f} TAO"):
            self.assertIn(text, DOC)

    def test_the_simulator_runs(self):
        out = io.StringIO()
        with redirect_stdout(out):
            e.main()
        self.assertIn("PLANTED HOLE", out.getvalue())


if __name__ == "__main__":
    unittest.main()
