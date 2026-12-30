# Q2 reproduction: the largest transaction, with raw tool output

The baseline evaluation saved Q2's tool call and answer but not what the tool
returned, so [the failure case](debugged_failure_case.md) had to establish
the tool's output indirectly. This run captures it directly.

## Method

- **Question:** "Show me my largest transaction this month.", asked 10
  times with each version, each time as a new single-turn conversation.
- **Account and date:** the test account, signed in with the anon key, so
  Row Level Security applied. "Today" was 2026-12-22, the baseline run's
  date. Model `gpt-4o-mini`.
- **Baseline version:** commit `ab3e66e` (PROMPT_B, no amount check, no
  sorting), checked out in a separate git worktree. The worktree was
  removed afterwards.
- **Current version:** commit `8d0780b` (PROMPT_F).
- **What was recorded:** `scripts/q2_reproduction.py` wraps the tools each
  version builds, so the tools themselves are unchanged. For every run it
  records each tool's raw return value and the final answer.
- **Where the raw output is:** `q2_reproduction_raw/baseline.json` and
  `q2_reproduction_raw/current.json`, kept locally and not committed (they
  hold the test account's transaction descriptions).
- **Data:** the account's rows have not changed since the baseline run (see
  [evaluation_metrics.md](evaluation_metrics.md)), so both versions read
  the same December rows the baseline did.
- **Run time:** 2026-12-30, about 19:42 to 19:44.

## Results

| Version | Right (₱29,000 salary named largest) | ₱30,000 invented | Other wrong answer | Tool output contained Salary `29000.00` | Average time |
|---|---|---|---|---|---|
| Baseline `ab3e66e` (PROMPT_B) | **0/10** | 0/10 | 10/10: ₱3,000 freelance payment 5 times, ₱2,000 "Etad expenses" 5 times | 10/10 | 4.0 s |
| Current `8d0780b` (PROMPT_F) | **10/10** | 0/10 | 0/10 | 10/10 | 4.3 s |

**The ₱30,000 error did not come back.** In 10 baseline runs the model never
stated ₱30,000. That answer remains a single observation, recorded in the
baseline evaluation, and the indirect evidence for it in the failure case
still stands. The reproduction does not replace it.

What the reproduction does show directly:

1. **The baseline tool returned the right amount.** In all 10 baseline runs,
   `get_transactions(start_date='2026-12-01', end_date='2026-12-31')`
   returned the same 7 rows, newest first. The salary was the last row:

   ```
   {"date": "2026-12-01", "description": "Salary", "amount": "29000.00", "type": "income", "category": "Salary"}
   ```

   The output also held `total_income: "32000.00"` and
   `total_expenses: "5700.00"`, and no `30000` anywhere. Whatever the model
   said, the tool gave it ₱29,000.
2. **The baseline got Q2 wrong every time, not just once.** Asked to find
   the largest of 7 unsorted rows, the model never picked the ₱29,000
   salary at the bottom of the list. It named the ₱3,000 freelance payment
   or the ₱2,000 expense instead. This is the same failure the first round
   of fixes ran into (the ₱2,000 expense, three reruns out of three). So
   the invented ₱30,000 was one form of a wider fault: at this version the
   model could not reliably compare amounts in a list.
3. **The current version is right every time.** With `sort='largest'` the
   tool returns the ₱29,000 salary as the first row, and all 10 answers
   quote it. The amount check flagged nothing.

## Excerpt: run 1 of each version

From the raw output files, showing only the salary row from the tool's result
(the other six rows, the totals and any ids are left out) and the model's final
answer.

**Baseline (`ab3e66e`), run 1.** Tool call
`get_transactions(start_date='2026-12-01', end_date='2026-12-31')`. The salary
row came 7th of 7 (newest first):

```json
{"date": "2026-12-01", "description": "Salary", "amount": "29000.00", "type": "income", "category": "Salary"}
```

> Your largest transaction this month was on December 2, 2026, when you
> received a freelance payment of ₱3,000.00.

**Current (`8d0780b`), run 1.** Tool call
`get_transactions(start_date='2026-12-01', end_date='2026-12-31', sort='largest')`.
The salary row came 1st of 7 (largest first):

```json
{"date": "2026-12-01", "description": "Salary", "amount": "29000.00", "type": "income", "category": "Salary"}
```

> Your largest transaction this month was an income of ₱29,000.00 on
> 2026-12-01, categorized as "Salary".

The tool returned the same row both times. Only its position in the list
changed, and with it the answer.

## Limits

Ten runs per version can show that an error is common, but not
that a rare one is gone. Both versions used the same model with its default
settings and the same data, so the difference between 0/10 and 10/10 is the
version, not chance.
