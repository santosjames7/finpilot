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

**What a trace looks like.** Two screenshots from the final evaluation on
2026-12-30. LangSmith keeps traces for 14 days, so these screenshots are the
saved evidence; the traces themselves will expire.

![The analyze_spending tool run: input month 2026-12; output with total_expenses and every "spent" as "[redacted]", categories and share percentages visible](images/trace_tool.png)

*Redaction in a tool result (Q10). The argument `month: 2026-12` is kept. In
the output, `total_expenses` and every category's `spent` are `[redacted]`,
while the category names and `share_of_expenses_percent` stay visible.*

![A tools step with compare_monthly_spending and get_budget_status side by side, then one agent step that writes the answer](images/trace_multi_tool.png)

*One question from the Dec 30 evaluation. The model requested two tools in a
single step, then combined both results into one answer.* (Q23, "Compare my
spending and my budgets and tell me what to fix", 11.14 s:
`compare_monthly_spending` for 2026-11 and 2026-12 and `get_budget_status`
for 2026-12 ran in one tools step, then a single agent step wrote the
answer.)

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

**Tracing is off in the test suite.** The unit tests use scripted models,
and their runs must not reach the real LangSmith project. Every test file
first imports [`tests/no_tracing.py`](../tests/no_tracing.py). It sets every
LangSmith tracing switch to `false` before any app code runs, and since
`load_dotenv` never overrides a set variable, `LANGSMITH_TRACING=true` in
`.env` has no effect there. It also turns LangSmith's global switch off.
The app and the scripts in `scripts/` never import it, so they trace as
`.env` says. `tests/test_tracing.py` checks all of this in fresh processes
with a temporary `.env` that turns tracing on. It also checks that every
test file imports the guard before any app import. The one deliberate
exception is the redaction probe below, which switches tracing back on but
sends only to a local capture server. Before this guard, a full test run
sent over 100 runs to the real project (2026-12-30, 11:55–11:56 UTC); a run
with the guard sent none.

**Test.** [`tests/test_tracing.py`](../tests/test_tracing.py) traces one agent
turn to a local capture server (no real LangSmith) and checks that the
uploaded data contains no raw amount or description, still contains the tool
name, safe arguments, status and timing, and that the answer returned to the
user is unchanged.
