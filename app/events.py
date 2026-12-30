"""Short log events for guardrails and assistant errors, with no personal data.

Each event is one line on the "finpilot.events" logger: the kind of event and
the time (UTC), nothing else. No user id, question, answer, amount,
description or error message is ever passed in, so none can reach the logs.

    guardrail_fired("amount_check")   ->  guardrail=amount_check time=2026-12-30T11:42:03Z
    assistant_error(error)            ->  assistant_error=APIConnectionError time=...

Guardrail kinds (each fired by code, not by the prompt):

    message_too_long     a message over MAX_MESSAGE_CHARS refused before the model
    tool_call_limit      the MAX_TOOL_CALLS cap refused tool calls for a question
    step_limit           RECURSION_LIMIT stopped a runaway question
    amount_check         an answer had a peso amount no tool returned (retry or note)
    tool_input_rejected  a tool refused its arguments (bad dates, category, goal)
    link_neutralized     a link or image in an answer shown as plain text
"""

import logging
from datetime import datetime, timezone

logger = logging.getLogger("finpilot.events")

GUARDRAILS = ("message_too_long", "tool_call_limit", "step_limit", "amount_check", "tool_input_rejected",
              "link_neutralized")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def guardrail_fired(kind: str) -> None:
    if kind not in GUARDRAILS:
        raise ValueError(f"Unknown guardrail: {kind}")
    logger.warning("guardrail=%s time=%s", kind, _now())


def assistant_error(error: BaseException) -> None:
    """Log only the error's type: its message can quote data or addresses."""
    logger.warning("assistant_error=%s time=%s", type(error).__name__, _now())
