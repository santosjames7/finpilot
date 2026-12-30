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
sys.path.insert(0, str(Path(__file__).resolve().parent))
import no_tracing  # noqa: E402,F401  (before any app import: tracing off in tests)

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


# Run in a fresh process, because LangSmith reads its settings once per process.
# The .env file it loads is a temporary one with tracing on, so the real .env
# is never read and nothing is sent anywhere.
SUITE_PROBE = """
import json, os, sys
sys.path[:0] = [sys.argv[1], sys.argv[2]]
if sys.argv[4] == "test suite":
    import no_tracing
from dotenv import load_dotenv
from langsmith.utils import tracing_is_enabled
load_dotenv(sys.argv[3])  # as build_agent() does with the project's .env
from agent.tracing import tracing_requested
print(json.dumps({"requested": tracing_requested(), "langsmith": bool(tracing_is_enabled())}))
"""


class TestSuiteTracingOffTest(unittest.TestCase):
    """Tracing is off in the test suite whatever .env says, and on elsewhere."""

    def probe(self, how: str) -> dict:
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            env_file = Path(folder) / ".env"
            env_file.write_text("LANGSMITH_TRACING=true\nLANGSMITH_AGENT_ID=finpilot\n"
                                "LANGSMITH_AGENT_ENVIRONMENT=local\n", encoding="utf-8")
            env = {k: v for k, v in os.environ.items() if not k.startswith(("LANGCHAIN_", "LANGSMITH_"))}
            done = subprocess.run(
                [sys.executable, "-W", "ignore", "-c", SUITE_PROBE, str(HERE.parent / "app"), str(HERE),
                 str(env_file), how],
                capture_output=True, text=True, encoding="utf-8", env=env, timeout=60,
            )
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        return json.loads(done.stdout.strip().splitlines()[-1])

    def test_off_in_the_test_suite_even_with_tracing_on_in_env_file(self):
        self.assertEqual(self.probe("test suite"), {"requested": False, "langsmith": False})

    def test_on_for_the_app_and_scripts(self):
        # Without no_tracing, as in the app and the evaluation scripts, .env decides.
        self.assertEqual(self.probe("app"), {"requested": True, "langsmith": True})

    def test_off_in_this_process(self):
        from langsmith.utils import tracing_is_enabled
        self.assertFalse(tracing_requested())
        self.assertFalse(tracing_is_enabled())

    def test_every_test_file_imports_it_before_any_app_code(self):
        app_import = ("from agent", "import agent", "from chat", "import chat", "from services", "from db",
                      "import events", "from events", "from ui", "import ui", "from safe_markdown",
                      "from login", "from fake_supabase", "from test_", "import test_")
        for path in sorted(HERE.glob("test_*.py")):
            lines = path.read_text(encoding="utf-8").splitlines()
            guard = [n for n, line in enumerate(lines) if line.startswith("import no_tracing")]
            first_app = next((n for n, line in enumerate(lines) if line.startswith(app_import)), len(lines))
            self.assertEqual(len(guard), 1, path.name)
            self.assertLess(guard[0], first_app, path.name)

    def test_app_and_scripts_never_import_it(self):
        root = HERE.parent
        for path in [*root.glob("app/**/*.py"), *root.glob("scripts/*.py")]:
            self.assertNotIn("no_tracing", path.read_text(encoding="utf-8"), path)


if __name__ == "__main__":
    unittest.main()
