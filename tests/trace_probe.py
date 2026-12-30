"""Run one traced agent turn and report what reached a local tracing endpoint.

Used by test_tracing.py in a fresh process, because LangSmith reads its
settings once per process. Everything is local: a stand-in Supabase, a
scripted model and a capture server standing in for LangSmith. The real .env
is not read.

Prints one JSON line: {"answer", "bodies"} with the raw uploaded bodies.
"""

import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "app"), str(HERE)]

AMOUNT = "9876.54"
DESCRIPTION = "SECRET-DESC-XYZ"

bodies: list[str] = []


class Capture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def handle_any(self):
        length = int(self.headers.get("Content-Length") or 0)
        data = self.rfile.read(length)
        if self.command != "GET":
            bodies.append(data.decode("utf-8", errors="replace"))
        body = b"{}"
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_PATCH = handle_any


def main():
    # The test helpers import tests/no_tracing.py, which switches tracing off
    # for the test suite. This probe sends traces only to the local capture
    # server below, so it imports them first and then switches tracing back on.
    from test_agent_loop import call, scripted
    from langsmith.run_trees import configure

    capture = ThreadingHTTPServer(("127.0.0.1", 0), Capture)
    threading.Thread(target=capture.serve_forever, daemon=True).start()
    for name in list(os.environ):
        if name.startswith(("LANGCHAIN_", "LANGSMITH_")):
            del os.environ[name]
    endpoint = f"http://127.0.0.1:{capture.server_port}"
    os.environ.update(
        LANGSMITH_TRACING="true",
        LANGSMITH_API_KEY="test-not-a-key",
        LANGSMITH_AGENT_ID="redaction-probe",
        LANGSMITH_AGENT_ENVIRONMENT="local",
        LANGSMITH_ENDPOINT=endpoint,
        # Uncompressed uploads, so the test can search the raw bodies.
        LANGSMITH_DISABLE_RUN_COMPRESSION="true",
    )
    configure(enabled=None)  # undo no_tracing's global switch: the variables above decide

    import agent.graph as graph
    from datetime import date

    from langchain_core.messages import AIMessage
    from langchain_core.tracers.langchain import wait_for_all_tracers
    from supabase import create_client

    from agent.tracing import installed_client
    from fake_supabase import FakeSupabase
    from services.transactions import add_transaction

    graph.ENV_FILE = HERE / "no-such.env"  # never read the real .env
    fake = FakeSupabase()
    client = create_client(fake.url, "test-anon-key")
    user_id = client.auth.sign_up({"email": "t@example.test", "password": "p"}).user.id
    add_transaction(client, user_id, date(2026, 12, 3), DESCRIPTION, AMOUNT, "expense", "Food and groceries")

    model = scripted(
        AIMessage("", tool_calls=[call(
            "get_transactions",
            {"start_date": "2026-12-01", "end_date": "2026-12-31", "category": "Food and groceries"},
            "c1",
        )]),
        AIMessage(f"You spent ₱9,876.54 on food, all of it on {DESCRIPTION}."),
    )
    result = graph.ask_agent(
        client, user_id, f"Did I spend {AMOUNT} at {DESCRIPTION}?", model=model,
        today=date(2026, 12, 21),
    )
    wait_for_all_tracers()
    tracer_client = installed_client()
    tracer_client.flush()
    fake.stop()
    capture.shutdown()
    print(json.dumps({
        "answer": result["answer"],
        "tools": result["tools"],
        "bodies": bodies,
        "client_url": tracer_client.api_url,
        "endpoint": endpoint,
    }))


if __name__ == "__main__":
    main()
