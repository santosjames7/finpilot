"""Tests for the Dashboard's layout and display helpers (docs/design.md).

Uses a stand-in Supabase, so no real account.
"""

import os
import re
import sys
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import streamlit as st  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402
from supabase import create_client  # noqa: E402

from fake_supabase import FakeSupabase  # noqa: E402
from services.budgets import set_budget  # noqa: E402
from services.transactions import add_transaction  # noqa: E402
from ui import budget_rows_html, change_html, month_fraction, month_name  # noqa: E402

PASSWORD = "test-pass-123"
TODAY = date.today()
MONTH = TODAY.replace(day=1)
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")


def budget(category, spent, limit, status):
    spent, limit = Decimal(spent), Decimal(limit)
    return {"category": category, "spent": spent, "limit": limit,
            "utilization": spent * 100 / limit, "status": status}


class HelperTest(unittest.TestCase):
    def test_change_says_what_it_compares_to(self):
        up = {"change": Decimal("120"), "change_percent": Decimal("12.4")}
        self.assertIn("+12%", change_html(up, True))
        self.assertIn("vs last month", change_html(up, True))
        self.assertIn('class="good"', change_html(up, True))
        self.assertIn('class="bad"', change_html(up, False))  # more expenses is worse
        self.assertIn("-12%", change_html({"change": Decimal("-1"), "change_percent": Decimal("-12")}, True))
        self.assertIn("No figure last month", change_html({"change": Decimal("5"), "change_percent": None}, True))
        self.assertIn("No change vs last month", change_html({"change": Decimal("0"), "change_percent": Decimal("0")}, True))

    def test_today_tick(self):
        rows = budget_rows_html([budget("Food", "2850", "5000", "ok")], 0.6)
        self.assertIn('class="today" style="left:calc(60.0% - 1px)"', rows)
        self.assertIn("57.0% spent · 60% of the month passed", rows)
        self.assertNotIn('class="today"', budget_rows_html([budget("Food", "2850", "5000", "ok")], None))

    def test_budget_status_notes(self):
        over = budget_rows_html([budget("Fun", "1650", "1500", "over")], None)
        self.assertIn("Over the limit by ₱150.00", over)
        self.assertIn("width:100.0%", over)  # the bar stops at the end of the track
        self.assertIn("Close to the limit, ₱140.00 left</span> · 93.0% spent",
                      budget_rows_html([budget("Bus", "1860", "2000", "near")], None))
        self.assertIn("Within the limit, ₱2,150.00 left", budget_rows_html([budget("Food", "2850", "5000", "ok")], None))

    def test_category_is_escaped(self):
        self.assertIn("&lt;b&gt;", budget_rows_html([budget("<b>", "1", "2", "ok")], None))

    def test_month_fraction(self):
        self.assertAlmostEqual(month_fraction(date(2026, 12, 1), date(2026, 12, 31)), 1.0)
        self.assertAlmostEqual(month_fraction(date(2026, 11, 1), date(2026, 11, 15)), 0.5)
        self.assertIsNone(month_fraction(date(2026, 11, 1), date(2026, 12, 15)))


class DashboardPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = FakeSupabase()
        os.environ["SUPABASE_URL"] = cls.fake.url
        os.environ["SUPABASE_ANON_KEY"] = "test-anon-key"
        st.cache_resource.clear()
        client = create_client(cls.fake.url, "test-anon-key")
        user_id = client.auth.sign_up({"email": "dash@example.test", "password": PASSWORD}).user.id
        add_transaction(client, user_id, MONTH, "Salary", "32000", "income", "Salary")
        add_transaction(client, user_id, MONTH, "Groceries", "1100", "expense", "Food and groceries")
        add_transaction(client, user_id, MONTH, "Movies", "2000", "expense", "Entertainment")
        set_budget(client, user_id, MONTH, "Entertainment", "2500")
        client.auth.sign_out({"scope": "local"})
        client.auth.sign_up({"email": "empty@example.test", "password": PASSWORD})
        client.auth.sign_out({"scope": "local"})
        client.auth.sign_up({"email": "dialog@example.test", "password": PASSWORD})

    @classmethod
    def tearDownClass(cls):
        st.cache_resource.clear()
        cls.fake.stop()

    def open_dashboard(self, email):
        app = AppTest.from_file(str(APP / "Home.py"), default_timeout=30).run()
        app.text_input(key="login_email").input(email)
        app.text_input(key="login_password").input(PASSWORD)
        next(b for b in app.button if b.label == "Log in").click()
        app.run()
        self.assertFalse(app.exception)
        return app

    def page_html(self, app):
        return "\n".join(m.value for m in app.main.markdown if "<style>" not in m.value)

    def test_order_and_figures(self):
        app = self.open_dashboard("dash@example.test")
        self.assertEqual(app.title[0].value, month_name(MONTH))
        self.assertEqual([b.label for b in app.main.button],
                         ["Add transaction", "How do I save for a ₱1M car?", "How do I save ₱2M in 5 years?",
                          "Where can I cut back this month?", "Entertainment", "Food and groceries"])
        text = self.page_html(app)
        # Net cash flow comes first and is the main figure.
        self.assertRegex(text, r'class="stat stat-main"><div class="stat-label">Net cash flow</div>'
                               r'<div class="stat-value accent">₱28,900.00')
        self.assertNotIn("Get started", text)  # all first steps done
        order = [text.index(part) for part in ("Net cash flow", "Ask FinPilot", "Cash flow, last 6 months",
                                               "Spending by category", "Budgets", "Recent transactions")]
        self.assertEqual(order, sorted(order))
        self.assertEqual(len(app.get("plotly_chart")), 1)  # the donut is gone
        # Ranked list: Entertainment (₱2,000.00) above Food and groceries (₱1,100.00).
        self.assertLess(text.index('<span class="figure">₱2,000.00 <span class="muted">65%'),
                        text.index('<span class="figure">₱1,100.00 <span class="muted">35%'))
        self.assertIn('class="today"', text)  # the current month's budget has the tick
        self.assertIn("-₱1,100.00", text)  # one peso format, also for expenses
        self.assertNotRegex(text, EMOJI)

    def test_add_transaction_dialog(self):
        app = self.open_dashboard("dialog@example.test")
        next(b for b in app.main.button if b.label == "Add transaction").click()
        app.run()
        app.text_input(key="add_0_description").input("Bus fare")
        app.number_input(key="add_0_amount").set_value(45.5)
        app.selectbox(key="add_0_category_expense").select("Transportation")
        next(b for b in app.button if b.label == "Save").click()
        app.run()
        self.assertFalse(app.exception)
        self.assertEqual(app.success[0].value, "Added ₱45.50 expense in Transportation.")
        self.assertIn("Bus fare", self.page_html(app))

    def test_empty_account(self):
        app = self.open_dashboard("empty@example.test")
        self.assertFalse(app.exception)
        text = self.page_html(app)
        self.assertIn("No income or expenses recorded", text)
        self.assertIn(f"No expenses recorded in {month_name(MONTH)}", text)
        self.assertIn(f"No budgets for {month_name(MONTH)}", text)
        self.assertIn("No transactions yet", text)
        self.assertEqual(len(app.get("plotly_chart")), 0)
        self.assertEqual([b.label for b in app.main.button],
                         ["Add transaction", "Add income", "Add an expense", "How do I save for a ₱1M car?",
                          "How do I save ₱2M in 5 years?", "Where can I cut back this month?",
                          "Add transaction", "Add an expense"])
        self.assertIn("0 of 3 done", text)
        self.assertNotRegex(text, EMOJI)


if __name__ == "__main__":
    unittest.main()
