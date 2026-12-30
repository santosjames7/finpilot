"""Tests for the message length limit and the tool-call cap (agent/graph.py).

Uses the in-repo stand-in Supabase and a scripted model; nothing external.
"""

import sys
import unittest
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "app"), str(HERE)]
import no_tracing  # noqa: E402,F401  (before any app import: tracing off in tests)

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage  # noqa: E402
from supabase import create_client  # noqa: E402

from agent.graph import (  # noqa: E402
    MAX_MESSAGE_CHARS, MAX_TOOL_CALLS, TOOL_LIMIT_ANSWER, TOOL_LIMIT_NOTE, TOOL_NOT_RUN, MessageTooLong,
    ask_agent, build_agent,
)
from fake_supabase import FakeSupabase  # noqa: E402
from services.transactions import add_transaction  # noqa: E402
from test_agent_loop import ScriptedModel, call, scripted  # noqa: E402

TODAY = date(2026, 12, 22)


def spending_calls(count: int, prefix: str) -> list[dict]:
    return [call("analyze_spending", {"month": "2026-12"}, f"{prefix}{i}") for i in range(count)]


class LimitsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = FakeSupabase()
        cls.client = create_client(cls.fake.url, "test-anon-key")
        cls.user_id = cls.client.auth.sign_up({"email": "l@example.test", "password": "p-123456"}).user.id
        add_transaction(cls.client, cls.user_id, date(2026, 12, 5), "Lunch", "450", "expense",
                        "Food and groceries")

    @classmethod
    def tearDownClass(cls):
        cls.fake.stop()

    def ask(self, model, question="Spending?"):
        return ask_agent(self.client, self.user_id, question, model=model, today=TODAY)

    def run_graph(self, model, question="Spending?"):
        agent = build_agent(self.client, self.user_id, model=model, today=TODAY)
        return agent.invoke({"messages": [HumanMessage(question)]})["messages"]

    @staticmethod
    def ran(messages) -> int:
        return sum(isinstance(m, ToolMessage) and m.status != "error" for m in messages)

    # --- message length ---------------------------------------------------------

    def test_message_at_the_limit_is_answered(self):
        model = scripted(AIMessage("Ok."))
        result = self.ask(model, "x" * MAX_MESSAGE_CHARS)
        self.assertEqual(result["answer"], "Ok.")
        self.assertEqual(len(model.seen), 1)

    def test_longer_message_is_refused_without_calling_the_model(self):
        model = scripted(AIMessage("Should not be used."))
        with self.assertRaises(MessageTooLong) as raised:
            self.ask(model, "x" * (MAX_MESSAGE_CHARS + 1))
        self.assertEqual(model.seen, [])
        self.assertIn("1,001 characters", str(raised.exception))
        self.assertIn("1,000 characters or fewer", str(raised.exception))

    def test_graph_refuses_a_long_message_too(self):
        # Also when the graph is used directly, without ask_agent().
        model = scripted(AIMessage("Should not be used."))
        with self.assertRaises(MessageTooLong):
            self.run_graph(model, "x" * (MAX_MESSAGE_CHARS + 1))
        self.assertEqual(model.seen, [])

    # --- tool-call cap ------------------------------------------------------------

    def test_parallel_calls_past_the_limit_are_not_run(self):
        model = scripted(AIMessage("", tool_calls=spending_calls(MAX_TOOL_CALLS + 4, "p")),
                         AIMessage("You spent ₱450.00."))
        messages = self.run_graph(model)
        tool_messages = [m for m in messages if isinstance(m, ToolMessage)]
        self.assertEqual(len(tool_messages), MAX_TOOL_CALLS + 4)  # every call is answered
        self.assertEqual(self.ran(messages), MAX_TOOL_CALLS)
        self.assertEqual([m.content for m in tool_messages[MAX_TOOL_CALLS:]], [TOOL_NOT_RUN] * 4)
        # The closing request offers no tools and says why.
        self.assertEqual(model.seen[1][-1].content, TOOL_LIMIT_NOTE)
        self.assertEqual(messages[-1].content, "You spent ₱450.00.")

    def test_limit_counts_across_steps(self):
        model = scripted(AIMessage("", tool_calls=spending_calls(5, "a")),
                         AIMessage("", tool_calls=spending_calls(5, "b")),
                         AIMessage("You spent ₱450.00."))
        messages = self.run_graph(model)
        self.assertEqual(self.ran(messages), MAX_TOOL_CALLS)
        second_step = [m for m in messages if isinstance(m, ToolMessage) and m.tool_call_id.startswith("b")]
        self.assertEqual([m.status for m in second_step], ["success"] * 3 + ["error"] * 2)

    def test_asking_again_after_the_limit_ends_with_a_clear_message(self):
        endless = (AIMessage("", tool_calls=[call("analyze_spending", {"month": "2026-12"}, f"r{i}")])
                   for i in range(100))
        model = ScriptedModel(messages=endless, seen=[])
        result = self.ask(model)
        self.assertEqual(result["answer"], TOOL_LIMIT_ANSWER)
        self.assertEqual(len(result["tools"]), MAX_TOOL_CALLS + 1)
        self.assertEqual(sum(not t["failed"] for t in result["tools"]), MAX_TOOL_CALLS)
        self.assertTrue(result["tools"][-1]["failed"])

    def test_amount_check_retry_counts_toward_the_limit(self):
        # 8 calls, then an answer with an unsupported amount: the retry gets no tools.
        model = scripted(AIMessage("", tool_calls=spending_calls(MAX_TOOL_CALLS, "c")),
                         AIMessage("You spent ₱999.00."),
                         AIMessage("", tool_calls=spending_calls(1, "d")))
        result = self.ask(model)
        self.assertEqual(sum(not t["failed"] for t in result["tools"]), MAX_TOOL_CALLS)
        self.assertEqual(result["answer"], TOOL_LIMIT_ANSWER)

    def test_under_the_limit_nothing_changes(self):
        model = scripted(AIMessage("", tool_calls=spending_calls(2, "u")), AIMessage("You spent ₱450.00."))
        messages = self.run_graph(model)
        self.assertEqual(self.ran(messages), 2)
        self.assertNotIn(TOOL_LIMIT_NOTE, str(model.seen[1]))


if __name__ == "__main__":
    unittest.main()
