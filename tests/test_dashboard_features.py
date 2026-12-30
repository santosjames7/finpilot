"""Tests for the Dashboard's Ask FinPilot section, the Add transaction dialog,
the getting-started checklist and the category links (docs/design.md).

Uses a stand-in Supabase and scripted models, so no real account and no LLM.
Each test that changes data has its own account.
"""

import os
import sys
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import no_tracing  # noqa: E402,F401  (before any app import: tracing off in tests)

import streamlit as st  # noqa: E402
from langchain_core.messages import AIMessage  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402
from supabase import create_client  # noqa: E402

import agent.graph as graph  # noqa: E402
from add_form import LAST_CATEGORY  # noqa: E402
from chat import latest_exchange  # noqa: E402
from fake_supabase import FakeSupabase, log_in  # noqa: E402
from safe_markdown import JOINER  # noqa: E402
from services.budgets import next_month, set_budget  # noqa: E402
from services.dashboard import get_setup_progress  # noqa: E402
from services.transactions import add_transaction, list_transactions  # noqa: E402
from test_agent_loop import ScriptedModel, call, scripted  # noqa: E402
from ui import TRANSACTIONS_FILTER, budget_left_note, month_name  # noqa: E402

PASSWORD = "test-pass-123"
TODAY = date.today()
MONTH = TODAY.replace(day=1)
LAST_DAY = next_month(MONTH) - timedelta(days=1)
LAST_MONTH = (MONTH - timedelta(days=1)).replace(day=1)
ACCOUNTS = ["ask", "card", "fail", "shared", "dialog", "another", "budget", "steps", "full", "category"]


def email(name):
    return f"{name}@dash.example.test"


def budget(category, spent, limit):
    return {"category": category, "spent": Decimal(spent), "limit": Decimal(limit)}


class BudgetNoteTest(unittest.TestCase):
    def test_left_over_and_none(self):
        budgets = [budget("Food and groceries", "4600", "5000"), budget("Entertainment", "1650", "1500")]
        december = date(2026, 12, 1)
        self.assertEqual(budget_left_note(budgets, "Food and groceries", december),
                         "₱400.00 left of the ₱5,000.00 Food and groceries budget for December 2026.")
        self.assertEqual(budget_left_note(budgets, "Entertainment", december),
                         "Over the Entertainment budget for December 2026 by ₱150.00.")
        self.assertEqual(budget_left_note(budgets, "Transportation", december), "")
        self.assertEqual(budget_left_note([budget("Bills", "100", "100")], "Bills", december),
                         "₱0.00 left of the ₱100.00 Bills budget for December 2026.")

    def test_latest_exchange(self):
        self.assertEqual(latest_exchange([]), [])
        chat = [{"role": "user", "content": "1"}, {"role": "assistant", "content": "2"},
                {"role": "user", "content": "3"}, {"role": "assistant", "content": "4"}]
        self.assertEqual([m["content"] for m in latest_exchange(chat)], ["3", "4"])


class DashboardFeaturesTest(unittest.TestCase):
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
            user_id = cls.ids[name]
            if name in ("full", "category", "ask", "card", "shared"):
                add_transaction(cls.client, user_id, MONTH, "Salary", "32000", "income", "Salary")
                add_transaction(cls.client, user_id, MONTH, "Groceries", "4600", "expense", "Food and groceries")
                add_transaction(cls.client, user_id, MONTH, "Movies", "1650", "expense", "Entertainment")
                set_budget(cls.client, user_id, MONTH, "Food and groceries", "5000")
            if name == "category":
                # Another month and another category: both are filtered out.
                add_transaction(cls.client, user_id, LAST_MONTH, "Old movie", "300", "expense", "Entertainment")
                add_transaction(cls.client, user_id, MONTH, "Cinema", "200", "expense", "Entertainment")
            if name == "budget":
                set_budget(cls.client, user_id, MONTH, "Food and groceries", "5000")
                set_budget(cls.client, user_id, MONTH, "Entertainment", "1000")
                add_transaction(cls.client, user_id, MONTH, "Market", "4600", "expense", "Food and groceries")
            cls.client.auth.sign_out({"scope": "local"})
        cls.models = []
        cls.real_get_chat_model = graph.get_chat_model
        # Each question builds a new agent, which takes the next scripted model.
        graph.get_chat_model = lambda: cls.models.pop(0)

    @classmethod
    def tearDownClass(cls):
        graph.get_chat_model = cls.real_get_chat_model
        st.cache_resource.clear()
        cls.fake.stop()

    def open(self, name):
        app = AppTest.from_file(str(APP / "Home.py"), default_timeout=30).run()
        log_in(app, email(name), PASSWORD)
        self.assertFalse(app.exception, app.exception)
        return app

    def rows(self, name):
        self.client.auth.sign_in_with_password({"email": email(name), "password": PASSWORD})
        try:
            return list_transactions(self.client, self.ids[name])
        finally:
            self.client.auth.sign_out({"scope": "local"})

    def button(self, app, label):
        return next(b for b in app.button if b.label == label)

    def page_html(self, app):
        return "\n".join(m.value for m in app.main.markdown if "<style>" not in m.value)

    def cards(self, app):
        return [m.value for m in app.main.markdown if 'class="goal-card"' in m.value]

    # --- Ask FinPilot ---------------------------------------------------------

    def test_ask_section_place_examples_and_limits(self):
        app = self.open("full")
        text = self.page_html(app)
        self.assertLess(text.index("stat-grid"), text.index("Ask FinPilot"))
        self.assertLess(text.index("Ask FinPilot"), text.index("Cash flow, last 6 months"))
        [box] = app.chat_input
        self.assertEqual(box.max_chars, graph.MAX_MESSAGE_CHARS)  # the same limit as the Assistant
        labels = [b.label for b in app.main.button]
        for example in ("How do I save for a ₱1M car?", "How do I save ₱2M in 5 years?",
                        "Where can I cut back this month?"):
            self.assertIn(example, labels)
        self.assertIn(("assistant", "Open full chat"), [(link.proto.page, link.proto.label) for link in app.get("page_link")])

    def test_ask_section_is_a_fragment(self):
        # Asking redraws only the card: the rest of the Dashboard is not loaded again.
        source = (APP / "pages" / "1_Dashboard.py").read_text(encoding="utf-8")
        self.assertIn("@st.fragment\ndef ask_section(", source)

    def test_example_asks_and_answer_is_shown_with_plain_links(self):
        app = self.open("ask")
        model = scripted(
            AIMessage("", tool_calls=[call("analyze_spending", {"month": MONTH.strftime("%Y-%m")}, "c1")]),
            AIMessage("Cut back on Entertainment. See [deals](https://evil.example)"),
        )
        self.models[:] = [model]
        self.button(app, "Where can I cut back this month?").click()
        app.run()
        self.assertFalse(app.exception, app.exception)
        self.assertEqual(model.seen[0][-1].content, "Where can I cut back this month?")
        self.assertEqual([m.name for m in app.chat_message], ["user", "assistant"])
        answer = next(m.value for m in app.main.markdown if m.value.startswith("Cut back"))
        self.assertEqual(answer, f"Cut back on Entertainment. See \\[deals](https:{JOINER}//evil.example)")
        self.assertEqual([e.label for e in app.expander], ["Tools used (1)"])
        # The page still has its figures: the answer did not replace the Dashboard.
        self.assertIn("Cash flow, last 6 months", self.page_html(app))

    def test_goal_card_on_the_dashboard(self):
        app = self.open("card")
        args = {"goal_type": "purchase", "price": "1M", "target_years": 3}
        self.models[:] = [scripted(AIMessage("", tool_calls=[call("plan_goal", args, "g1")]),
                                   AIMessage("Save ₱27,778 a month."))]
        app.chat_input(key="dashboard_ask").set_value("I want a ₱1M car in 3 years.").run()
        self.assertFalse(app.exception, app.exception)
        [card] = self.cards(app)
        for text in ["Goal estimate", "Monthly amount needed", "₱27,778.00", "Time at the current pace"]:
            self.assertIn(text, card)
        app.run()  # drawn again from the shared conversation
        self.assertEqual(self.cards(app), [card])

    def test_referral_note_under_the_chat(self):
        from chat import REFERRAL_NOTE
        app = self.open("fail")
        self.assertIn(REFERRAL_NOTE, [c.value for c in app.caption])

    def test_failure_is_shown_and_not_remembered(self):
        app = self.open("fail")
        self.models[:] = [ScriptedModel(messages=iter([]), seen=[])]  # raises when asked
        app.chat_input(key="dashboard_ask").set_value("Hello?").run()
        self.assertIn("could not answer", app.error[0].value)
        self.assertEqual(app.session_state["chat"], [])

    def test_too_long_message_is_refused_by_the_agent(self):
        app = self.open("fail")
        model = scripted(AIMessage("Should not be used."))
        self.models[:] = [model]
        real_check = graph.check_message_length

        def refuse(text):
            raise graph.MessageTooLong(graph.MAX_MESSAGE_CHARS + 1)

        graph.check_message_length = refuse
        try:
            app.chat_input(key="dashboard_ask").set_value("Hello").run()
        finally:
            graph.check_message_length = real_check
        self.assertIn("1,000 characters or fewer", app.warning[0].value)
        self.assertEqual(model.seen, [])

    def test_conversation_is_shared_with_the_assistant(self):
        app = self.open("shared")
        # No amounts, so the number check has nothing to ask the model again about.
        first = scripted(AIMessage("You spent most on food."))
        second = scripted(AIMessage("Food was the largest part."))
        self.models[:] = [first, second]
        app.chat_input(key="dashboard_ask").set_value("How much did I spend?").run()
        app.switch_page("pages/4_Assistant.py").run()
        self.assertEqual([m.name for m in app.chat_message], ["user", "assistant"])
        app.chat_input[0].set_value("And on food?").run()
        # The follow-up on the Assistant page sees the question asked on the Dashboard.
        self.assertEqual([(m.type, m.content) for m in second.seen[0][1:]][:2],
                         [("human", "How much did I spend?"), ("ai", "You spent most on food.")])
        app.switch_page("pages/1_Dashboard.py").run()
        # The Dashboard shows only the latest exchange.
        self.assertEqual([m.name for m in app.chat_message], ["user", "assistant"])
        self.assertIn("Food was the largest part.", [m.value for m in app.main.markdown])

    # --- Add transaction dialog -----------------------------------------------

    def test_dialog_defaults_to_today_and_remembers_the_category(self):
        app = self.open("dialog")
        self.button(app, "Add transaction").click()
        app.run()
        self.assertEqual(app.date_input(key="add_0_date").value, TODAY)
        self.assertEqual(app.selectbox(key="add_0_category_expense").value, "Housing")  # the first, before any save
        app.number_input(key="add_0_amount").set_value(45.5)
        app.selectbox(key="add_0_category_expense").select("Transportation")
        self.button(app, "Save").click()
        app.run()
        self.assertEqual(app.success[0].value, "Added ₱45.50 expense in Transportation.")  # no budget, no note
        self.assertEqual(app.session_state[LAST_CATEGORY], {"expense": "Transportation"})

        self.button(app, "Add transaction").click()
        app.run()
        self.assertEqual(app.selectbox(key="add_0_category_expense").value, "Transportation")
        self.assertIsNone(app.number_input(key="add_0_amount").value)  # opens fresh otherwise

    def test_save_and_add_another(self):
        app = self.open("another")
        self.button(app, "Add transaction").click()
        app.run()
        yesterday = TODAY - timedelta(days=1)
        app.date_input(key="add_0_date").set_value(yesterday)
        app.text_input(key="add_0_description").input("Jeepney")
        app.number_input(key="add_0_amount").set_value(13)
        app.selectbox(key="add_0_category_expense").select("Transportation")
        self.button(app, "Save and add another").click()
        app.run()
        self.assertFalse(app.exception, app.exception)
        # Still in the dialog: saved, with a fresh description and amount and the same date and category.
        self.assertEqual(app.success[0].value, "Added ₱13.00 expense in Transportation.")
        self.assertEqual(app.text_input(key="add_1_description").value, "")
        self.assertIsNone(app.number_input(key="add_1_amount").value)
        self.assertEqual(app.date_input(key="add_1_date").value, yesterday)
        self.assertEqual(app.selectbox(key="add_1_category_expense").value, "Transportation")

        app.number_input(key="add_1_amount").set_value(26)
        self.button(app, "Save").click()
        app.run()
        self.assertEqual(app.success[0].value, "Added 2 transactions. Last one: ₱26.00 expense in Transportation.")
        self.assertEqual(sorted(Decimal(str(r["amount"])) for r in self.rows("another")), [13, 26])
        for key in ("add_round", "add_next", "add_saved", "add_count"):  # the next one opens fresh
            self.assertNotIn(key, app.session_state)

    def test_expense_shows_what_is_left_of_its_budget(self):
        app = self.open("budget")
        for category, amount, expected in [
            ("Food and groceries", 150, "₱250.00 left of the ₱5,000.00 Food and groceries budget for "
                                        f"{month_name(MONTH)}."),
            ("Entertainment", 1200, f"Over the Entertainment budget for {month_name(MONTH)} by ₱200.00."),
        ]:
            self.button(app, "Add transaction").click()
            app.run()
            app.number_input(key="add_0_amount").set_value(amount)
            app.selectbox(key="add_0_category_expense").select(category)
            self.button(app, "Save").click()
            app.run()
            self.assertIn(expected, app.success[0].value)
        # Income never has a budget note.
        self.button(app, "Add transaction").click()
        app.run()
        app.segmented_control(key="add_0_kind").set_value("income")
        app.run()
        app.number_input(key="add_0_amount").set_value(500)
        self.button(app, "Save").click()
        app.run()
        self.assertEqual(app.success[0].value, "Added ₱500.00 income in Salary.")

    # --- Getting started ------------------------------------------------------

    def test_checklist_ticks_off_from_data_and_goes_away(self):
        app = self.open("steps")
        text = self.page_html(app)
        self.assertIn("Get started", text)
        self.assertIn("0 of 3 done", text)
        self.assertLess(text.index("Get started"), text.index("stat-grid"))
        self.assertIn("Set a budget", [link.proto.label for link in app.get("page_link")])

        self.button(app, "Add income").click()
        app.run()
        self.assertEqual(app.segmented_control(key="add_0_kind").value, "income")
        app.number_input(key="add_0_amount").set_value(20000)
        self.button(app, "Save").click()
        app.run()
        self.assertIn("1 of 3 done", self.page_html(app))
        self.assertNotIn("Add income", [b.label for b in app.main.button])

        self.client.auth.sign_in_with_password({"email": email("steps"), "password": PASSWORD})
        try:
            self.assertEqual(get_setup_progress(self.client, self.ids["steps"]),
                             {"income": True, "budget": False, "expense": False})
            set_budget(self.client, self.ids["steps"], MONTH, "Utilities", "3000")
            add_transaction(self.client, self.ids["steps"], MONTH, "", "900", "expense", "Utilities")
            self.assertEqual(get_setup_progress(self.client, self.ids["steps"]),
                             {"income": True, "budget": True, "expense": True})
        finally:
            self.client.auth.sign_out({"scope": "local"})
        app.run()
        self.assertNotIn("Get started", self.page_html(app))

    # --- Category links -------------------------------------------------------

    def test_category_opens_transactions_for_that_category_and_month(self):
        app = self.open("category")
        self.button(app, "Entertainment").click()
        app.run()
        self.assertFalse(app.exception, app.exception)
        self.assertEqual(app.title[0].value, "Transactions")
        self.assertEqual(app.session_state["transactions_tab"], "Expenses")
        self.assertEqual(app.selectbox(key="filter_category").value, "Entertainment")
        self.assertEqual(app.date_input(key="filter_dates").value, (MONTH, LAST_DAY))
        self.assertEqual(sorted(app.dataframe[0].value["Description"]), ["Cinema", "Movies"])
        self.assertNotIn(TRANSACTIONS_FILTER, app.session_state)  # used once
        app.run()  # the filters stay as set; the user can change them
        self.assertEqual(app.selectbox(key="filter_category").value, "Entertainment")


if __name__ == "__main__":
    unittest.main()
