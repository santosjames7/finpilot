"""Tests for the peso amount check (agent/amounts.py and the graph's check step).

Uses the in-repo stand-in Supabase and a scripted model; nothing external.
"""

import sys
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "app"), str(HERE)]
import no_tracing  # noqa: E402,F401  (before any app import: tracing off in tests)

from langchain_core.messages import AIMessage  # noqa: E402
from supabase import create_client  # noqa: E402

from agent.amounts import amounts_in_answer, amounts_in_data, unsupported_amounts  # noqa: E402
from agent.graph import ask_agent, build_agent, history_amounts  # noqa: E402
from fake_supabase import FakeSupabase  # noqa: E402
from services.transactions import add_transaction  # noqa: E402
from test_agent_loop import call, scripted  # noqa: E402

TODAY = date(2026, 12, 22)
D = Decimal


class ParseTest(unittest.TestCase):
    def test_peso_formats_are_the_same_amount(self):
        for text in ["₱29,000", "₱29000", "29,000.00", "₱ 29,000.00", "PHP 29,000",
                     "Php29000.00", "29000 pesos", "-₱29,000", "₱29,000.00."]:
            self.assertEqual(amounts_in_answer(text), {D("29000.00")}, text)

    def test_other_numbers_are_not_amounts(self):
        text = "7 transactions in 2026, 35.0% of spending, 24.50 % used, on 2026-12-01, up 6.8%."
        self.assertEqual(amounts_in_answer(text), set())

    def test_data_numbers(self):
        data = '{"amount": "29000.00", "share": 35.0, "count": 7, "description": "Paid ₱1,234.50", "ok": true}'
        self.assertEqual(amounts_in_data(data), {D("29000.00"), D("35.00"), D("7.00"), D("1234.50")})
        self.assertEqual(amounts_in_data("not json: 1,500 and 20.5"), {D("1500.00"), D("20.50")})

    def test_unsupported(self):
        sources = ['{"amount": "29000.00", "change": "-500.00"}']
        self.assertEqual(unsupported_amounts("₱30,000 and ₱29,000", sources), [D("30000.00")])
        # Sign is ignored: "down ₱500" matches a change of -500.00.
        self.assertEqual(unsupported_amounts("down ₱500", sources), [])
        self.assertEqual(unsupported_amounts("₱0.00 spent", []), [])
        self.assertEqual(unsupported_amounts("₱75.00", [], known=[D("75.00")]), [])

    def test_history_amounts_leave_out_flagged_ones(self):
        history = [
            {"role": "user", "content": "Salary?"},
            {"role": "assistant", "content": "₱29,000.00 and ₱30,000.00", "unverified": ["30000.00"]},
        ]
        self.assertEqual(history_amounts(history), {D("29000.00")})


class AmountCheckInAgentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = FakeSupabase()
        cls.client = create_client(cls.fake.url, "test-anon-key")
        cls.user_id = cls.client.auth.sign_up({"email": "c@example.test", "password": "p-123456"}).user.id
        add_transaction(cls.client, cls.user_id, date(2026, 12, 1), "Salary", "29000", "income", "Salary")
        add_transaction(cls.client, cls.user_id, date(2026, 12, 5), "Lunch", "450", "expense", "Food and groceries")

    @classmethod
    def tearDownClass(cls):
        cls.fake.stop()

    def lookup(self, *answers):
        """A model that looks up December once, then gives the answers in turn."""
        return scripted(
            AIMessage("", tool_calls=[call(
                "get_transactions", {"start_date": "2026-12-01", "end_date": "2026-12-31"}, "c1")]),
            *[AIMessage(text) for text in answers],
        )

    def ask(self, model, question="What was my largest transaction?", history=None):
        return ask_agent(self.client, self.user_id, question, history, model=model, today=TODAY)

    def test_changed_amount_is_caught_and_corrected(self):
        # The model changes the tool's 29,000 to 30,000; the check sends it back once.
        model = self.lookup("Your largest was your ₱30,000 salary.", "Your largest was your ₱29,000.00 salary.")
        result = self.ask(model)

        self.assertEqual(result["answer"], "Your largest was your ₱29,000.00 salary.")
        self.assertEqual(result["unverified"], [])
        self.assertEqual(len(model.seen), 3)
        correction = model.seen[2][-1]
        self.assertEqual(correction.type, "human")
        self.assertIn("₱30,000.00", correction.content)
        self.assertIn("[Automatic check]", correction.content)

    def test_still_wrong_after_retry_gets_a_note(self):
        model = self.lookup("Your ₱30,000 salary.", "Still ₱30,000.00, sorry.")
        result = self.ask(model)

        self.assertEqual(len(model.seen), 3)  # one retry only
        self.assertTrue(result["answer"].startswith("Still ₱30,000.00, sorry."))
        self.assertIn("Please verify", result["answer"])
        self.assertIn("₱30,000.00", result["answer"].split("Please verify")[1])
        self.assertEqual(result["unverified"], ["30000.00"])

    def test_supported_answer_is_not_retried(self):
        model = self.lookup("Your ₱29,000 salary on Dec 1; you also spent ₱450.00.")
        result = self.ask(model)
        self.assertEqual(len(model.seen), 2)
        self.assertNotIn("Please verify", result["answer"])

    def test_net_from_get_transactions_needs_no_retry(self):
        # get_transactions returns the net itself, so quoting it is supported.
        model = self.lookup("Your net cash flow for December is ₱28,550.00.")
        result = self.ask(model, question="What's my net cash flow this month?")
        self.assertEqual(len(model.seen), 2)
        self.assertEqual(result["unverified"], [])

    def test_amount_from_the_question_is_allowed(self):
        model = scripted(AIMessage("Cutting ₱1,234.50 a month adds up over a year."))
        result = self.ask(model, question="Is it worth cutting 1,234.50 a month?")
        self.assertEqual(len(model.seen), 1)
        self.assertEqual(result["unverified"], [])

    def test_follow_up_may_repeat_an_earlier_checked_amount(self):
        history = [
            {"role": "user", "content": "What was my salary?"},
            {"role": "assistant", "content": "₱29,000.00 on December 1."},
        ]
        model = scripted(AIMessage("Yes, the ₱29,000.00 was your only income this month."))
        result = self.ask(model, question="Was that my only income?", history=history)
        self.assertEqual(len(model.seen), 1)
        self.assertEqual(result["unverified"], [])

    def test_follow_up_cannot_repeat_a_flagged_amount(self):
        history = [
            {"role": "user", "content": "What was my salary?"},
            {"role": "assistant", "content": "₱30,000.00.\n\n⚠️ Please verify: I could not match ₱30,000.00 "
                                             "to your records.", "unverified": ["30000.00"]},
        ]
        model = scripted(
            AIMessage("It was ₱30,000.00."),
            AIMessage("", tool_calls=[call("get_transactions", {"type": "income"}, "c1")]),
            AIMessage("It was ₱29,000.00."),
        )
        result = self.ask(model, question="Say the salary again?", history=history)
        self.assertEqual(result["answer"], "It was ₱29,000.00.")
        self.assertEqual(result["unverified"], [])

    def test_no_check_without_tools(self):
        # A plain chat (no client) has no data to check against.
        model = scripted(AIMessage("A budget of ₱5,000 is a common start."))
        messages = build_agent(model=model, today=TODAY).invoke({"messages": [("user", "Hi")]})["messages"]
        self.assertEqual(len(model.seen), 1)
        self.assertEqual(messages[-1].content, "A budget of ₱5,000 is a common start.")


if __name__ == "__main__":
    unittest.main()
