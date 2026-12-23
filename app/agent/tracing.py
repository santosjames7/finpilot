"""Redact money amounts and transaction descriptions before LangSmith tracing.

Settings (environment variables, usually from .env):

    LANGSMITH_TRACING            "true" to trace
    LANGSMITH_API_KEY            LangSmith API key
    LANGSMITH_ENDPOINT           API URL; empty means LangSmith's default
    LANGSMITH_AGENT_ID           where traces go: 1-63 lowercase letters,
                                 digits or hyphens, starting with a letter
    LANGSMITH_AGENT_ENVIRONMENT  local, development, staging or production;
                                 required together with LANGSMITH_AGENT_ID

The older LANGCHAIN_* names are no longer used by the project. They are still
detected, because the LangSmith SDK would act on them: tracing switched on by
an old name is redacted too, and a warning says what to rename.

When tracing is on, configure_tracing() installs a LangSmith client whose
anonymizer runs over every traced run's inputs and outputs before upload:

- message text (questions, answers, system prompt) becomes "[redacted]",
  because it can contain amounts or descriptions in any wording;
- tool results are kept as structure, with every "description" and every
  money amount replaced, so categories, counts, statuses and percentages
  stay visible;
- tool call arguments keep only the known safe fields (dates, months,
  category, type); anything else is replaced;
- any other text has money amounts replaced.

Run names, tool names, success or error status and timing are not inputs or
outputs, so they are unchanged. Nothing here changes what the user sees.
"""

import json
import logging
import os
import re
from collections.abc import Mapping

from langsmith import Client
from langsmith.address import agent_address
from langsmith.run_trees import configure, get_cached_client

logger = logging.getLogger(__name__)

OLD_NAMES = {
    "LANGCHAIN_TRACING_V2": "LANGSMITH_TRACING",
    "LANGCHAIN_TRACING": "LANGSMITH_TRACING",
    "LANGCHAIN_API_KEY": "LANGSMITH_API_KEY",
    "LANGCHAIN_ENDPOINT": "LANGSMITH_ENDPOINT",
    "LANGCHAIN_PROJECT": "LANGSMITH_AGENT_ID and LANGSMITH_AGENT_ENVIRONMENT",
}
# Any of these switches tracing on in the LangSmith SDK.
TRACING_SWITCHES = ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING")

PLACEHOLDER = "[redacted]"
SAFE_ARGUMENTS = {"start_date", "end_date", "month", "month_a", "month_b", "category", "type", "goal_type"}
TEXT_KEYS = {"content", "text"}

# "₱1,234.50", "₱850", "1,234", "-500.00", "6400.10", "2M", "2 million", "500k".
# Dates such as 2026-12-01 do not match: they have no decimal point or thousands comma.
MONEY = re.compile(
    r"(?:₱\s?)?\b\d+(?:\.\d+)?(?:\s?(?:million|thousand|billion)\b|(?:k|K|M|Mn|mn|B)\b)"
    r"|₱\s?-?\d[\d,]*(?:\.\d+)?"
    r"|-?\b\d{1,3}(?:,\d{3})+(?:\.\d+)?\b"
    r"|-?\b\d+\.\d{2}\b"
)

_installed_client: Client | None = None


def _text(value: str) -> str:
    """Redact message text, keeping the structure of JSON tool results."""
    if not value.strip():
        return value
    try:
        parsed = json.loads(value)
    except ValueError:
        return PLACEHOLDER
    if isinstance(parsed, (dict, list)):
        return json.dumps(redact(parsed), ensure_ascii=False)
    return PLACEHOLDER


def _arguments(value):
    if isinstance(value, str):  # raw JSON text, as in OpenAI's tool calls
        try:
            value = json.loads(value)
        except ValueError:
            return PLACEHOLDER
        if not isinstance(value, dict):
            return PLACEHOLDER
        return json.dumps(_arguments(value), ensure_ascii=False)
    if isinstance(value, dict):
        return {
            key: redact(item) if key in SAFE_ARGUMENTS else PLACEHOLDER
            for key, item in value.items()
        }
    return PLACEHOLDER


def _item(key, value):
    if key == "description":
        return None if value is None else PLACEHOLDER
    if key in TEXT_KEYS and isinstance(value, str):
        return _text(value)
    if key in ("args", "arguments"):
        return _arguments(value)
    return redact(value)


def redact(value):
    """Return a copy of traced data with amounts and descriptions replaced."""
    if isinstance(value, dict):
        return {key: _item(key, item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return MONEY.sub(PLACEHOLDER, value)
    return value


def _value(env: Mapping[str, str], name: str) -> str:
    return env.get(name, "").strip()


def tracing_requested(env: Mapping[str, str] = os.environ) -> bool:
    """True if any name the LangSmith SDK honours switches tracing on.

    Old names count too: the SDK would trace on them, and those traces must
    be redacted like any other.
    """
    return any(_value(env, name).lower() == "true" for name in TRACING_SWITCHES)


def tracing_problems(env: Mapping[str, str] = os.environ) -> list[str]:
    """Settings that would send traces nowhere or rely on old names."""
    problems = [
        f"{old} is an old name; use {new} instead."
        for old, new in OLD_NAMES.items()
        if _value(env, old)
    ]
    if not _value(env, "LANGSMITH_API_KEY"):
        problems.append("LANGSMITH_API_KEY is not set.")
    agent_id = _value(env, "LANGSMITH_AGENT_ID")
    environment = _value(env, "LANGSMITH_AGENT_ENVIRONMENT")
    if not agent_id or not environment:
        problems.append(
            "LANGSMITH_AGENT_ID and LANGSMITH_AGENT_ENVIRONMENT must both be set; "
            "with only one, LangSmith drops the traces."
        )
    else:
        try:
            agent_address(agent_id, environment)
        except Exception as error:  # the SDK's own validation message
            problems.append(f"LangSmith would drop the traces: {error}")
    for project in ("LANGSMITH_PROJECT", "LANGCHAIN_PROJECT"):
        if agent_id and _value(env, project):
            problems.append(
                f"{project} is set as well as LANGSMITH_AGENT_ID; LangSmith drops "
                f"traces when both are set. Remove {project}."
            )
    return problems


def configure_tracing() -> None:
    """Make all LangChain tracing in this process go through the redacting client.

    Call after the environment (.env) is loaded and before the first agent
    run. Does nothing when tracing is not switched on. Problems with the
    settings are logged as warnings rather than raised, so the app keeps
    working; redaction is installed either way.
    """
    global _installed_client
    if _installed_client is not None or not tracing_requested():
        return
    for problem in tracing_problems():
        logger.warning("LangSmith tracing: %s", problem)
    client = Client(
        api_url=_value(os.environ, "LANGSMITH_ENDPOINT") or None,
        api_key=_value(os.environ, "LANGSMITH_API_KEY") or None,
        anonymizer=redact,
    )
    configure(client=client)
    if get_cached_client() is not client:
        raise RuntimeError("Could not install the redacting LangSmith client.")
    _installed_client = client


def installed_client() -> Client | None:
    """The redacting client, once installed (used to flush traces in tests)."""
    return _installed_client
