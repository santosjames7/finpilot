"""Tests for the Transactions, Budgets and Assistant layouts (docs/design.md).

Uses a stand-in Supabase, so no real account. Each test that changes data has
its own account, so the tests do not depend on each other.
"""

import os
import re
import sys
import unittest
from datetime import date
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import streamlit as st  # noqa: E402
from langchain_core.messages import AIMessage  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402
from supabase import create_client  # noqa: E402

import agent.graph as graph  # noqa: E402
from fake_supabase import FakeSupabase  # noqa: E402
from services.budgets import get_budget_status, set_budget  # noqa: E402
from services.transactions import add_transaction, list_transactions  # noqa: E402
from test_agent_loop import call, scripted  # noqa: E402
from ui import month_name, totals_html  # noqa: E402

PASSWORD = "test-pass-123"
MONTH = date.today().replace(day=1)
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")
ACCOUNTS = ["list", "add", "edit", "delete", "budgets", "budget-edit", "empty", "chat"]


def email(name):
    return f"{name}@pages.example.test"


class TotalsTest(unittest.TestCase):
    ROWS = [{"type": "income", "amount": "1000"}, {"type": "expense", "amount": "1500.5"}]

    def test_all_shows_income_expenses_and_net(self):
        text = totals_html(self.ROWS, None)
        self.assertIn('<span class="muted">2 transactions</span>', text)
        self.assertIn('Net</span> <span class="figure bad">-₱500.50</span>', text)  # negative net in red

    def test_one_type_shows_one_total(self):
        self.assertEqual(totals_html(self.ROWS[1:], "expense"),
                         '<div class="totals"><span class="muted">1 transaction</span><span class="total">'
                         '<span class="muted">Total</span> <span class="figure ">₱1,500.50</span></span></div>')
        self.assertIn("₱0.00", totals_html([], "income"))


class PagesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = FakeSupabase()
        os.environ["SUPABASE_URL"] = cls.fake.url
        os.environ["SUPABASE_ANON_KEY"] = "test-anon-key"
        st.cache_resource.clear()
        cls.client = create_client(cls.fake.url, "test-anon-key")
        cls.ids = {}
        for name in ACCOUNTS:
            cls.ids[name] = cls.client.auth.sign_up({"email": email(name), "password": PASSWORD}).user.id
            if name in ("list", "edit", "delete", "budgets", "budget-edit"):
                add_transaction(cls.client, cls.ids[name], MONTH, "Salary", "32000", "income", "Salary")
                add_transaction(cls.client, cls.ids[name], MONTH, "Groceries", "4600", "expense",
                                "Food and groceries")
                add_transaction(cls.client, cls.ids[name], MONTH, "Movies", "1650", "expense", "Entertainment")
            if name in ("budgets", "budget-edit"):
                set_budget(cls.client, cls.ids[name], MONTH, "Food and groceries", "5000")
                set_budget(cls.client, cls.ids[name], MONTH, "Entertainment", "1500")
            cls.client.auth.sign_out({"scope": "local"})
        cls.models = []
        cls.real_get_chat_model = graph.get_chat_model
        graph.get_chat_model = lambda: cls.models.pop(0)

    @classmethod
    def tearDownClass(cls):
        graph.get_chat_model = cls.real_get_chat_model
        st.cache_resource.clear()
        cls.fake.stop()

    def rows(self, name):
        self.client.auth.sign_in_with_password({"email": email(name), "password": PASSWORD})
        try:
            return list_transactions(self.client, self.ids[name])
        finally:
            self.client.auth.sign_out({"scope": "local"})

    def open(self, name, page):
        app = AppTest.from_file(str(APP / "Home.py"), default_timeout=30).run()
        app.text_input(key="login_email").input(email(name))
        app.text_input(key="login_password").input(PASSWORD)
        next(b for b in app.button if b.label == "Log in").click()
        app.run()
        app.switch_page(page).run()
        self.assertFalse(app.exception, app.exception)
        return app

    def button(self, app, label):
        return next(b for b in app.button if b.label == label)

    def page_html(self, app):
        return "\n".join(m.value for m in app.main.markdown if "<style>" not in m.value)

    # --- Transactions ---------------------------------------------------------

    def test_transactions_table_first(self):
        app = self.open("list", "pages/2_Transactions.py")
        self.assertEqual(app.title[0].value, "Transactions")
        # One primary action; CSV import is a secondary button; edit and delete wait for a row.
        header = {b.label: b for b in app.main.button}
        self.assertEqual(header["Add transaction"].proto.type, "primary")
        self.assertEqual(header["Import CSV"].proto.type, "secondary")
        self.assertTrue(header["Edit"].disabled)
        self.assertTrue(header["Delete"].disabled)
        self.assertEqual(len(app.file_uploader), 0)  # only inside the import dialog
        table = app.dataframe[0].value
        self.assertEqual(list(table.columns), ["Date", "Description", "Amount", "Category"])
        self.assertEqual(sorted(table["Amount"]), sorted(["₱32,000.00", "-₱4,600.00", "-₱1,650.00"]))
        self.assertNotRegex(self.page_html(app), EMOJI)

    def tab(self, app, label):
        app.session_state["transactions_tab"] = label  # what a click on the tab sets
        app.run()
        self.assertFalse(app.exception, app.exception)
        return app

    def test_tabs_replace_the_type_filter(self):
        app = self.open("list", "pages/2_Transactions.py")
        self.assertEqual([t.label for t in app.tabs], ["All", "Expenses", "Income"])
        self.assertEqual([w.label for w in app.main.selectbox], ["Category"])  # no Type filter
        self.assertEqual(len(app.date_input), 1)  # one date range
        # All (the default): count, income, expenses and net.
        text = self.page_html(app)
        self.assertIn('<span class="muted">3 transactions</span>', text)
        for label, value in [("Income", "₱32,000.00"), ("Expenses", "₱6,250.00"), ("Net", "₱25,750.00")]:
            self.assertIn(f'<span class="muted">{label}</span> <span class="figure ">{value}</span>', text)
        self.assertEqual(len(app.selectbox(key="filter_category").options), 1 + 11 + 5)

        self.tab(app, "Income")
        self.assertEqual(list(app.dataframe[0].value["Description"]), ["Salary"])
        self.assertIn('1 transaction</span><span class="total"><span class="muted">Total</span> '
                      '<span class="figure ">₱32,000.00</span>', self.page_html(app))
        self.assertEqual(app.selectbox(key="filter_category").options,
                         ["All", "Salary", "Business", "Freelance", "Allowance", "Other income"])

        self.tab(app, "Expenses")
        self.assertEqual(sorted(app.dataframe[0].value["Description"]), ["Groceries", "Movies"])
        self.assertIn("₱6,250.00", self.page_html(app))
        self.assertNotIn("Salary", app.selectbox(key="filter_category").options)
        app.selectbox(key="filter_category").select("Entertainment").run()
        self.assertEqual(list(app.dataframe[0].value["Description"]), ["Movies"])
        self.assertIn('1 transaction</span><span class="total"><span class="muted">Total</span> '
                      '<span class="figure ">₱1,650.00</span>', self.page_html(app))

        # A category that does not fit the new tab goes back to All.
        self.tab(app, "Income")
        self.assertEqual(app.selectbox(key="filter_category").value, "All")
        app.selectbox(key="filter_category").select("Freelance").run()
        self.assertIn("No transactions match these filters", self.page_html(app))
        self.button(app, "Clear filters").click()
        app.run()
        self.assertEqual(len(app.dataframe[0].value), 1)  # still on Income

    def test_dates_stay_and_selection_clears_when_the_tab_changes(self):
        app = self.open("list", "pages/2_Transactions.py")
        app.date_input(key="filter_dates").set_value((MONTH, MONTH)).run()
        self.select_row(app, "Movies")
        self.tab(app, "Income")
        self.assertEqual(app.date_input(key="filter_dates").value, (MONTH, MONTH))
        self.assertTrue(self.button(app, "Edit").disabled)
        self.assertTrue(self.button(app, "Delete").disabled)

    def test_add_starts_with_the_tab_type(self):
        for tab, kind in [("All", "expense"), ("Expenses", "expense"), ("Income", "income")]:
            app = self.tab(self.open("list", "pages/2_Transactions.py"), tab)
            self.button(app, "Add transaction").click()
            app.run()
            self.assertEqual(app.segmented_control(key="new_0_kind").value, kind, tab)

    def test_add_in_a_dialog(self):
        app = self.open("add", "pages/2_Transactions.py")
        self.assertIn("No transactions yet", self.page_html(app))  # empty state
        self.button(app, "Add transaction").click()
        app.run()
        app.text_input(key="new_0_description").input("Bus fare")
        app.number_input(key="new_0_amount").set_value(45.5)
        app.selectbox(key="new_0_category_expense").select("Transportation")
        self.button(app, "Save").click()
        app.run()
        self.assertFalse(app.exception, app.exception)
        self.assertEqual(app.success[0].value, "Added ₱45.50 expense in Transportation.")
        self.assertEqual(list(app.dataframe[0].value["Description"]), ["Bus fare"])

        # A selection kept across an add could point at a different row.
        self.select_row(app, "Bus fare")
        self.button(app, "Add transaction").click()
        app.run()
        app.number_input(key="new_0_amount").set_value(10)
        self.button(app, "Save").click()
        app.run()
        self.assertTrue(self.button(app, "Edit").disabled)

    def select_row(self, app, description):
        row = list(app.dataframe[0].value["Description"]).index(description)
        key = next(d.key for d in app.dataframe if d.key and d.key.startswith("transactions_table"))
        app.session_state[key] = {"selection": {"rows": [row], "columns": []}}
        app.run()
        self.assertFalse(self.button(app, "Edit").disabled)

    def test_edit_selected_row_in_a_dialog(self):
        app = self.open("edit", "pages/2_Transactions.py")
        self.select_row(app, "Movies")
        self.button(app, "Edit").click()
        app.run()
        movie = next(r for r in self.rows("edit") if r["description"] == "Movies")
        app.number_input(key=f"edit_{movie['id']}_amount").set_value(1800)
        self.button(app, "Save changes").click()
        app.run()
        self.assertFalse(app.exception, app.exception)
        self.assertEqual(app.success[0].value, "Updated to ₱1,800.00 expense in Entertainment.")
        self.assertIn("-₱1,800.00", list(app.dataframe[0].value["Amount"]))
        self.assertTrue(self.button(app, "Edit").disabled)  # the selection is cleared

    def test_delete_asks_first(self):
        app = self.open("delete", "pages/2_Transactions.py")
        self.select_row(app, "Groceries")
        self.button(app, "Delete").click()
        app.run()
        self.assertIn("This cannot be undone.", [c.value for c in app.caption])
        self.button(app, "Keep it").click()
        app.run()
        self.assertEqual(len(self.rows("delete")), 3)  # nothing deleted

        self.select_row(app, "Groceries")
        self.button(app, "Delete").click()
        app.run()
        next(b for b in app.button if b.label == "Delete" and b.proto.type == "primary").click()
        app.run()
        self.assertFalse(app.exception, app.exception)
        self.assertEqual([r["description"] for r in self.rows("delete")].count("Groceries"), 0)
        self.assertIn("Deleted the ₱4,600.00 expense", app.success[0].value)

    def test_import_behind_a_secondary_button(self):
        app = self.open("list", "pages/2_Transactions.py")
        self.button(app, "Import CSV").click()
        app.run()
        self.assertFalse(app.exception, app.exception)
        self.assertEqual(len(app.get("file_uploader")), 1)
        self.assertTrue(any("Columns: " in c.value for c in app.caption))

    # --- Budgets --------------------------------------------------------------

    def test_budget_rows(self):
        app = self.open("budgets", "pages/3_Budgets.py")
        self.assertEqual(app.title[0].value, "Budgets")
        text = self.page_html(app)
        self.assertIn(month_name(MONTH), text)
        # Spent, remaining, a bar, the today tick, and the status in words.
        self.assertIn("₱4,600.00 <span class=\"muted\">of ₱5,000.00", text)
        self.assertIn("Close to the limit, ₱400.00 left", text)
        self.assertIn("Over the limit by ₱150.00", text)
        self.assertIn('class="bar-fill"', text)
        self.assertIn('class="today"', text)
        self.assertIn("₱6,250.00 spent of ₱6,500.00 across 2 budget(s). 1 over the limit.", text)
        self.assertEqual([b.label for b in app.main.button if b.proto.type == "primary"], ["Set a budget"])
        self.assertNotRegex(text, EMOJI)

    def test_set_edit_and_delete_budgets_in_dialogs(self):
        app = self.open("budget-edit", "pages/3_Budgets.py")
        self.button(app, "Set a budget").click()
        app.run()
        app.selectbox(key="set_budget_category").select("Transportation")
        app.number_input(key="set_budget_amount").set_value(2000)
        self.button(app, "Save budget").click()
        app.run()
        self.assertFalse(app.exception, app.exception)
        self.assertEqual(app.success[0].value,
                         f"Budget saved: ₱2,000.00 for Transportation in {month_name(MONTH)}.")
        self.assertIn("Within the limit, ₱2,000.00 left", self.page_html(app))

        self.client.auth.sign_in_with_password({"email": email("budget-edit"), "password": PASSWORD})
        budgets = {b["category"]: b for b in get_budget_status(self.client, self.ids["budget-edit"], MONTH)}
        self.client.auth.sign_out({"scope": "local"})
        food = budgets["Food and groceries"]["id"]
        app.button(key=f"edit_{food}").click()
        app.run()
        app.number_input(key=f"edit_budget_{food}_amount").set_value(6000)
        self.button(app, "Save changes").click()
        app.run()
        self.assertEqual(app.success[0].value, "Budget updated: ₱6,000.00 for Food and groceries.")

        fun = budgets["Entertainment"]["id"]
        app.button(key=f"delete_{fun}").click()
        app.run()
        self.assertIn("Your transactions are not affected.", [c.value for c in app.caption])
        next(b for b in app.button if b.label == "Delete" and b.proto.type == "primary").click()
        app.run()
        self.assertEqual(app.success[0].value, "Budget deleted: Entertainment.")
        self.assertNotIn("Entertainment", self.page_html(app))

    def test_empty_pages(self):
        app = self.open("empty", "pages/3_Budgets.py")
        self.assertIn(f"No budgets for {month_name(MONTH)}", self.page_html(app))
        self.assertEqual([b.label for b in app.main.button], ["Set a budget", "Set a budget"])
        app.switch_page("pages/2_Transactions.py").run()
        self.assertIn("No transactions yet", self.page_html(app))
        self.assertEqual(len(app.dataframe), 0)

    # --- Assistant ------------------------------------------------------------

    def test_assistant_examples_and_quiet_tools(self):
        app = self.open("chat", "pages/4_Assistant.py")
        examples = [b for b in app.main.button if b.key and b.key.startswith("example_")]
        self.assertEqual(len(examples), 4)
        clear = self.button(app, "Clear chat")
        self.assertTrue(clear.disabled)
        self.assertEqual(clear.proto.type, "secondary")

        self.models[:] = [scripted(
            AIMessage("", tool_calls=[call("analyze_spending", {"month": MONTH.strftime("%Y-%m")}, "c1")]),
            AIMessage("No budgets are set."),
        )]
        app.button(key="example_2").click()
        app.run()
        self.assertFalse(app.exception, app.exception)
        self.assertEqual(app.session_state["chat"][0]["content"], "Am I close to any of my budget limits?")
        self.assertEqual(app.main.markdown[-1].value, "No budgets are set.")
        self.assertEqual([b for b in app.main.button if b.key and b.key.startswith("example_")], [])
        tools = app.expander[0]
        self.assertEqual(tools.label, "Tools used (1)")
        self.assertFalse(tools.proto.expanded)
        self.assertFalse(self.button(app, "Clear chat").disabled)


if __name__ == "__main__":
    unittest.main()
