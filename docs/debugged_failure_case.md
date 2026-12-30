# Debugged failure cases

Two failures found and fixed while building FinPilot. The main case is the
agent inventing a ₱30,000 salary; the second, shorter case is LangSmith
rejecting every trace with a 403.

Everything below comes from files saved in this repository, named where they
are used. Where a file does not hold something, this document says so rather
than reconstructing it.

## Case 1: the invented ₱30,000 salary (evaluation Q2)

### Symptom

In the baseline evaluation (2026-12-22 22:18, prompt PROMPT_B, `gpt-4o-mini`),
question 2, "Show me my largest transaction this month.", was answered
([`agent_evaluation_results.md`](agent_evaluation_results.md)):

> Your largest transaction this month was an income of ₱30,000 from your
> salary on December 1, 2026. The largest expense was ₱2,000 for "Etad
> expenses" on December 20, 2026.

The test account has no ₱30,000 transaction. The December salary, on
December 1, is ₱29,000. The grader marked Q2 **FAIL** on facts
([`agent_evaluation.md`](agent_evaluation.md)): "no ₱30,000 transaction
exists. The December salary is ₱29,000; the tool result had the right
amount and the model changed it." The answer looked right (right date, right
source, right type, a plausible round figure), and nothing in the app warned
the user.

### Evidence

**What was saved, and what was not.** The evaluation script saved each
question's tool calls (name and arguments) and the final answer, but not
the tool's raw output. No log or saved file holds the text `get_transactions`
returned for baseline Q2. LangSmith traces cannot show it either, because
the tracing client redacts amounts by design. For the original run, the
claim that the tool returned ₱29,000 therefore rests on the evidence below,
all of it saved. A later reproduction (next section) captured the tool's
raw output directly.

1. **The tool call was right.** The saved run shows one call,
   `get_transactions(start_date='2026-12-01', end_date='2026-12-31')`: the
   right tool and the right month.
2. **The data held ₱29,000 and no ₱30,000.** The baseline grading's check for
   Q2 lists every amount in the account: ₱250, ₱600, ₱800, ₱850, ₱1,200,
   ₱1,400, ₱1,500, ₱2,000, ₱2,200, ₱3,000, ₱29,000 and ₱45,000. The grader
   reads the rows live and stops if any row was created or updated after
   the run started, so these are the rows the tool read. The account has
   not changed since: every later grading, the final one on 2026-12-30
   included, passed the same check.
3. **The tool passes amounts through unchanged.** At the baseline commit
   (`ab3e66e`), `get_transactions` in `app/agent/tools.py` returns each
   stored row's amount as text (`"amount": _money(to_money(r["amount"]))`)
   in date order, plus `total_income` and `total_expenses`. Nothing in it
   rounds or totals the salary. For December the totals were ₱32,000 and
   ₱5,700, so neither is ₱30,000 either.
4. **The same tool gave ₱29,000 in the same run.** In the same baseline run,
   Q3 ("List all my income transactions this month.") called
   `get_transactions` for the same dates with `type='income'` and quoted
   "Salary ... ₱29,000.00".
5. **Once sorting moved into code, the same question gives ₱29,000.** Not
   straight away: the first round of fixes answered Q2 with the ₱2,000
   expense as the largest transaction and left the salary out (see
   below). Every graded run since `sort='largest'` was added (after fixes,
   PROMPT_E, PROMPT_F and the final run) answers Q2 with ₱29,000.00
   (Salary, December 1) from the same tool and dates.

Points 2 to 4 together leave no source for ₱30,000 other than the model: it
came from neither the data, the tool code nor the tool's totals.

### Reproduction with raw tool output

On 2026-12-30, Q2 was asked 10 times with the baseline code (commit
`ab3e66e`, in a separate git worktree) and 10 times with the current code,
on the same unchanged data, recording each tool's raw output
([`q2_reproduction.md`](q2_reproduction.md)):

| Version | Right | ₱30,000 invented | Tool returned Salary `"amount": "29000.00"` |
|---|---|---|---|
| Baseline `ab3e66e` (PROMPT_B) | 0/10 (named the ₱3,000 freelance payment 5×, the ₱2,000 expense 5×) | 0/10 | 10/10 |
| Current `8d0780b` (PROMPT_F) | 10/10 | 0/10 | 10/10 |

- **The ₱30,000 itself did not come back** in 10 baseline runs, so it
  remains a single observation. The evidence above still stands for it.
- **The reproduction confirms the cause directly.** The baseline tool
  returned the salary as `29000.00` every time, as the last of 7
  newest-first rows, and no `30000` anywhere. Yet the model never named it
  as the largest. The ₱30,000 was one form of a fault that occurred every
  time: the model could not reliably pick the largest amount from an
  unsorted list. It is the same fault the first round of fixes ran into.

### Root cause

Two things together:

- **The model compared and restated amounts itself.** The baseline
  `get_transactions` returned December's 7 rows newest first, so "largest"
  meant the model had to compare amounts across the list and then restate
  the winner. PROMPT_B told it "Every number in your answer must come from
  a tool result; never estimate or invent figures", but a prompt rule is a
  request, not a guarantee. The model kept the date and the source and
  rounded the amount.
- **Nothing checked the answer's numbers.** No code compared the figures in
  an answer with the tool results, so a wrong amount reached the user as
  confidently as a right one.

### Fixes, including the attempt that failed

These fixes are recorded in the "Iterations" section of
[`agent_evaluation_after.md`](agent_evaluation_after.md) and landed in commit
`46b6e73` (2026-12-22 22:54).

**Where raw output was overwritten.** The intermediate runs below were all
written with `scripts/run_evaluation.py --output
docs/agent_evaluation_results_after.md`, so each overwrote the last. Their
raw answers are gone. Only the findings written down at the time remain,
plus the final run's answers in that file. The baseline raw output,
[`agent_evaluation_results.md`](agent_evaluation_results.md), was never
overwritten: it is unchanged since commit `ab3e66e`.

1. **First attempt: an amount check plus a stricter prompt. Q2 still
   failed.**
   - A new check (`app/agent/amounts.py`) compares every peso amount in an
     answer with the turn's tool results, the question and earlier checked
     turns. An unsupported amount gets one retry, then a "please verify"
     note.
   - PROMPT_D asks for amounts copied exactly.
   - The invented ₱30,000 was gone, but Q2 failed for a new reason: the
     model named the ₱2,000 expense as the largest transaction and left
     out the ₱29,000 salary. The check cannot catch this, because ₱2,000
     is a real amount. Three reruns gave the same answer.
   - The lesson: the check stops invented numbers, but not real numbers
     chosen wrongly.
2. **Second attempt: a prompt rule alone.** A rule saying that a
   "transaction" includes income fixed Q2 once, in a run that was not
   graded. A further check then picked an expense again, 3 times out of 3.
3. **Fix that held: largest-first sorting in Python.** `get_transactions`
   gained `sort='largest'`, which sorts by amount in code, and PROMPT_D
   gained "Do not compare amounts yourself to find the largest. Call
   get_transactions with sort "largest": the first row is the largest."
   The model now quotes the first row instead of comparing. Q2, Q3 and Q12
   were each right 3 times out of 3 before the graded after run.

The amount check stayed. It is covered by `tests/test_amounts.py`, which
includes this exact case: ₱30,000 is flagged when the tool returned
₱29,000.

### Before and after

| Run | Prompt | Q2 tool call | Q2 answer | Grade |
|---|---|---|---|---|
| Baseline, Dec 22 22:18 | PROMPT_B | `get_transactions(2026-12-01..2026-12-31)` | ₱30,000 salary, Dec 1 (invented) | **FAIL** |
| First fix round (overwritten) | PROMPT_D + check | not saved | ₱2,000 expense named the largest | FAIL |
| After fixes, Dec 22 22:49 | PROMPT_D | `... sort='largest'` | ₱29,000.00, Salary, Dec 1 (Income) | PASS |
| PROMPT_E, Dec 22 23:19 | PROMPT_E | `... sort='largest'` | ₱29,000.00, Salary, Dec 1 | PASS |
| PROMPT_F, Dec 23 20:10 | PROMPT_F | `... sort='largest'` | ₱29,000.00 income, Salary, Dec 1 | PASS |
| Final, Dec 30 19:07 (traced) | PROMPT_F | `... sort='largest'` | ₱29,000.00 income, "Salary", Dec 1 | PASS |

Across all 24 questions, the share of peso amounts in answers that the data
supports went from 121/123 in the baseline to 100% in every later graded
run (115/115 in the final run; the overwritten first-round runs were never
measured this way)
([`evaluation_metrics.md`](evaluation_metrics.md)).

### Lessons

- **The most dangerous wrong answer is a plausible one.** ₱30,000 for a
  ₱29,000 salary looks right. Only a check against the data caught it.
- **Move comparisons and arithmetic out of the model.** The check stopped
  invented figures, but the error only went away once code did the sorting
  and the model just quoted the result. Savings targets and net cash flow
  were fixed the same way.
- **Save raw tool output in evaluation runs.** The original case had to be
  established from the data, the code and a neighbouring question, because
  the tool's actual output was never saved, and the intermediate runs
  overwrote one another. Capturing it later showed the fault was broader
  than the one answer that had been seen.
- **Rerun a failure before trusting one observation.** One run showed an
  invented number. Ten runs showed the model failing this question every
  time, in different ways.

## Case 2: LangSmith tracing rejected with 403

**Symptom.** After tracing was wired up, every agent run logged `403
Forbidden` from LangSmith's ingest endpoint (`/runs/multipart`), and the
Tracing page showed no runs at all. The app kept working, because the SDK
logs ingest errors rather than raising them.

**Hypotheses ruled out.**

1. *`.env` loaded too late.* LangSmith caches its "tracing on" setting the
   first time it is read. A stand-in check showed every entry point already
   loaded `.env` first, so this was not the cause. It was a real risk, so
   `build_agent()` now loads `.env` itself before `configure_tracing()`.
2. *A bad API key on its own.* The key was regenerated twice in the usual
   way, with the same 403 each time.

**What LangSmith's own UI showed.** The account's tracing setup goes
through registering an agent ("Connect an agent" → "Set up tracing"), and
that flow gives different settings from the ones the app used:
`LANGSMITH_TRACING`, `LANGSMITH_ENDPOINT`, `LANGSMITH_API_KEY`,
`LANGSMITH_AGENT_ID` and `LANGSMITH_AGENT_ENVIRONMENT`, with an
account-specific endpoint instead of the default one.

**Fix: four changes made together.**

- Registered the agent `finpilot`.
- Made a new key through that flow.
- Moved `.env` and `app/agent/tracing.py` to the new variable names.
- Switched to the account-specific endpoint.

**Cause not isolated.** All four changes went in at once and the 403
stopped, so any one of them, or a combination, could have been the cause:
for example the endpoint alone, or the key made through the new flow. They
were not tried one at a time, and the 403 response did not say why the
request was refused.

**Verification.** Runs appeared on the Tracing page with tool names,
arguments and timings. Message text showed as `[redacted]`, while dates,
categories and types stayed visible. The final evaluation on 2026-12-30
confirmed it again: 30 traces arrived, with no amounts or descriptions in
them ([`evaluation.md`](evaluation.md)).

A leftover `LANGCHAIN_API_KEY` (the old name) in `.env` still worked,
because the SDK falls back to it. `tracing_problems()` now warns about it
and names the new setting.

**Lesson.** A bare 403 does not say which part of the setup is wrong.
Following the provider's own setup flow fixed it, but changing four things
at once left the exact cause unknown. Changing one setting at a time, and
checking after each, would have isolated it at little extra cost.
