"""Switch LangSmith tracing off for the whole test suite, whatever .env says.

Every test file imports this first, before any app module. The app loads .env
with python-dotenv, which never overrides a variable that is already set, so
setting every switch the LangSmith SDK honours to "false" here keeps
LANGSMITH_TRACING=true in .env from taking effect in tests. Runs with scripted
models then never reach the real LangSmith project. The app and the evaluation
scripts do not import this module, so they trace as .env says.

configure(enabled=False) also turns LangSmith's own global switch off, in
case anything sets the variables again later in the process.

tests/test_tracing.py checks that every test file imports this module and
that tracing stays off after .env is loaded.
"""

import os

from langsmith.run_trees import configure

# The same names as agent.tracing.TRACING_SWITCHES (not imported, so this
# module runs before any app code).
SWITCHES = ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING")

for name in SWITCHES:
    os.environ[name] = "false"
configure(enabled=False)
