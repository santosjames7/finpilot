"""Tests for the agent's tool-calling loop, using a scripted stand-in model.

No real LLM is called: the stand-in model replies with a fixed list of
messages, so these tests check the graph's wiring, not the model's choices.
"""

import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import no_tracing  # noqa: E402,F401  (before any app import: tracing off in tests)

from langchain_core.language_models.fake_chat_models import (  # noqa: E402
    GenericFakeChatModel,
)
from langchain_core.messages import AIMessage, ToolMessage  # noqa: E402
from langgraph.errors import GraphRecursionError  # noqa: E402
from supabase import create_client  # noqa: E402

from agent.graph import TOOL_LIMIT_ANSWER, build_agent  # noqa: E402
from fake_supabase import FakeSupabase  # noqa: E402
from services.budgets import set_budget  # noqa: E402
from services.transactions import add_transaction  # noqa: E402

TODAY = date(2026, 12, 21)


class ScriptedModel(GenericFakeChatModel):
    """Replies with the given messages in order and records what it was sent."""

    seen: list = []
    bound_tools: list = []

    def bind_tools(self, tools, **kwargs):
        self.bound_tools = [tool.name for tool in tools]
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.seen.append(list(messages))
        return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)


def call(name: str, args: dict, call_id: str) -> dict:
    return {"name": name, "args": args, "id": call_id, "type": "tool_call"}


def scripted(*replies) -> ScriptedModel:
    return ScriptedModel(messages=iter(replies), seen=[])


class AgentLoopTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = FakeSupabase()
        cls.client = create_client(cls.fake.url, "test-anon-key")
        cls.user_id = cls.client.auth.sign_up(
            {"email": "alice@example.test", "password": "test-pass-123"}
        ).user.id
        for day, amount, category in [
            (date(2026, 11, 3), "8000", "Food and groceries"),
            (date(2026, 12, 3), "9500", "Food and groceries"),
        ]:
            add_transaction(cls.client, cls.user_id, day, "", amount, "expense", category)
        set_budget(cls.client, cls.user_id, TODAY, "Food and groceries", "9000")

    @classmethod
    def tearDownClass(cls):
        cls.fake.stop()

    def run_agent(self, model, question="Am I over budget, and how does it compare?"):
        agent = build_agent(self.client, self.user_id, model=model, today=TODAY)
        return agent.invoke({"messages": [("user", question)]})["messages"]

    def test_two_tools_in_sequence_then_answer(self):
        model = scripted(
            AIMessage("", tool_calls=[call("get_budget_status", {"month": "2026-12"}, "c1")]),
            AIMessage("", tool_calls=[call(
                "compare_monthly_spending", {"month_a": "2026-11", "month_b": "2026-12"}, "c2"
            )]),
            AIMessage("Food is over budget by ₱500.00, up ₱1,500.00 on November."),
        )
        messages = self.run_agent(model)

        self.assertEqual(len(model.bound_tools), 6)
        self.assertEqual(
            [type(m).__name__ for m in messages],
            ["HumanMessage", "AIMessage", "ToolMessage", "AIMessage", "ToolMessage", "AIMessage"],
        )
        budget, comparison = [m for m in messages if isinstance(m, ToolMessage)]
        self.assertIn('"status": "over"', budget.content)
        self.assertIn('"remaining": "-500.00"', budget.content)
        self.assertIn('"change": "1500.00"', comparison.content)
        self.assertEqual(messages[-1].content, "Food is over budget by ₱500.00, up ₱1,500.00 on November.")

        # The model saw the instructions first and each tool result before answering.
        third_call = model.seen[2]
        self.assertEqual(third_call[0].type, "system")
        self.assertIn("Today is 2026-12-21", third_call[0].content)
        self.assertIn('"this month" is 2026-12', third_call[0].content.lower())
        self.assertEqual(sum(isinstance(m, ToolMessage) for m in third_call), 2)

    def test_parallel_tool_calls(self):
        model = scripted(
            AIMessage("", tool_calls=[
                call("analyze_spending", {"month": "2026-12"}, "a"),
                call("analyze_spending", {"month": "2026-11"}, "b"),
            ]),
            AIMessage("Done."),
        )
        messages = self.run_agent(model)
        results = [m for m in messages if isinstance(m, ToolMessage)]
        self.assertEqual([m.tool_call_id for m in results], ["a", "b"])
        self.assertIn('"total_expenses": "9500.00"', results[0].content)
        self.assertIn('"total_expenses": "8000.00"', results[1].content)

    def test_answer_without_tools(self):
        messages = self.run_agent(scripted(AIMessage("Hello!")), question="Hi")
        self.assertEqual([m.type for m in messages], ["human", "ai"])

    def test_bad_tool_input_goes_back_to_model(self):
        model = scripted(
            AIMessage("", tool_calls=[call("analyze_spending", {"month": "December"}, "x")]),
            AIMessage("Which month do you mean?"),
        )
        messages = self.run_agent(model)
        self.assertIn("error", messages[2].content.lower())
        self.assertEqual(messages[-1].content, "Which month do you mean?")

    def test_failing_tool_goes_back_to_model(self):
        broken = create_client("http://127.0.0.1:1", "test-anon-key")
        agent = build_agent(
            broken,
            self.user_id,
            model=scripted(
                AIMessage("", tool_calls=[call("get_budget_status", {"month": "2026-12"}, "y")]),
                AIMessage("I could not reach your data right now."),
            ),
            today=TODAY,
        )
        messages = agent.invoke({"messages": [("user", "Budgets?")]})["messages"]
        self.assertEqual(messages[2].status, "error")
        self.assertEqual(messages[-1].content, "I could not reach your data right now.")

    def test_runaway_tool_loop_is_stopped(self):
        # The tool-call cap ends it with a message (tests/test_limits.py) ...
        endless = (
            AIMessage("", tool_calls=[call("analyze_spending", {"month": "2026-12"}, f"r{i}")])
            for i in range(100)
        )
        messages = self.run_agent(ScriptedModel(messages=endless, seen=[]))
        self.assertEqual(messages[-1].content, TOOL_LIMIT_ANSWER)

    def test_recursion_limit_is_a_backstop(self):
        # ... and the step limit still stops a loop that makes no tool calls.
        endless = (AIMessage(f"₱{i},123.45 maybe") for i in range(100))
        agent = build_agent(self.client, self.user_id, model=ScriptedModel(messages=endless, seen=[]),
                            today=TODAY)
        with self.assertRaises(GraphRecursionError):
            agent.invoke({"messages": [("user", "Hi")]}, {"recursion_limit": 3})

    def test_unknown_tool_name_is_reported(self):
        model = scripted(
            AIMessage("", tool_calls=[call("transfer_money", {"amount": 1}, "z")]),
            AIMessage("I can't do that."),
        )
        messages = self.run_agent(model)
        self.assertEqual(messages[2].status, "error")

    def test_client_and_user_must_come_together(self):
        with self.assertRaises(ValueError):
            build_agent(self.client, None, model=scripted(AIMessage("x")))
        with self.assertRaises(ValueError):
            build_agent(None, self.user_id, model=scripted(AIMessage("x")))


if __name__ == "__main__":
    unittest.main()
