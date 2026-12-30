"""Tests for the agent's finance tools, called directly with no LLM.

Run from the project folder:
    .venv\\Scripts\\python.exe -m unittest discover tests -v
"""

import sys
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import no_tracing  # noqa: E402,F401  (before any app import: tracing off in tests)

from supabase import create_client  # noqa: E402

from agent.tools import MAX_LISTED_TRANSACTIONS, get_finance_tools  # noqa: E402
from fake_supabase import FakeSupabase  # noqa: E402
from services.budgets import set_budget  # noqa: E402
from services.savings import suggest_target  # noqa: E402
from services.transactions import add_transaction  # noqa: E402

MODEL_ARGS = {"start_date", "end_date", "category", "type", "sort", "month", "month_a", "month_b",
              # plan_goal
              "goal_type", "price", "target_amount", "current_savings", "target_months", "target_years",
              "monthly_saving", "yearly_return_percent", "down_payment_percent", "yearly_loan_rate",
              "loan_term_months"}

ALICE_TRANSACTIONS = [
    # November 2026
    ("2026-11-15", "Pay", "45000", "income", "Salary"),
    ("2026-11-01", "Rent", "12500", "expense", "Housing"),
    ("2026-11-30", "Groceries", "5000", "expense", "Food and groceries"),
    # December 2026
    ("2026-12-15", "Pay", "50000", "income", "Salary"),
    ("2026-12-01", "Rent", "12500", "expense", "Housing"),
    ("2026-12-05", "Groceries", "6400", "expense", "Food and groceries"),
    ("2026-12-31", "Candy", "0.10", "expense", "Food and groceries"),
    ("2026-12-10", "Fares", "950", "expense", "Transportation"),
    ("2026-12-20", "Movies", "300", "expense", "Entertainment"),
    # January 2027, just past December
    ("2027-01-01", "Groceries", "100", "expense", "Food and groceries"),
]
ALICE_DECEMBER_BUDGETS = [
    ("Housing", "12000"),  # 104.2% used: over
    ("Food and groceries", "7000"),  # 91.4% used: near
    ("Transportation", "2000"),  # 47.5% used: ok
    ("Health", "1000"),  # nothing spent: ok
]


def sign_up(fake: FakeSupabase, email: str):
    client = create_client(fake.url, "test-anon-key")
    user = client.auth.sign_up({"email": email, "password": "test-pass-123"}).user
    return client, user.id


class FinanceToolsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = FakeSupabase()
        alice, alice_id = sign_up(cls.fake, "alice@example.test")
        for day, description, amount, kind, category in ALICE_TRANSACTIONS:
            add_transaction(
                alice, alice_id, date.fromisoformat(day), description, amount, kind, category
            )
        for category, limit in ALICE_DECEMBER_BUDGETS:
            set_budget(alice, alice_id, date(2026, 12, 1), category, limit)
        cls.alice_id = alice_id
        cls.alice = {t.name: t for t in get_finance_tools(alice, alice_id)}

        bob, bob_id = sign_up(cls.fake, "bob@example.test")
        cls.bob = {t.name: t for t in get_finance_tools(bob, bob_id)}

    @classmethod
    def tearDownClass(cls):
        cls.fake.stop()

    # --- security ---------------------------------------------------------

    def test_six_tools_with_expected_names(self):
        self.assertEqual(
            sorted(self.alice),
            [
                "analyze_spending",
                "compare_monthly_spending",
                "generate_savings_plan",
                "get_budget_status",
                "get_transactions",
                "plan_goal",
            ],
        )

    def test_model_cannot_see_or_set_user_or_client(self):
        for tool in self.alice.values():
            visible = set(tool.tool_call_schema.model_json_schema()["properties"])
            self.assertTrue(visible <= MODEL_ARGS, f"{tool.name} exposes {visible}")
            self.assertFalse({"user_id", "client"} & visible)

    def test_forged_user_id_in_input_is_ignored(self):
        # Bob's tools, handed Alice's id, still only see Bob's (empty) data.
        result = self.bob["get_transactions"].invoke({"user_id": self.alice_id})
        self.assertEqual(result["transaction_count"], 0)
        result = self.bob["analyze_spending"].invoke(
            {"month": "2026-12", "user_id": self.alice_id}
        )
        self.assertEqual(result["total_expenses"], "0.00")

    # --- get_transactions -------------------------------------------------

    def test_transactions_all(self):
        result = self.alice["get_transactions"].invoke({})
        self.assertEqual(result["transaction_count"], 10)
        self.assertEqual(result["total_income"], "95000.00")
        self.assertEqual(result["total_expenses"], "37750.10")
        self.assertEqual(result["net_cash_flow"], "57249.90")
        self.assertEqual({t["type"] for t in result["transactions"]}, {"income", "expense"})
        self.assertEqual(result["transactions"][0]["date"], "2027-01-01")
        self.assertFalse(result["truncated"])
        self.assertNotIn("user_id", result["transactions"][0])

    def test_transactions_filters_run_in_the_database(self):
        self.fake.queries.clear()
        result = self.alice["get_transactions"].invoke(
            {
                "start_date": "2026-12-01",
                "end_date": "2026-12-31",
                "category": "Food and groceries",
                "type": "expense",
            }
        )
        self.assertEqual(
            [(t["date"], t["amount"]) for t in result["transactions"]],
            [("2026-12-31", "0.10"), ("2026-12-05", "6400.00")],
        )
        self.assertEqual(result["total_expenses"], "6400.10")
        # Expenses only: a net of income minus expenses would mislead.
        self.assertIsNone(result["net_cash_flow"])
        query = self.fake.queries[-1]
        for part in ("category=eq.", "type=eq.expense", "transaction_date=gte.2026-12-01",
                     "transaction_date=lte.2026-12-31"):
            self.assertIn(part, query)

    def test_transactions_largest_first(self):
        newest = self.alice["get_transactions"].invoke({"start_date": "2026-12-01", "end_date": "2026-12-31"})
        result = self.alice["get_transactions"].invoke(
            {"start_date": "2026-12-01", "end_date": "2026-12-31", "sort": "largest"}
        )
        amounts = [Decimal(t["amount"]) for t in result["transactions"]]
        self.assertEqual(amounts, sorted(amounts, reverse=True))
        # Income and expenses together, so the largest may be either type.
        self.assertEqual(result["transactions"][0]["amount"],
                         max(newest["transactions"], key=lambda t: Decimal(t["amount"]))["amount"])
        self.assertEqual(result["filters"]["sort"], "largest")
        self.assertEqual(
            (result["transaction_count"], result["total_income"], result["total_expenses"]),
            (newest["transaction_count"], newest["total_income"], newest["total_expenses"]),
        )

    def test_transactions_largest_first_before_the_cap(self):
        dave, dave_id = sign_up(self.fake, "dave@example.test")
        for day in range(1, 29):
            for n in (1, 2):
                add_transaction(dave, dave_id, date(2026, 3, day), "", "1", "expense", "Other")
        add_transaction(dave, dave_id, date(2026, 1, 1), "Oldest and largest", "999", "expense", "Other")
        tools = {t.name: t for t in get_finance_tools(dave, dave_id)}
        result = tools["get_transactions"].invoke({"sort": "largest"})
        self.assertTrue(result["truncated"])
        self.assertEqual(result["transactions"][0]["description"], "Oldest and largest")

    def test_transactions_bad_sort_comes_back_as_a_message(self):
        result = self.alice["get_transactions"].invoke({"sort": "random"})
        self.assertIsInstance(result, str)

    def test_transactions_end_date_is_inclusive(self):
        result = self.alice["get_transactions"].invoke(
            {"start_date": "2026-12-31", "end_date": "2026-12-31"}
        )
        self.assertEqual([t["description"] for t in result["transactions"]], ["Candy"])

    def test_transactions_bad_combinations(self):
        result = self.alice["get_transactions"].invoke(
            {"start_date": "2026-12-31", "end_date": "2026-12-01"}
        )
        self.assertEqual(result, {"error": "start_date is after end_date."})
        result = self.alice["get_transactions"].invoke(
            {"category": "Salary", "type": "expense"}
        )
        self.assertIn("error", result)

    def test_transactions_none_found(self):
        result = self.alice["get_transactions"].invoke(
            {"start_date": "2020-01-01", "end_date": "2020-12-31"}
        )
        self.assertEqual(result["transaction_count"], 0)
        self.assertEqual(result["transactions"], [])
        self.assertEqual(result["total_expenses"], "0.00")
        self.assertEqual(result["net_cash_flow"], "0.00")

    def test_transactions_list_is_capped(self):
        carol, carol_id = sign_up(self.fake, "carol@example.test")
        for day in range(1, 29):
            for kind, category in (("expense", "Other"), ("income", "Freelance")):
                add_transaction(carol, carol_id, date(2026, 2, day), "", "1", kind, category)
        tools = {t.name: t for t in get_finance_tools(carol, carol_id)}
        result = tools["get_transactions"].invoke({})
        self.assertEqual(result["transaction_count"], 56)
        self.assertEqual(len(result["transactions"]), MAX_LISTED_TRANSACTIONS)
        self.assertTrue(result["truncated"])
        self.assertEqual(result["total_expenses"], "28.00")  # totals cover every match

    # --- analyze_spending -------------------------------------------------

    def test_analyze_spending(self):
        result = self.alice["analyze_spending"].invoke({"month": "2026-12"})
        self.assertEqual(result["total_expenses"], "20150.10")
        self.assertEqual(
            [(c["category"], c["spent"], c["share_of_expenses_percent"]) for c in result["categories"]],
            [
                ("Housing", "12500.00", 62.0),
                ("Food and groceries", "6400.10", 31.7),
                ("Transportation", "950.00", 4.7),
                ("Entertainment", "300.00", 1.4),
            ],
        )

    def test_analyze_spending_empty_month(self):
        result = self.alice["analyze_spending"].invoke({"month": "2025-01"})
        self.assertEqual(result, {"month": "2025-01", "total_expenses": "0.00", "categories": []})

    # --- get_budget_status ------------------------------------------------

    def test_budget_status(self):
        result = self.alice["get_budget_status"].invoke({"month": "2026-12"})
        self.assertEqual(result["budget_count"], 4)
        by_category = {b["category"]: b for b in result["budgets"]}
        self.assertEqual(
            by_category["Housing"],
            {"category": "Housing", "limit": "12000.00", "spent": "12500.00",
             "remaining": "-500.00", "utilization_percent": 104.1, "status": "over"},
        )
        self.assertEqual(by_category["Food and groceries"]["status"], "near")
        self.assertEqual(by_category["Food and groceries"]["remaining"], "599.90")
        self.assertEqual(by_category["Transportation"]["status"], "ok")
        self.assertEqual(by_category["Health"]["spent"], "0.00")

    def test_budget_status_no_budgets(self):
        result = self.alice["get_budget_status"].invoke({"month": "2026-11"})
        self.assertEqual(result, {"month": "2026-11", "budget_count": 0, "budgets": []})

    # --- compare_monthly_spending ----------------------------------------

    def test_compare_months(self):
        result = self.alice["compare_monthly_spending"].invoke(
            {"month_a": "2026-11", "month_b": "2026-12"}
        )
        self.assertEqual((result["month_a"], result["month_b"]), ("2026-11", "2026-12"))
        self.assertEqual(
            result["expenses"],
            {"month_a": "17500.00", "month_b": "20150.10", "change": "2650.10", "change_percent": 15.1},
        )
        self.assertEqual(result["income"]["change_percent"], 11.1)
        self.assertEqual(result["net_cash_flow"]["change"], "2349.90")
        categories = result["expense_categories"]
        self.assertEqual(
            sorted(categories),
            ["Entertainment", "Food and groceries", "Housing", "Transportation"],
        )
        self.assertIsNone(categories["Entertainment"]["change_percent"])  # nothing in November
        self.assertEqual(categories["Food and groceries"]["change"], "1400.10")
        self.assertEqual(categories["Housing"]["change_percent"], 0.0)

    def test_compare_empty_months(self):
        result = self.alice["compare_monthly_spending"].invoke(
            {"month_a": "2025-01", "month_b": "2025-02"}
        )
        self.assertEqual(result["expense_categories"], {})
        self.assertEqual(
            result["net_cash_flow"],
            {"month_a": "0.00", "month_b": "0.00", "change": "0.00", "change_percent": None},
        )

    # --- generate_savings_plan -------------------------------------------

    def test_savings_plan(self):
        result = self.alice["generate_savings_plan"].invoke({"month": "2026-12"})
        self.assertEqual(
            (result["total_income"], result["total_expenses"], result["net_cash_flow"]),
            ("50000.00", "20150.10", "29849.90"),
        )
        self.assertEqual(result["budget_count"], 4)
        self.assertEqual(
            result["over_budget"],
            [{"category": "Housing", "limit": "12000.00", "spent": "12500.00",
              "over_by": "500.00", "utilization_percent": 104.1}],
        )
        self.assertEqual(
            result["near_limit"],
            [{"category": "Food and groceries", "limit": "7000.00", "spent": "6400.10",
              "remaining": "599.90", "utilization_percent": 91.4}],
        )
        self.assertEqual(
            [(c["category"], c["budget_status"]) for c in result["top_spending"]],
            [("Housing", "over"), ("Food and groceries", "near"), ("Transportation", "ok")],
        )
        self.assertNotIn("advice", str(result).lower())
        self.assertEqual(result["month_name"], "December 2026")

    def test_savings_plan_suggestions_are_calculated(self):
        result = self.alice["generate_savings_plan"].invoke({"month": "2026-12"})
        suggestions = {s["category"]: s for s in result["suggestions"]}
        # One per top category, each for the month asked about.
        self.assertEqual(list(suggestions), [c["category"] for c in result["top_spending"]])
        self.assertTrue(all(s["month"] == "2026-12" for s in result["suggestions"]))
        # 10% below spending, rounded down to ₱50: 12,500 -> 11,250; 6,400.10 -> 5,750.
        self.assertEqual(
            (suggestions["Housing"]["current_spending"], suggestions["Housing"]["suggested_target"],
             suggestions["Housing"]["saving"]),
            ("12500.00", "11250.00", "1250.00"),
        )
        self.assertEqual(
            (suggestions["Food and groceries"]["suggested_target"], suggestions["Food and groceries"]["saving"]),
            ("5750.00", "650.10"),
        )
        for s in result["suggestions"]:
            spent, target, saving = (Decimal(s[k]) for k in ("current_spending", "suggested_target", "saving"))
            self.assertLess(target, spent)
            self.assertEqual(saving, spent - target)
        self.assertEqual(
            Decimal(result["total_saving"]), sum(Decimal(s["saving"]) for s in result["suggestions"])
        )

    def test_suggest_target_rules(self):
        D = Decimal
        # A budget below the 10% cut becomes the target.
        self.assertEqual(suggest_target(D("2000.00"), D("1500.00"))["target"], D("1500.00"))
        # A budget above the cut does not raise the target.
        self.assertEqual(suggest_target(D("2000.00"), D("2500.00"))["target"], D("1800"))
        self.assertEqual(suggest_target(D("1400.00"))["saving"], D("150.00"))  # 1,260 -> 1,250
        # Too small to cut to a round amount: no suggestion rather than ₱0.
        self.assertIsNone(suggest_target(D("40.00")))

    def test_savings_plan_empty_month_has_no_suggestions(self):
        result = self.alice["generate_savings_plan"].invoke({"month": "2025-01"})
        self.assertEqual((result["suggestions"], result["total_saving"]), ([], "0.00"))

    def test_savings_plan_without_budgets(self):
        result = self.alice["generate_savings_plan"].invoke({"month": "2026-11"})
        self.assertEqual(result["budget_count"], 0)
        self.assertEqual((result["over_budget"], result["near_limit"]), ([], []))
        self.assertEqual(
            [(c["category"], c["budget_status"]) for c in result["top_spending"]],
            [("Housing", "no budget"), ("Food and groceries", "no budget")],
        )

    def test_savings_plan_empty_month(self):
        result = self.alice["generate_savings_plan"].invoke({"month": "2025-01"})
        self.assertEqual(result["total_expenses"], "0.00")
        self.assertEqual(result["top_spending"], [])

    # --- invalid input from the model --------------------------------------

    def test_invalid_input_comes_back_as_a_message(self):
        for name, args in [
            ("analyze_spending", {"month": "2026-13"}),
            ("analyze_spending", {"month": "December"}),
            ("get_transactions", {"category": "Gadgets"}),
            ("get_transactions", {"start_date": "12/01/2026"}),
            ("compare_monthly_spending", {"month_a": "2026-11"}),
        ]:
            result = self.alice[name].invoke(args)
            self.assertIsInstance(result, str, f"{name} {args}")
            self.assertIn("error", result.lower())


if __name__ == "__main__":
    unittest.main()
