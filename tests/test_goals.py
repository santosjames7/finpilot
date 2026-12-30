"""Tests for goal planning (services/goals.py and the plan_goal tool).

Every expected figure below was worked out by hand (shown in the comments),
not taken from the code. Uses a stand-in Supabase, so no real account.
"""

import json
import sys
import unittest
from datetime import date
from decimal import Decimal as D
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import no_tracing  # noqa: E402,F401  (before any app import: tracing off in tests)

from supabase import create_client  # noqa: E402

from agent.amounts import unsupported_amounts  # noqa: E402
from agent.tools import get_finance_tools  # noqa: E402
from agent.tracing import MONEY  # noqa: E402
from fake_supabase import FakeSupabase  # noqa: E402
from services.goals import (  # noqa: E402
    loan_payment,
    monthly_averages,
    parse_amount,
    plan_goal,
    plan_purchase,
    plan_savings,
)
from services.transactions import add_transaction  # noqa: E402

TODAY = date(2026, 12, 23)


def pace(net="26300.00", months=3, income="40000.00"):
    """Averages as monthly_averages returns them: income 40,000 - expenses 13,700 = net 26,300."""
    net, income = D(net), D(income)
    return {"months_used": months, "first_month": date(2026, 9, 1) if months else None,
            "last_month": date(2026, 11, 1) if months else None,
            "income": income if months else None, "expenses": income - net if months else None,
            "net": net if months else None,
            "categories": {"Food and groceries": D("6000.00"), "Transportation": D("3000.00"),
                           "Entertainment": D("2000.00"), "Utilities": D("1500.00")} if months else {}}


class AmountTest(unittest.TestCase):
    def test_amounts_written_differently_are_the_same(self):
        for text in ["2M", "2 million", "₱2,000,000", "2,000,000", "2000000", "PHP 2,000,000.00",
                     "2,000,000 pesos", "₱2M", "2Mn", 2000000, 2000000.0]:
            self.assertEqual(parse_amount(text), D("2000000"), text)
        self.assertEqual(parse_amount("1.5 million"), D("1500000"))
        self.assertEqual(parse_amount("500k"), D("500000"))
        for bad in ["abc", "two million", "", "2 apples", True]:
            with self.assertRaises(ValueError, msg=bad):
                parse_amount(bad)

    def test_number_check_treats_them_as_the_same(self):
        # The question says 2M; the answer may write it any of these ways.
        for answer in ["₱2,000,000", "2,000,000", "₱2M", "2 million pesos", "₱2,000,000.00"]:
            self.assertEqual(unsupported_amounts(f"To reach {answer}, save more.", ["Can I save 2M?"]), [], answer)
        # And the other way round: the tool result says 2000000.00, the answer says 2M.
        self.assertEqual(unsupported_amounts("Your ₱2M goal", ['{"target_amount": "2000000.00"}']), [])
        # A scaled amount found nowhere is still caught.
        self.assertEqual(unsupported_amounts("You need ₱3M", ["Can I save 2M?"]), [D("3000000.00")])

    def test_traces_redact_scaled_amounts(self):
        self.assertEqual(MONEY.sub("[x]", "a 1M peso car, 2 million, ₱2M or 500k in 5 years"),
                         "a [x] peso car, [x], [x] or [x] in 5 years")


class SavingsGoalTest(unittest.TestCase):
    def test_hand_checked_two_million_in_five_years(self):
        # 2,000,000 / 60 = 33,333.33 -> 33,334 rounded up. Net 26,300: short by 33,334 - 26,300 = 7,034.
        # At the current pace: 2,000,000 / 26,300 = 76.05 -> 77 months. By the deadline: 26,300 x 60 = 1,578,000.
        for amount, deadline in [("2M", {"target_years": 5}), ("2 million", {"target_months": 60}),
                                 ("₱2,000,000", {"target_months": 60}), (2000000, {"target_years": 5})]:
            result = plan_savings(pace(), TODAY, target_amount=amount, **deadline)
            self.assertEqual(result["monthly_saving_needed"], D("33334.00"))
            self.assertEqual(result["status"], "short")
            self.assertEqual(result["short_by_each_month"], D("7034.00"))
            self.assertEqual(result["if_short"]["extra_needed_each_month"], D("7034.00"))
            self.assertEqual(result["if_short"]["months_at_current_pace"], 77)
            self.assertEqual(result["if_short"]["time_at_current_pace"], "6 years and 5 months")
            self.assertEqual(result["if_short"]["saved_by_deadline_at_current_pace"], D("1578000.00"))
            self.assertEqual(result["deadline_month"], "November 2031")  # Dec 2026 is month 1 of 60
        self.assertIn("No interest or investment return is assumed, because no rate was given.",
                      result["assumptions"])
        self.assertEqual(result["pace"]["months_used"], 3)
        self.assertEqual(result["pace"]["average_monthly_net"], D("26300.00"))

    def test_cuts_from_top_categories(self):
        # 10% below, rounded down to ₱50: 6,000 -> 5,400 (600); 3,000 -> 2,700 (300); 2,000 -> 1,800 (200).
        cuts = plan_savings(pace(), TODAY, target_amount="2M", target_years=5)["possible_cuts"]
        self.assertEqual([(c["category"], c["monthly_saving"]) for c in cuts["cuts"]],
                         [("Food and groceries", D("600.00")), ("Transportation", D("300.00")),
                          ("Entertainment", D("200.00"))])
        self.assertEqual(cuts["total_monthly_saving"], D("1100.00"))
        self.assertEqual(cuts["monthly_net_with_cuts"], D("27400.00"))
        self.assertEqual(cuts["months_to_reach_with_cuts"], 73)  # 2,000,000 / 27,400 = 72.99 -> 73

    def test_on_track(self):
        # 100,000 in 12 months: 8,333.33 -> 8,334; net 26,300 leaves 17,966 spare.
        result = plan_savings(pace(), TODAY, target_amount="100k", target_months=12)
        self.assertEqual((result["monthly_saving_needed"], result["status"], result["spare_each_month"]),
                         (D("8334.00"), "on_track", D("17966.00")))
        self.assertNotIn("if_short", result)

    def test_existing_savings_count(self):
        # (2,000,000 - 400,000) / 60 = 26,666.67 -> 26,667.
        result = plan_savings(pace(), TODAY, target_amount="2M", target_years=5, current_savings="400k")
        self.assertEqual(result["monthly_saving_needed"], D("26667.00"))
        self.assertEqual(result["missing_details"], [])

    def test_reverse_when_will_i_reach_it(self):
        # 2,000,000 / 10,000 = 200 months = 16 years 8 months, from December 2026: July 2043.
        result = plan_savings(pace(), TODAY, target_amount="2 million", monthly_saving="10,000")
        reach = result["at_monthly_saving"]
        self.assertEqual((reach["months_to_reach"], reach["time_to_reach"], reach["month_reached"]),
                         (200, "16 years and 8 months", "July 2043"))
        self.assertIn("when you want to reach it (in months or years)", result["missing_details"])
        # Cuts are added to the stated 10,000: 2,000,000 / 11,100 = 180.18 -> 181 months.
        self.assertEqual(result["possible_cuts"]["monthly_saving_with_cuts"], D("11100.00"))
        self.assertEqual(result["possible_cuts"]["months_to_reach_with_cuts"], 181)

    def test_projections_without_a_deadline(self):
        # At 10,000 a month: 120,000 after 1 year, 600,000 after 5, 1,200,000 after 10.
        result = plan_savings(pace(), TODAY, target_amount="2M", monthly_saving="10000")
        self.assertEqual(result["amount_after_years"], {"1 year": D("120000.00"), "2 years": D("240000.00"),
                                                        "3 years": D("360000.00"), "5 years": D("600000.00"),
                                                        "10 years": D("1200000.00")})
        self.assertNotIn("amount_after_years", plan_savings(pace(), TODAY, target_amount="2M", target_years=5))

    def test_both_reverse_questions_in_one_call(self):
        # When is 2,000,000 reached at 10,000 a month (200 months), and how much in 5 years (600,000)?
        result = plan_savings(pace(), TODAY, target_amount="2M", monthly_saving="10000", target_years=5)
        self.assertEqual(result["at_monthly_saving"]["months_to_reach"], 200)
        self.assertEqual(result["amount_by_deadline"], D("600000.00"))

    def test_reverse_how_much_in_five_years(self):
        # At the current pace: 26,300 x 60 = 1,578,000; with 100,000 saved: 1,678,000.
        self.assertEqual(plan_savings(pace(), TODAY, target_years=5)["amount_by_deadline"], D("1578000.00"))
        self.assertEqual(plan_savings(pace(), TODAY, target_years=5, current_savings=100000)["amount_by_deadline"],
                         D("1678000.00"))
        # At 10,000 a month: 600,000.
        self.assertEqual(plan_savings(pace(), TODAY, target_years=5, monthly_saving="10k")["amount_by_deadline"],
                         D("600000.00"))

    def test_no_deadline(self):
        # 500,000 / 26,300 = 19.01 -> 20 months.
        result = plan_savings(pace(), TODAY, target_amount="500k")
        self.assertEqual(result["at_current_pace"]["months_to_reach"], 20)
        self.assertNotIn("monthly_saving_needed", result)
        self.assertEqual(result["missing_details"], ["how much you have already saved",
                                                     "when you want to reach it (in months or years)"])

    def test_return_only_when_given(self):
        # 6% a year = 0.5% a month for 60 months: 1.005^60 = 1.34885;
        # 2,000,000 x 0.005 / 0.34885 = 28,665.60 -> 28,666.
        result = plan_savings(pace(), TODAY, target_amount="2M", target_years=5, yearly_return_percent=6)
        self.assertEqual(result["monthly_saving_needed"], D("28666.00"))
        self.assertEqual(result["assumptions"][0], "A yearly return of 6% is applied monthly, compounded.")
        # 10,000 a month at 0.5% a month passes 2,000,000 in month 139.
        reach = plan_savings(pace(), TODAY, target_amount="2M", monthly_saving=10000,
                             yearly_return_percent=6)["at_monthly_saving"]
        self.assertEqual(reach["months_to_reach"], 139)

    def test_already_reached(self):
        result = plan_savings(pace(), TODAY, target_amount="100k", current_savings="150k", target_months=12)
        self.assertEqual(result["monthly_saving_needed"], D("0.00"))
        self.assertEqual(result["at_current_pace"]["month_reached"], "already reached")


class PurchaseGoalTest(unittest.TestCase):
    def test_full_price_with_savings_and_deadline(self):
        # 1,000,000 - 100,000 saved = 900,000. At 26,300: 34.22 -> 35 months.
        # In 24 months: 900,000 / 24 = 37,500, short by 37,500 - 26,300 = 11,200.
        result = plan_purchase(pace(), TODAY, price="1M", current_savings="100,000", target_months=24)
        self.assertEqual(result["amount_to_save"], D("900000.00"))
        self.assertEqual((result["at_current_pace"]["months_to_reach"], result["at_current_pace"]["time_to_reach"]),
                         (35, "2 years and 11 months"))
        self.assertEqual(result["monthly_saving_needed"], D("37500.00"))
        self.assertEqual((result["status"], result["short_by_each_month"]), ("short", D("11200.00")))
        self.assertEqual(result["missing_details"], [])

    def test_missing_details_are_not_invented(self):
        result = plan_purchase(pace(), TODAY, price="1M")
        # 1,000,000 / 26,300 = 38.02 -> 39 months, as if nothing were saved (said in assumptions).
        self.assertEqual(result["at_current_pace"]["months_to_reach"], 39)
        self.assertIsNone(result["current_savings"])
        self.assertNotIn("loan", result)
        self.assertEqual(result["missing_details"], ["how much you have already saved for it",
                                                     "when you want to buy it (in months or years)"])
        self.assertTrue(any("nothing is saved" in a for a in result["assumptions"]))
        self.assertIn("running costs", result["running_costs_note"])

    def test_down_payment_and_loan(self):
        # 20% of 1,000,000 = 200,000 down; 50,000 saved -> 150,000 to save: 150,000 / 26,300 = 5.70 -> 6 months.
        # Loan 800,000 at 7% for 60 months: r = 0.07/12, 800,000 r / (1 - (1+r)^-60) = 15,840.96;
        # total 15,840.96 x 60 = 950,457.60; interest 150,457.60; left 26,300 - 15,840.96 = 10,459.04.
        result = plan_purchase(pace(), TODAY, price=1000000, current_savings=50000, down_payment_percent=20,
                               yearly_loan_rate=7, loan_term_months=60)
        self.assertEqual((result["down_payment"], result["amount_to_save"], result["at_current_pace"]["months_to_reach"]),
                         (D("200000.00"), D("150000.00"), 6))
        self.assertEqual(result["loan_amount"], D("800000.00"))
        loan = result["loan"]
        self.assertEqual((loan["monthly_payment"], loan["total_paid"], loan["total_interest"]),
                         (D("15840.96"), D("950457.60"), D("150457.60")))
        self.assertEqual(loan["left_each_month_after_payment"], D("10459.04"))
        self.assertTrue(loan["payment_fits_average_net"])
        self.assertEqual(loan["term"], "5 years")

    def test_loan_rate_without_term_asks_for_it(self):
        result = plan_purchase(pace(), TODAY, price="1M", current_savings=0, target_months=12,
                               down_payment_percent=20, yearly_loan_rate=7)
        self.assertNotIn("loan", result)
        self.assertEqual(result["missing_details"], ["the loan term (in months or years)"])

    def test_zero_interest(self):
        # 800,000 / 60 = 13,333.33.
        self.assertEqual(loan_payment(D("800000"), D("0"), 60), D("13333.33"))
        result = plan_purchase(pace(), TODAY, price="1M", current_savings=0, down_payment_percent=20,
                               yearly_loan_rate=0, loan_term_months=60, target_months=12)
        self.assertEqual(result["loan"]["total_interest"], D("0.00"))

    def test_payment_that_does_not_fit(self):
        # 12,000,000 at 7% for 60 months: 15,840.96 x 15 = 237,614.4 -> 237,614.42 a month, far above 26,300.
        result = plan_purchase(pace(), TODAY, price="15M", current_savings="3M", yearly_loan_rate=7,
                               loan_term_months=60, target_years=2)
        self.assertEqual(result["loan_amount"], D("12000000.00"))
        self.assertFalse(result["loan"]["payment_fits_average_net"])
        self.assertLess(result["loan"]["left_each_month_after_payment"], 0)
        self.assertTrue(any("current savings are used as the down payment" in a for a in result["assumptions"]))

    def test_zero_or_negative_net(self):
        for net in ("0.00", "-2500.00"):
            result = plan_purchase(pace(net=net), TODAY, price="1M", current_savings=0, target_months=24)
            self.assertIsNone(result["at_current_pace"]["months_to_reach"])
            self.assertIn("never reached", result["pace_note"])
            self.assertEqual(result["status"], "short")
            self.assertNotIn("saved_by_deadline_at_current_pace", result)

    def test_no_complete_months(self):
        result = plan_purchase(pace(months=0), TODAY, price="1M", current_savings=0, target_months=24)
        self.assertEqual(result["pace"]["months_used"], 0)
        self.assertIsNone(result["at_current_pace"]["months_to_reach"])
        self.assertEqual(result["monthly_saving_needed"], D("41667.00"))  # 1,000,000 / 24 = 41,666.67 -> 41,667
        self.assertEqual(result["status"], "unknown_pace")
        self.assertNotIn("possible_cuts", result)
        self.assertFalse(any("average monthly net" in a for a in result["assumptions"]))

    def test_invalid_inputs(self):
        for inputs in [{"price": "-5"}, {"price": 0}, {"price": "abc"}, {"price": "1M", "target_months": 0},
                       {"price": "1M", "target_months": 12, "target_years": 1},
                       {"price": "1M", "down_payment_percent": 120}, {"price": "1M", "yearly_loan_rate": -1},
                       {"price": "1M", "loan_term_months": 2.5}, {"price": "1M", "current_savings": "-1"}]:
            with self.assertRaises(ValueError, msg=inputs):
                plan_purchase(pace(), TODAY, **inputs)
        with self.assertRaises(ValueError):
            plan_savings(pace(), TODAY)  # neither a target nor a deadline


class FromRecordsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = FakeSupabase()
        cls.client = create_client(cls.fake.url, "test-anon-key")
        cls.user_id = cls.client.auth.sign_up({"email": "goal@example.test", "password": "test-pass-123"}).user.id
        # September to November: 40,000 in, 6,000 + 3,000 + 2,000 + 1,500 + 1,200 = 13,700 out: net 26,300.
        for month in (9, 10, 11):
            add_transaction(cls.client, cls.user_id, date(2026, month, 1), "Pay", "40000", "income", "Salary")
            for amount, category in [("6000", "Food and groceries"), ("3000", "Transportation"),
                                     ("2000", "Entertainment"), ("1500", "Utilities"), ("1200", "Other")]:
                add_transaction(cls.client, cls.user_id, date(2026, month, 5), "", amount, "expense", category)
        # December is not complete, so it is left out, however large.
        add_transaction(cls.client, cls.user_id, date(2026, 12, 2), "Bonus", "90000", "income", "Salary")
        cls.tools = {t.name: t for t in get_finance_tools(cls.client, cls.user_id)}

    @classmethod
    def tearDownClass(cls):
        cls.fake.stop()

    def test_averages_use_complete_months_only(self):
        averages = monthly_averages(self.client, self.user_id, TODAY)
        self.assertEqual((averages["months_used"], averages["first_month"], averages["last_month"]),
                         (3, date(2026, 9, 1), date(2026, 11, 1)))
        self.assertEqual((averages["income"], averages["expenses"], averages["net"]),
                         (D("40000.00"), D("13700.00"), D("26300.00")))
        self.assertEqual(list(averages["categories"])[:3], ["Food and groceries", "Transportation", "Entertainment"])

    def test_lookback_is_capped(self):
        # Seen from July 2027, the complete months are September 2026 to June 2027; the last 6 are used.
        averages = monthly_averages(self.client, self.user_id, date(2027, 7, 15))
        self.assertEqual((averages["months_used"], averages["first_month"]), (6, date(2027, 1, 1)))
        self.assertEqual(averages["net"], D("0.00"))  # no records from January to June

    def test_tool_returns_quotable_text_and_hand_checked_figures(self):
        result = self.tools["plan_goal"].invoke({"goal_type": "savings", "target_amount": "2M", "target_years": 5})
        self.assertEqual(result["monthly_saving_needed"], "33334.00")
        self.assertEqual(result["short_by_each_month"], "7034.00")
        self.assertEqual(result["if_short"]["months_at_current_pace"], 77)
        self.assertEqual(result["pace"]["average_monthly_net"], "26300.00")
        json.dumps(result)  # plain JSON for the model

    def test_tool_reports_bad_input_instead_of_failing(self):
        self.assertEqual(self.tools["plan_goal"].invoke({"goal_type": "purchase"}),
                         {"error": "A purchase goal needs the price."})
        self.assertIn("is not an amount", self.tools["plan_goal"].invoke(
            {"goal_type": "purchase", "price": "a lot"})["error"])

    def test_tool_ignores_fields_of_the_other_goal_type(self):
        result = self.tools["plan_goal"].invoke({"goal_type": "savings", "target_amount": "100k", "target_months": 12,
                                                 "yearly_loan_rate": 7})
        self.assertNotIn("loan", result)

    def test_account_with_no_data(self):
        other = create_client(self.fake.url, "test-anon-key")
        other_id = other.auth.sign_up({"email": "nodata@example.test", "password": "test-pass-123"}).user.id
        result = plan_goal(other, other_id, "purchase", today=TODAY, price="1M")
        self.assertEqual(result["pace"], {"months_used": 0,
                                          "note": "No complete month of records yet, so the monthly pace is unknown."})
        self.assertIsNone(result["at_current_pace"]["months_to_reach"])


if __name__ == "__main__":
    unittest.main()
