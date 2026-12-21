"""Check that the basic LangGraph agent gets a reply from the configured model.

Run from the project folder:
    .venv\\Scripts\\python.exe scripts\\test_agent_basic.py

Exits with code 0 on success and 1 on failure.
"""

import sys
import traceback
from pathlib import Path

# The app's modules import each other from the app folder, as Streamlit runs them.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from agent.graph import build_agent  # noqa: E402

TEST_MESSAGE = "What is 2+2? Answer in one sentence."


def main() -> int:
    # Model replies may contain characters the Windows console cannot show.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(f"Sending: {TEST_MESSAGE!r}")
    try:
        agent = build_agent()
        result = agent.invoke({"messages": [("user", TEST_MESSAGE)]})
        reply = result["messages"][-1]
        if reply.type != "ai" or not str(reply.content).strip():
            raise RuntimeError(f"Expected a reply from the model, got: {reply!r}")
    except Exception:
        print("\nFAILURE: the agent did not answer. Full error:\n")
        traceback.print_exc(file=sys.stdout)
        return 1

    print(f"\nResponse: {reply.content}")
    print(f"Messages in the conversation: {len(result['messages'])}")
    print("\nSUCCESS: the LangGraph agent got a reply from the model.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
