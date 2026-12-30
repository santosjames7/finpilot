"""What the user sees when the assistant fails, and the guardrail event log.

No real LLM: scripted models stand in, and some raise the errors the OpenAI
client raises when the LLM server is down. Supabase is the local fake.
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
import no_tracing  # noqa: E402,F401  (before any app import: tracing off in tests)

import httpx  # noqa: E402
import openai  # noqa: E402
import streamlit as st  # noqa: E402
from langchain_core.messages import AIMessage  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402
from supabase import create_client  # noqa: E402

import agent.graph as graph  # noqa: E402
import events  # noqa: E402
from agent.graph import MAX_MESSAGE_CHARS, MAX_TOOL_CALLS, MessageTooLong, ask_agent  # noqa: E402
from chat import FAILED, UNAVAILABLE, llm_unavailable  # noqa: E402
from fake_supabase import FakeSupabase, log_in  # noqa: E402
from services.transactions import add_transaction  # noqa: E402
from test_agent_loop import ScriptedModel, call, scripted  # noqa: E402

TODAY = date(2026, 12, 21)
PASSWORD = "test-pass-123"
REQUEST = httpx.Request("POST", "http://127.0.0.1:9/v1/chat/completions")
EVENT = re.compile(r"^(guardrail|assistant_error)=\w+ time=\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")


def status_error(cls, code: int):
    return cls("server said no", response=httpx.Response(code, request=REQUEST), body=None)


class RaisingModel(ScriptedModel):
    """A chat model whose every call raises the given error."""

    error: BaseException | None = None

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        raise self.error


def raising(error: BaseException) -> RaisingModel:
    return RaisingModel(messages=iter([]), seen=[], error=error)


class LlmUnavailableTest(unittest.TestCase):
    def test_server_down_errors(self):
        for error in [openai.APIConnectionError(request=REQUEST), openai.APITimeoutError(REQUEST),
                      status_error(openai.InternalServerError, 503), status_error(openai.RateLimitError, 429)]:
            self.assertTrue(llm_unavailable(error), error)

    def test_wrapped_error(self):
        try:
            try:
                raise openai.APIConnectionError(request=REQUEST)
            except openai.APIConnectionError as inner:
                raise RuntimeError("graph step failed") from inner
        except RuntimeError as outer:
            self.assertTrue(llm_unavailable(outer))

    def test_other_errors(self):
        for error in [RuntimeError("bug"), status_error(openai.AuthenticationError, 401),
                      status_error(openai.BadRequestError, 400)]:
            self.assertFalse(llm_unavailable(error), error)


class AssistantErrorPageTest(unittest.TestCase):
    """The Assistant page with the LLM down or failing: a plain message only."""

    @classmethod
    def setUpClass(cls):
        cls.fake = FakeSupabase()
        os.environ["SUPABASE_URL"] = cls.fake.url
        os.environ["SUPABASE_ANON_KEY"] = "test-anon-key"
        st.cache_resource.clear()
        create_client(cls.fake.url, "test-anon-key").auth.sign_up(
            {"email": "errors@example.test", "password": PASSWORD})
        cls.models = []
        cls.real_get_chat_model = graph.get_chat_model
        graph.get_chat_model = lambda: cls.models.pop(0)

    @classmethod
    def tearDownClass(cls):
        graph.get_chat_model = cls.real_get_chat_model
        st.cache_resource.clear()
        cls.fake.stop()

    def ask(self, model, question="How much did I spend this month?"):
        app = AppTest.from_file(str(APP / "Home.py"), default_timeout=30).run()
        log_in(app, "errors@example.test", PASSWORD)
        app.switch_page("pages/4_Assistant.py").run()
        self.models[:] = [model]
        with self.assertLogs("finpilot.events", "WARNING") as logs:
            app.chat_input[0].set_value(question).run()
        self.assertFalse(app.exception, app.exception)
        return app, logs.output

    def shown(self, app) -> str:
        return " ".join([e.value for e in app.error] + [w.value for w in app.warning]
                        + [m.value for m in app.main.markdown])

    def test_llm_unreachable(self):
        app, logs = self.ask(raising(openai.APIConnectionError(request=REQUEST)))
        self.assertEqual([e.value for e in app.error], [UNAVAILABLE])
        for raw in ["Connection error", "127.0.0.1", "APIConnectionError", "Traceback"]:
            self.assertNotIn(raw, self.shown(app))
        self.assertEqual(app.session_state["chat"], [])  # not remembered
        [line] = logs
        self.assertIn("assistant_error=APIConnectionError time=", line)
        self.assertNotIn("Connection error", line)

    def test_llm_server_error(self):
        app, logs = self.ask(raising(status_error(openai.InternalServerError, 502)))
        self.assertEqual([e.value for e in app.error], [UNAVAILABLE])
        self.assertNotIn("server said no", self.shown(app))
        self.assertIn("assistant_error=InternalServerError", logs[0])

    def test_other_failure_shows_no_raw_text(self):
        app, logs = self.ask(raising(RuntimeError("detail with ₱29,000.00 and https://example.test")))
        self.assertEqual([e.value for e in app.error], [FAILED])
        self.assertNotIn("29,000", self.shown(app))
        self.assertNotIn("29,000", logs[0])
        self.assertIn("assistant_error=RuntimeError", logs[0])

    def test_link_in_answer_logs_the_guardrail(self):
        app, logs = self.ask(scripted(AIMessage("See [your bank](https://evil.example/login).")),
                             question="Where do I log in?")
        self.assertIn("guardrail=link_neutralized", logs[0])
        self.assertNotIn("evil.example", " ".join(logs))


class GuardrailEventTest(unittest.TestCase):
    """Each code guardrail logs its type and time, and nothing else."""

    @classmethod
    def setUpClass(cls):
        cls.fake = FakeSupabase()
        cls.client = create_client(cls.fake.url, "test-anon-key")
        cls.user_id = cls.client.auth.sign_up({"email": "events@example.test", "password": PASSWORD}).user.id
        add_transaction(cls.client, cls.user_id, date(2026, 12, 3), "Private note", "9500", "expense",
                        "Food and groceries")

    @classmethod
    def tearDownClass(cls):
        cls.fake.stop()

    def events_of(self, run) -> list[str]:
        with self.assertLogs("finpilot.events", "WARNING") as logs:
            run()
        for line in logs.output:
            message = line.split(":", 2)[2]  # drop "WARNING:finpilot.events:"
            self.assertRegex(message, EVENT)
        return [line.split(":", 2)[2].split(" ")[0] for line in logs.output]

    def ask(self, question, *replies):
        return ask_agent(self.client, self.user_id, question, model=scripted(*replies), today=TODAY)

    def test_format(self):
        self.assertEqual(self.events_of(lambda: events.guardrail_fired("amount_check")),
                         ["guardrail=amount_check"])
        with self.assertRaises(ValueError):
            events.guardrail_fired("anything else")

    def test_amount_check(self):
        logged = self.events_of(lambda: self.ask("How much?", AIMessage("You spent ₱12,345.00."),
                                                 AIMessage("You spent ₱12,345.00 in total.")))
        self.assertEqual(logged, ["guardrail=amount_check", "guardrail=amount_check"])  # first try, retry

    def test_message_too_long(self):
        def run():
            with self.assertRaises(MessageTooLong):
                self.ask("x" * (MAX_MESSAGE_CHARS + 1), AIMessage("unused"))
        self.assertEqual(self.events_of(run), ["guardrail=message_too_long"])

    def test_tool_call_limit(self):
        calls = [call("analyze_spending", {"month": "2026-12"}, f"c{i}") for i in range(MAX_TOOL_CALLS + 2)]
        logged = self.events_of(lambda: self.ask("Everything", AIMessage("", tool_calls=calls), AIMessage("Done.")))
        self.assertEqual(logged, ["guardrail=tool_call_limit"])

    def test_tool_input_rejected(self):
        bad = call("get_transactions", {"start_date": "2026-12-31", "end_date": "2026-12-01"}, "c1")
        logged = self.events_of(lambda: self.ask("Spending?", AIMessage("", tool_calls=[bad]),
                                                 AIMessage("Those dates are the wrong way round.")))
        self.assertEqual(logged, ["guardrail=tool_input_rejected"])

    def test_nothing_logged_when_no_guardrail_fires(self):
        with self.assertNoLogs("finpilot.events", "WARNING"):
            self.ask("Hi", AIMessage("Hello! Ask me about your spending."))


if __name__ == "__main__":
    unittest.main()
