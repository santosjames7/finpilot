"""Check that the configured LLM endpoint, key and model answer a request.

Reads LLM_BASE_URL, LLM_API_KEY and LLM_MODEL from the environment or from
the project's .env file (values already set in the environment win).

Run from the project folder:
    .venv\\Scripts\\python.exe scripts\\test_llm_connection.py

Exits with code 0 on success and 1 on failure.
"""

import os
import sys
import traceback
from pathlib import Path

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
REQUIRED = ["LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"]
TEST_MESSAGE = "Say hello in exactly 5 words"


def main() -> int:
    # Model replies may contain characters the Windows console cannot show.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    load_dotenv(ENV_FILE)

    # Checked first: with a value missing, ChatOpenAI would quietly fall back
    # to OpenAI's own endpoint or an OPENAI_API_KEY from the environment.
    missing = [name for name in REQUIRED if not os.getenv(name, "").strip()]
    if missing:
        print(f"FAILURE: missing value(s) for {', '.join(missing)}.")
        print(f"Set them in {ENV_FILE} or in the environment.")
        return 1

    model = os.environ["LLM_MODEL"].strip()
    base_url = os.environ["LLM_BASE_URL"].strip()
    print(f"Model:    {model}")
    print(f"Endpoint: {base_url}")
    print(f"Sending:  {TEST_MESSAGE!r}")

    try:
        llm = ChatOpenAI(
            model=model,
            base_url=base_url,
            api_key=os.environ["LLM_API_KEY"].strip(),
            timeout=60,
        )
        response = llm.invoke(TEST_MESSAGE)
    except Exception:
        print("\nFAILURE: the request did not succeed. Full error:\n")
        traceback.print_exc(file=sys.stdout)
        return 1

    print(f"\nResponse: {response.content}")
    print("\nSUCCESS: the LLM endpoint answered.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
