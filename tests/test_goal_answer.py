"""Tests for goal answers: the Python fallback summary, the goal card, the 0% rate
wording and the one-time retry on an unreadable LLM reply.

No real LLM is called: a scripted stand-in model replies with fixed messages.
Figures are worked out by hand in the comments.
"""

import json
import os
import sys
import unittest
from datetime import date
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import httpx2  # noqa: E402  (the HTTP library the openai client uses here)
import openai  # noqa: E402
import streamlit as st  # noqa: E402
from langchain_core.messages import AIMessage  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402
from supabase import create_client  # noqa: E402

from agent import graph  # noqa: E402
from agent.goal_answer import NO_DATA, NOT_REACHED, goal_card, goal_summary  # noqa: E402
from agent.graph import ask_agent, build_agent, is_unreadable_reply  # noqa: E402
from agent.tools import GoalInput  # noqa: E402
from fake_supabase import FakeSupabase  # noqa: E402
from services.transactions import add_transaction  # noqa: E402
from test_agent_loop import ScriptedModel, call, scripted  # noqa: E402

TODAY = date(2026, 12, 23)
S2 = {"goal_type": "savings", "target_amount": 3000000, "target_years": 5}


def s2_model(*answers) -> ScriptedModel:
    return scripted(AIMessage("", tool_calls=[call("plan_goal", S2, "g1")]), *map(AIMessage, answers))


def tool_result(model: ScriptedModel) -> dict:
    """The plan_goal result the model was given (the last tool message it saw)."""
    tool = [m for m in model.seen[-1] if m.type == "tool"][-1]
    return json.loads(tool.content)


class GoalAnswerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = FakeSupabase()
        cls.client = create_client(cls.fake.url, "test-anon-key")
        cls.user_id = cls.client.auth.sign_up({"email": "goals@example.test", "password": "test-pass-123"}).user.id
        # November is the only complete month: 45,000 in, 2,200 + 1,500 + 800 + 600 = 5,100 out, net 39,900.
        add_transaction(cls.client, cls.user_id, date(2026, 11, 1), "Pay", "45000", "income", "Salary")
        for amount, category in [("2200", "Food and groceries"), ("1500", "Utilities"), ("800", "Entertainment"),
                                 ("600", "Other")]:
            add_transaction(cls.client, cls.user_id, date(2026, 11, 5), "", amount, "expense", category)
        cls.empty_client = create_client(cls.fake.url, "test-anon-key")
        cls.empty_id = cls.empty_client.auth.sign_up(
            {"email": "nogoal@example.test", "password": "test-pass-123"}).user.id

    @classmethod
    def tearDownClass(cls):
        cls.fake.stop()

    def ask(self, model, question="How much should I save per month to have 3 million in 5 years?", empty=False):
        client, user_id = (self.empty_client, self.empty_id) if empty else (self.client, self.user_id)
        return ask_agent(client, user_id, question, model=model, today=TODAY)

    # --- 1. The wrong amount is never shown ----------------------------------------

    def test_s2_with_60100_is_replaced_by_the_python_summary(self):
        # 3,000,000 / 60 = 50,000 a month; net 39,900: short by 10,100. The model adds them
        # itself (60,100), is told so, and says it again: its text is not shown.
        wrong = "You need ₱50,000 a month, short by ₱10,100, so save ₱60,100 a month."
        model = s2_model(wrong, wrong)
        result = self.ask(model)
        self.assertEqual(result["unverified"], ["60100.00"])
        self.assertNotIn("60,100", result["answer"])
        self.assertNotIn("60100", result["answer"])
        self.assertNotIn("Please verify", result["answer"])
        for line in ["- Monthly saving needed by November 2031: ₱50,000.00", "- Short by ₱10,100.00 each month",
                     "- Average monthly net: ₱39,900.00, from 1 complete month(s) (November 2026 to November 2026)",
                     "- Time at the current pace: 6 years and 4 months (March 2033)",  # 3,000,000 / 39,900 -> 76
                     "- Amount by November 2031: ₱2,394,000.00",  # 39,900 x 60
                     "- Assumption: No interest or investment return is assumed, because no rate was given.",
                     "These are estimates from your own records, not professional financial advice."]:
            self.assertIn(line, result["answer"])
        # The summary itself passes the number check.
        from agent.amounts import unsupported_amounts
        self.assertEqual(unsupported_amounts(result["answer"], [json.dumps(tool_result(model))]), [])

    def test_fixed_after_the_retry_keeps_the_model_text(self):
        result = self.ask(s2_model("Save ₱60,100 a month.", "Save ₱50,000 a month; you are ₱10,100 short."))
        self.assertEqual(result["answer"], "Save ₱50,000 a month; you are ₱10,100 short.")
        self.assertEqual(result["unverified"], [])

    def test_answers_without_plan_goal_keep_the_verify_note(self):
        model = scripted(AIMessage("", tool_calls=[call("analyze_spending", {"month": "2026-11"}, "a1")]),
                         AIMessage("You spent ₱99,999.00."), AIMessage("You spent ₱99,999.00."))
        result = self.ask(model, "What did I spend last month?")
        self.assertIn("You spent ₱99,999.00.", result["answer"])
        self.assertIn("⚠️ Please verify", result["answer"])
        self.assertIsNone(result["goal_card"])

    # --- 2. The goal card ------------------------------------------------------------

    def test_card_for_a_short_savings_goal(self):
        result = self.ask(s2_model("You need ₱50,000 a month and are ₱10,100 short."))
        self.assertEqual(result["goal_card"], {
            "Monthly amount needed": ["₱50,000.00", ""],
            "Average monthly net": ["₱39,900.00", ""],
            "On track or short": ["Short by ₱10,100.00 each month", "bad"],
            "Time at the current pace": ["6 years and 4 months", ""],
        })

    def test_card_with_no_data_yet(self):
        # P5: ₱1,200,000 in 36 months = ₱33,333.33 -> ₱33,334; no complete month, so no pace.
        model = scripted(AIMessage("", tool_calls=[call("plan_goal", {"goal_type": "purchase", "price": "1.2M",
                                                                      "target_years": 3}, "g1")]),
                         AIMessage("Save ₱33,334 a month."))
        card = self.ask(model, "I want a ₱1.2M car in 3 years.", empty=True)["goal_card"]
        self.assertEqual(card, {"Monthly amount needed": ["₱33,334.00", ""],
                                "Average monthly net": [NO_DATA, ""],
                                "On track or short": [NO_DATA, ""],
                                "Time at the current pace": [NO_DATA, ""]})

    def test_card_for_a_0_percent_loan(self):
        # P6: ₱600,000, 10% down (₱60,000, already saved), ₱540,000 at 0% for 24 months = ₱22,500;
        # 39,900 - 22,500 = ₱17,400 left.
        args = {"goal_type": "purchase", "price": 600000, "current_savings": 60000, "down_payment_percent": 10,
                "yearly_loan_rate": 0, "loan_term_months": 24}
        model = scripted(AIMessage("", tool_calls=[call("plan_goal", args, "g1")]),
                         AIMessage("₱22,500.00 a month, ₱17,400.00 left."))
        card = self.ask(model, "Motorcycle on a 0% promo?")["goal_card"]
        self.assertEqual(card["Monthly amount needed"], ["₱22,500.00 loan payment", ""])
        self.assertEqual(card["On track or short"], ["Payment fits, ₱17,400.00 left each month", "good"])
        self.assertEqual(card["Time at the current pace"], ["Already reached", ""])

    def test_card_states(self):
        base = {"goal_type": "savings", "target_amount": "100000.00", "monthly_saving_needed": "8334.00",
                "pace": {"months_used": 3, "average_monthly_net": "26300.00", "from_month": "September 2026",
                         "to_month": "November 2026"}}
        on_track = goal_card({**base, "status": "on_track", "spare_each_month": "17966.00",
                              "at_current_pace": {"months_to_reach": 4, "time_to_reach": "4 months"}})
        self.assertEqual(on_track["On track or short"], ["On track, ₱17,966.00 to spare each month", "good"])
        negative = goal_card({**base, "status": "short", "short_by_each_month": "10834.00",
                              "pace": {**base["pace"], "average_monthly_net": "-2500.00"},
                              "at_current_pace": {"months_to_reach": None, "time_to_reach": None}})
        self.assertEqual(negative["Average monthly net"], ["-₱2,500.00", "bad"])
        self.assertEqual(negative["Time at the current pace"], [NOT_REACHED, "bad"])
        given = goal_card({**base, "at_monthly_saving": {"months_to_reach": 200, "time_to_reach": "16 years and 8 months"}})
        self.assertEqual(given["Time at the monthly saving given"], ["16 years and 8 months", ""])
        self.assertEqual(goal_card({k: v for k, v in base.items() if k != "monthly_saving_needed"})
                         ["Monthly amount needed"], ["No deadline given", ""])

    def test_summary_asks_for_at_most_two_details(self):
        result = {"goal_type": "purchase", "price": "1000000.00", "saving_for": "the full price",
                  "amount_to_save": "1000000.00", "pace": {"months_used": 0},
                  "at_current_pace": {"months_to_reach": None}, "assumptions": [],
                  "missing_details": ["a", "b", "c"]}
        text = goal_summary([result])
        self.assertIn("tell me a and b.", text)
        self.assertNotIn(" c", text.split("tell me")[1])
        self.assertIn("not enough data yet", text)

    # --- 3. 0% is a given rate ---------------------------------------------------------

    def test_rate_description_treats_0_percent_as_given(self):
        text = GoalInput.model_json_schema()["properties"]["yearly_loan_rate"]["description"]
        for part in ['"0%"', '"interest-free"', "mean a rate of 0", "pass 0", "not a missing one"]:
            self.assertIn(part, text)


# --- 4. One retry for an unreadable reply ----------------------------------------------


class FailingModel(ScriptedModel):
    """Raises the given errors first, then replies as scripted."""

    errors: list = []
    calls: int = 0

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)


def failing(errors, *replies) -> FailingModel:
    return FailingModel(messages=iter(replies), seen=[], errors=list(errors), calls=0)


def unreadable() -> Exception:
    return json.JSONDecodeError("Extra data", '{"id": 1}\n{"id": 2}', 10)


def status_error(cls, code: int) -> Exception:
    response = httpx2.Response(code, request=httpx2.Request("POST", "http://127.0.0.1:9/v1/chat/completions"))
    return cls("refused", response=response, body=None)


class RetryTest(unittest.TestCase):
    def run_agent(self, model):
        return build_agent(model=model, today=TODAY).invoke({"messages": [("user", "hi")]})

    def test_unreadable_reply_is_retried_once(self):
        model = failing([unreadable()], AIMessage("Hello."))
        self.assertEqual(self.run_agent(model)["messages"][-1].content, "Hello.")
        self.assertEqual(model.calls, 2)

    def test_second_unreadable_reply_is_not_retried_again(self):
        model = failing([unreadable(), unreadable()], AIMessage("Hello."))
        with self.assertRaises(json.JSONDecodeError):
            self.run_agent(model)
        self.assertEqual(model.calls, 2)

    def test_login_key_and_quota_errors_are_not_retried(self):
        for error in [status_error(openai.AuthenticationError, 401), status_error(openai.PermissionDeniedError, 403),
                      status_error(openai.RateLimitError, 429)]:
            model = failing([error], AIMessage("Hello."))
            with self.assertRaises(type(error)):
                self.run_agent(model)
            self.assertEqual(model.calls, 1, type(error).__name__)

    def test_other_errors_are_not_retried(self):
        model = failing([RuntimeError("boom")], AIMessage("Hello."))
        with self.assertRaises(RuntimeError):
            self.run_agent(model)
        self.assertEqual(model.calls, 1)

    def test_unreadable_wrapped_in_another_error_counts(self):
        try:
            try:
                raise unreadable()
            except ValueError as inner:
                raise RuntimeError("During task with name 'agent'") from inner
        except RuntimeError as outer:
            self.assertTrue(is_unreadable_reply(outer))
        self.assertFalse(is_unreadable_reply(status_error(openai.AuthenticationError, 401)))

    def test_tool_limit_still_applies_after_a_retry(self):
        fake = FakeSupabase()
        try:
            client = create_client(fake.url, "test-anon-key")
            user_id = client.auth.sign_up({"email": "retry@example.test", "password": "test-pass-123"}).user.id
            calls = [call("analyze_spending", {"month": "2026-12"}, f"c{i}") for i in range(12)]
            model = failing([unreadable()], AIMessage("", tool_calls=calls), AIMessage("Done."))
            result = ask_agent(client, user_id, "Spend?", model=model, today=TODAY)
            self.assertEqual(sum(not t["failed"] for t in result["tools"]), graph.MAX_TOOL_CALLS)
            self.assertEqual(result["answer"], "Done.")
        finally:
            fake.stop()


# --- The card on the Assistant page ------------------------------------------------------


class GoalCardPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = FakeSupabase()
        os.environ["SUPABASE_URL"] = cls.fake.url
        os.environ["SUPABASE_ANON_KEY"] = "test-anon-key"
        st.cache_resource.clear()
        create_client(cls.fake.url, "test-anon-key").auth.sign_up(
            {"email": "card@example.test", "password": "test-pass-123"})
        cls.models = []
        cls.real_get_chat_model = graph.get_chat_model
        graph.get_chat_model = lambda: cls.models.pop(0)

    @classmethod
    def tearDownClass(cls):
        graph.get_chat_model = cls.real_get_chat_model
        st.cache_resource.clear()
        cls.fake.stop()

    def cards(self, app) -> list[str]:
        return [m.value for m in app.main.markdown if 'class="goal-card"' in m.value]

    def test_card_is_shown_and_kept_when_messages_are_drawn_again(self):
        app = AppTest.from_file(str(APP / "Home.py"), default_timeout=30).run()
        app.text_input(key="login_email").input("card@example.test")
        app.text_input(key="login_password").input("test-pass-123")
        next(b for b in app.button if b.label == "Log in").click()
        app.run()
        app.switch_page("pages/4_Assistant.py").run()
        args = {"goal_type": "purchase", "price": "1.2M", "target_years": 3}
        self.models[:] = [scripted(AIMessage("", tool_calls=[call("plan_goal", args, "g1")]),
                                   AIMessage("Save ₱33,334 a month.")),
                          scripted(AIMessage("Hello."))]
        app.chat_input[0].set_value("I want a ₱1.2M car in 3 years.").run()
        self.assertFalse(app.exception, app.exception)
        [card] = self.cards(app)
        for text in ["Goal estimate", "Monthly amount needed", "₱33,334.00", "Average monthly net",
                     NO_DATA, "Time at the current pace",
                     "Estimates from your own records, not professional financial advice."]:
            self.assertIn(text, card)
        app.chat_input[0].set_value("Thanks").run()  # the first answer is drawn again
        self.assertEqual(self.cards(app), [card])
        self.assertIsNone(app.session_state["chat"][-1]["goal_card"])


if __name__ == "__main__":
    unittest.main()
