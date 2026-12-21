# FinPilot architecture

Architecture and request-flow details. The overview diagram is in the README
(section 4); this file records decisions as they are made.

## Tracing and privacy: amounts and descriptions are redacted before LangSmith

**Decision.** When LangSmith tracing is switched on, money amounts and
transaction descriptions are removed from everything sent to LangSmith. What
the user sees in the app is not affected.

**Why.** The README's security rule is that logs and traces contain no secrets
and no raw financial details. A normal trace would include the user's
questions, every tool result (amounts and descriptions) and the answers.

**How.** `build_agent()` calls `configure_tracing()` in
[`app/agent/tracing.py`](../app/agent/tracing.py) after loading `.env` and
before the first run. If tracing is on, it installs a LangSmith client with an
anonymizer as the client all LangChain tracing in the process uses. The
anonymizer runs over each run's inputs and outputs before upload.

| In traces | Kept or redacted |
|---|---|
| Run and tool names, run tree, success or error status | Kept |
| Timing (start and end time, latency) | Kept |
| Tool call arguments: dates, months, category, type | Kept |
| Any other tool argument | `[redacted]` |
| Tool results: categories, counts, statuses, percentages, filters | Kept |
| Tool results: every amount and every `description` | `[redacted]` |
| Message text: user questions, model answers, system prompt | `[redacted]` in full |
| Money amounts in any other text (₱1,234.50, 6400.10, 1,234) | `[redacted]` |
| Token usage and model name | Kept |

Message text is redacted in full because an answer can repeat a description
or an amount in any wording, which pattern matching cannot catch reliably.

**Consequences for evaluation and debugging.**

- Traces show which tools were called, with what dates and categories,
  whether they succeeded, and how long each step took. That is enough to
  debug wrong tool choice, failed calls and slow runs.
- Traces do not show answer text or figures. Numerical correctness and
  groundedness are therefore checked locally by the evaluation runner, which
  gets the answer and tool results directly from the agent run, not from
  LangSmith.

**Limits.**

- Only run inputs and outputs pass through the anonymizer. The error text of
  a run that raises an exception does not; tool errors are not affected,
  because they are returned to the model as tool results.
- LangSmith reads its settings once per process. `.env` must be loaded before
  anything checks whether tracing is on, or tracing stays off for that
  process. `build_agent()` loads it first.
- Run metadata includes the `LANGSMITH_*` settings other than the API key,
  and the git revision.
- Settings are `LANGSMITH_TRACING`, `LANGSMITH_ENDPOINT`, `LANGSMITH_API_KEY`,
  `LANGSMITH_AGENT_ID` and `LANGSMITH_AGENT_ENVIRONMENT` (see
  `.env.example`). The old `LANGCHAIN_*` names are not used, but they still
  switch on redaction, because the LangSmith SDK would trace on them; a
  warning says what to rename.

**Test.** [`tests/test_tracing.py`](../tests/test_tracing.py) traces one agent
turn to a local capture server (no real LangSmith) and checks that the
uploaded data contains no raw amount or description, still contains the tool
name, safe arguments, status and timing, and that the answer returned to the
user is unchanged.
