# Debugged Failure Case: LangSmith Tracing 403 Forbidden

## Summary

After wiring up LangSmith tracing for the FinPilot agent, every agent run produced a
`403 Forbidden` error from LangSmith's ingest endpoint (`/runs/multipart`), and no
traces ever appeared in the LangSmith UI — even though the app itself kept working
(the 403 was logged, not raised, so it didn't crash the agent). This was debugged
through three distinct hypotheses before the real root cause was found.

## Symptom

- Running the agent (via `scripts/test_agent_tools.py` and later the live
  Assistant page) produced repeated `403 Forbidden` errors in the terminal,
  specifically on calls to LangSmith's `runs/multipart` endpoint.
- The LangSmith web UI's Tracing page showed **no runs at all** — not failed runs,
  not partial runs, nothing.
- The app's own functionality was unaffected, because LangSmith tracing failures
  are non-fatal by design (the LangChain/LangSmith SDK swallows ingest errors
  rather than crashing the calling code).

## Investigation

### Hypothesis 1 — `.env` loading order

LangSmith's SDK reads its settings, including the "is tracing enabled" flag,
the first time something checks them, and caches the result for the life of
the process. If anything checked the flag *before* `.env` was loaded, it would
stay cached as `False` even with correct credentials in `.env`.

**Test:** built a small local stand-in that checked the tracing-enabled flag
before and after `.env` was loaded, to confirm whether any of FinPilot's actual
entry points (`Home.py`, the test scripts) had this ordering bug.

**Result:** every current entry point already loaded `.env` before anything
checked whether tracing was on. This ruled out the ordering bug as the live
cause — but it was a real, latent risk worth closing anyway. `build_agent()`
now loads `.env` itself as its first step, before calling
`configure_tracing()` (added for the redaction of amounts and descriptions).
Every agent run goes through `build_agent()`, so the order holds whichever
entry point starts the run, independent of whether it was causing this
particular 403.

### Hypothesis 2 — Invalid/corrupted API key

**Test:** regenerated the LangSmith API key from the account settings, updated
`.env`, and reran the agent. Repeated this a second time to rule out a one-off
generation glitch.

**Result:** identical `403 Forbidden` error both times, with no change in
behavior. This ruled out a bad/corrupted key.

### Root cause — found via the product UI, not the logs

With both plausible code-level causes ruled out, the next step was checking the
LangSmith **dashboard itself** rather than continuing to guess at the client
code. This surfaced the actual cause:

This specific LangSmith account was provisioned on a **newer LangSmith product
tier** that organizes tracing around registered "agents" rather than the legacy
flat "projects" model that most existing documentation and env-var names (like
`LANGCHAIN_API_KEY`, `LANGCHAIN_TRACING_V2`, `LANGCHAIN_PROJECT`) assume. This
newer tier has two consequences that neither of the first two hypotheses could
have caught:

1. **An agent must be explicitly registered** in the LangSmith UI (via
   "Connect an agent" → "Set up tracing") before any traces will be accepted —
   unregistered ingest requests are rejected with a 403, which is
   indistinguishable from a bad key purely from the error itself.
2. **The env var names and endpoint are different** for this tier:
   `LANGSMITH_TRACING`, `LANGSMITH_ENDPOINT`, `LANGSMITH_API_KEY`,
   `LANGSMITH_AGENT_ID`, and `LANGSMITH_AGENT_ENVIRONMENT` — and critically, the
   endpoint is account-specific (`https://aws.api.smith.langchain.com`), not the
   default (`https://api.smith.langchain.com`) that generic documentation and
   the older env vars point to.

## Fix

1. Registered an agent named `FinPilot` (agent ID `finpilot`) in the LangSmith UI
   via the "Connect an agent" / "Set up tracing" flow.
2. Generated a new API key through that same flow (tied to the registered agent).
3. Updated `.env` and the tracing code to use the new variable names
   (`LANGSMITH_TRACING`, `LANGSMITH_ENDPOINT`, `LANGSMITH_API_KEY`,
   `LANGSMITH_AGENT_ID=finpilot`, `LANGSMITH_AGENT_ENVIRONMENT`) and the
   account-specific endpoint.

## Verification

- Reran the agent test script immediately after the change.
- Confirmed, by actually opening the LangSmith Tracing page in the browser (not
  just checking for the absence of errors in the terminal), that runs now
  appeared with the correct tool names, arguments, timings, and token usage.
- Confirmed the redaction layer was active on the same runs: message content
  showed as `human: [redacted]` / `ai: [redacted]`, while non-sensitive tool
  arguments (dates, categories, type) remained visible — verifying both the fix
  and the existing privacy safeguard at the same time.

## Residual issue found and left for cleanup

While fixing this, a leftover `LANGCHAIN_API_KEY` entry (the old variable name)
was found still sitting in `.env`. LangSmith's SDK fell back to reading the key
under that legacy name, so tracing kept working either way, but FinPilot's own
settings check (`tracing_problems()` in `app/agent/tracing.py`) logged a
warning naming the old variable and its replacement. This was flagged for the env file
to be cleaned up (removing the old name in favor of `LANGSMITH_API_KEY` only),
rather than silently left in place.

## Lessons learned

- **A single error code can hide multiple, unrelated causes.** A `403` here
  looked identical whether caused by a bad key or by an unregistered agent —
  the product UI, not the error text, was what actually distinguished them.
- **Don't assume the documented/default setup matches a specific account.**
  Generic LangChain/LangSmith documentation describes the legacy project-based
  model; this account used a newer agent-based model with different env vars
  and a different ingest endpoint entirely.
- **Ruling out a hypothesis is still useful even when it isn't the bug.** The
  `.env` ordering issue wasn't the cause of this particular failure, but it was
  a real risk that the investigation surfaced and fixed proactively — "not the
  bug" is not the same as "not worth fixing."
- **Verify against the actual product surface, not just the absence of errors
  in logs.** The fix wasn't considered confirmed until traces were seen
  rendering correctly in the LangSmith UI itself, including the redaction
  behavior, not just "no more 403 in the terminal."
