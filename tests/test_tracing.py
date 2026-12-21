"""Tests that amounts and descriptions never reach LangSmith traces.

Nothing is sent to LangSmith: the end-to-end test uploads to a local capture
server (see trace_probe.py).
"""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "app"))

from agent.tracing import PLACEHOLDER, redact, tracing_problems, tracing_requested  # noqa: E402

AMOUNT = "9876.54"
DESCRIPTION = "SECRET-DESC-XYZ"

GOOD_SETTINGS = {
    "LANGSMITH_TRACING": "true",
    "LANGSMITH_API_KEY": "test-not-a-key",
    "LANGSMITH_ENDPOINT": "https://example.test",
    "LANGSMITH_AGENT_ID": "finpilot",
    "LANGSMITH_AGENT_ENVIRONMENT": "development",
}


class SettingsTest(unittest.TestCase):
    def test_good_settings_have_no_problems(self):
        self.assertEqual(tracing_problems(GOOD_SETTINGS), [])
        self.assertTrue(tracing_requested(GOOD_SETTINGS))

    def test_old_names_still_switch_on_redaction_and_are_flagged(self):
        old = {"LANGCHAIN_TRACING_V2": "true", "LANGCHAIN_API_KEY": "k", "LANGCHAIN_PROJECT": "p"}
        self.assertTrue(tracing_requested(old))
        problems = " ".join(tracing_problems(old))
        for name in ("LANGCHAIN_TRACING_V2", "LANGCHAIN_API_KEY", "LANGCHAIN_PROJECT"):
            self.assertIn(f"{name} is an old name", problems)

    def test_tracing_off(self):
        self.assertFalse(tracing_requested({}))
        self.assertFalse(tracing_requested({"LANGSMITH_TRACING": "false"}))

    def test_settings_that_would_drop_traces(self):
        cases = {
            "only the id": dict(GOOD_SETTINGS, LANGSMITH_AGENT_ENVIRONMENT=""),
            "bad id": dict(GOOD_SETTINGS, LANGSMITH_AGENT_ID="FinPilot Agent"),
            "bad environment": dict(GOOD_SETTINGS, LANGSMITH_AGENT_ENVIRONMENT="prod"),
            "id and a project": dict(GOOD_SETTINGS, LANGSMITH_PROJECT="finpilot"),
            "no key": dict(GOOD_SETTINGS, LANGSMITH_API_KEY=""),
        }
        for name, env in cases.items():
            self.assertTrue(tracing_problems(env), name)


class RedactTest(unittest.TestCase):
    def test_tool_result_keeps_structure(self):
        tool_result = json.dumps({
            "filters": {"start_date": "2026-12-01", "category": "Food and groceries", "type": "expense"},
            "transaction_count": 1,
            "total_expenses": "9876.54",
            "transactions": [{"date": "2026-12-03", "description": "Lunch", "amount": "9876.54",
                              "type": "expense", "category": "Food and groceries"}],
            "budgets": [{"status": "over", "utilization_percent": 104.1, "remaining": "-500.00"}],
        })
        out = json.loads(redact({"content": tool_result})["content"])
        row = out["transactions"][0]
        self.assertEqual((row["description"], row["amount"]), (PLACEHOLDER, PLACEHOLDER))
        self.assertEqual((row["date"], row["category"], row["type"]), ("2026-12-03", "Food and groceries", "expense"))
        self.assertEqual(out["total_expenses"], PLACEHOLDER)
        self.assertEqual(out["budgets"][0], {"status": "over", "utilization_percent": 104.1, "remaining": PLACEHOLDER})
        self.assertEqual(out["filters"]["start_date"], "2026-12-01")
        self.assertEqual(out["transaction_count"], 1)

    def test_message_text_is_redacted(self):
        self.assertEqual(redact({"content": "You spent ₱850.00 at Jollibee"}), {"content": PLACEHOLDER})
        self.assertEqual(redact({"text": "anything"}), {"text": PLACEHOLDER})
        self.assertEqual(redact({"content": ""}), {"content": ""})

    def test_tool_call_arguments(self):
        call = {"name": "get_transactions", "id": "c1",
                "args": {"start_date": "2026-12-01", "category": "Housing", "note": "Rent 9876.54"}}
        self.assertEqual(redact(call)["args"],
                         {"start_date": "2026-12-01", "category": "Housing", "note": PLACEHOLDER})
        raw = {"function": {"name": "analyze_spending", "arguments": '{"month": "2026-12", "x": "secret"}'}}
        self.assertEqual(json.loads(redact(raw)["function"]["arguments"]), {"month": "2026-12", "x": PLACEHOLDER})

    def test_money_in_other_text(self):
        for text in ["₱1,234.50", "₱850", "1,234", "-500.00", "6400.10"]:
            self.assertEqual(redact(f"error: {text} left"), f"error: {PLACEHOLDER} left", text)
        for text in ["2026-12-01", "2026-12", "104 items", "c1"]:
            self.assertEqual(redact(text), text)

    def test_numbers_that_are_not_money_stay(self):
        data = {"utilization_percent": 91.4, "transaction_count": 3, "token_usage": {"total_tokens": 120}}
        self.assertEqual(redact(data), data)


class TracedRunTest(unittest.TestCase):
    """One real agent turn, traced to a local endpoint in a fresh process."""

    @classmethod
    def setUpClass(cls):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("LANGCHAIN_", "LANGSMITH_"))}
        env["PYTHONIOENCODING"] = "utf-8"
        done = subprocess.run(
            [sys.executable, "-W", "ignore", str(HERE / "trace_probe.py")],
            capture_output=True, text=True, encoding="utf-8", env=env, timeout=120,
        )
        if done.returncode != 0:
            raise AssertionError(f"probe failed:\n{done.stdout}\n{done.stderr}")
        cls.result = json.loads(done.stdout.strip().splitlines()[-1])
        cls.uploaded = "\n".join(cls.result["bodies"])

    def test_runs_were_uploaded(self):
        self.assertTrue(self.result["bodies"], "nothing reached the tracing endpoint")

    def test_no_raw_amount_or_description(self):
        for secret in (AMOUNT, "9,876.54", DESCRIPTION):
            self.assertNotIn(secret, self.uploaded)

    def test_tool_name_safe_arguments_and_status_kept(self):
        for kept in ("get_transactions", "Food and groceries", "2026-12-01", "2026-12-31",
                     '"status":"success"', '"transaction_count\\": 1', PLACEHOLDER):
            self.assertIn(kept, self.uploaded)
        # Timing is kept: every run has start and end events.
        self.assertIn('"name":"start","time"', self.uploaded)
        self.assertIn('"end_time"', self.uploaded)

    def test_endpoint_setting_is_used(self):
        self.assertEqual(self.result["client_url"], self.result["endpoint"])

    def test_traces_addressed_to_the_agent(self):
        # The run's destination, not just the settings echoed in metadata.
        self.assertIn('"address":"lrn:agents/redaction-probe/environments/local"', self.uploaded)

    def test_user_answer_unchanged(self):
        self.assertEqual(self.result["answer"], f"You spent ₱9,876.54 on food, all of it on {DESCRIPTION}.")
        self.assertEqual(self.result["tools"][0]["name"], "get_transactions")


if __name__ == "__main__":
    unittest.main()
