"""Ask the agent real questions about a real test user's data.

Signs in like the app does: SUPABASE_URL and SUPABASE_ANON_KEY from .env,
then email and password sign-in, so Row Level Security applies to every
query. The test account comes from two extra variables in .env:

    FINPILOT_TEST_EMAIL=
    FINPILOT_TEST_PASSWORD=

Use a test account, not a real one. Each question costs model requests.

Run from the project folder:
    .venv\\Scripts\\python.exe scripts\\test_agent_tools.py

Exits with code 0 if every question got an answer, 1 otherwise.
"""

import os
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from dotenv import load_dotenv  # noqa: E402
from langchain_core.messages import AIMessage  # noqa: E402
from supabase import create_client  # noqa: E402

from agent.graph import ENV_FILE, build_agent  # noqa: E402

QUESTIONS = [
    "How much did I spend on food this month?",
    "Am I over budget on anything this month?",
    "How does my spending this month compare with last month?",
    "Give me a realistic savings plan based on this month.",
]
REQUIRED = ["SUPABASE_URL", "SUPABASE_ANON_KEY", "FINPILOT_TEST_EMAIL", "FINPILOT_TEST_PASSWORD"]


def sign_in():
    load_dotenv(ENV_FILE)
    missing = [name for name in REQUIRED if not os.getenv(name, "").strip()]
    if missing:
        raise RuntimeError(f"Missing value(s) in {ENV_FILE}: {', '.join(missing)}")
    client = create_client(
        os.environ["SUPABASE_URL"].strip(), os.environ["SUPABASE_ANON_KEY"].strip()
    )
    response = client.auth.sign_in_with_password(
        {
            "email": os.environ["FINPILOT_TEST_EMAIL"].strip(),
            "password": os.environ["FINPILOT_TEST_PASSWORD"],
        }
    )
    return client, response.user


def ask(client, user, question: str) -> bool:
    print(f"\n=== {question}")
    try:
        # Built fresh per question, as the app will per request.
        agent = build_agent(client, user.id)
        messages = agent.invoke({"messages": [("user", question)]})["messages"]
    except Exception:
        print("FAILURE: the agent run did not finish. Full error:\n")
        traceback.print_exc(file=sys.stdout)
        return False

    calls = [
        call
        for message in messages
        if isinstance(message, AIMessage)
        for call in message.tool_calls
    ]
    errors = [m for m in messages if m.type == "tool" and m.status == "error"]
    print("Tools called:")
    for call in calls:
        print(f"  - {call['name']}({call['args']})")
    if not calls:
        print("  (none)")
    for error in errors:
        print(f"Tool error: {error.content}")
    print(f"\nAnswer:\n{messages[-1].content}")
    return bool(str(messages[-1].content).strip())


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        client, user = sign_in()
    except Exception:
        print("FAILURE: could not sign in the test user. Full error:\n")
        traceback.print_exc(file=sys.stdout)
        return 1
    print(f"Signed in as {user.email}")

    results = [ask(client, user, question) for question in QUESTIONS]
    client.auth.sign_out({"scope": "local"})

    answered = sum(results)
    print(f"\n{answered} of {len(QUESTIONS)} questions answered.")
    if answered == len(QUESTIONS):
        print("SUCCESS: the agent and tools work against real data.")
        return 0
    print("FAILURE: see the errors above.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
