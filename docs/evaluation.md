# FinPilot evaluation

## Prompt comparison

**Decision:** `PROMPT_B` is the default system prompt (`SYSTEM_PROMPT` in
[`app/agent/graph.py`](../app/agent/graph.py)), used by `build_agent()`,
`ask_agent()` and so the Assistant page. `PROMPT_A` and `PROMPT_C` stay in
[`app/agent/prompts.py`](../app/agent/prompts.py) for reference and later
comparisons.

### Variants

| Variant | Prompt |
|---|---|
| A | Baseline: the original prompt. |
| B | A + give concrete savings suggestions (which categories to budget or tighten, and by how much, from the tool results) + don't call a tool for data already returned earlier in the same turn. |
| C | B + keep answers concise and structured (a short lead sentence, then bullet points). |

### Method

[`scripts/compare_prompts.py`](../scripts/compare_prompts.py) asked six
questions once per variant: 18 single-turn runs with no history, on the
signed-in test account with Row Level Security, model `gpt-4o-mini`, on
2026-12-21. Questions 3 and 4 had shown the earlier weaknesses (repeated tool
calls, and a savings plan that only restated totals); questions 5 and 6
combine analysis with a request for suggestions. Every answer and tool call
is in [`prompt_comparison_results.md`](prompt_comparison_results.md).

### Results

Tool calls per question:

| # | Question | A | B | C |
|---|---|---|---|---|
| 1 | How much did I spend on food this month? | 1 | 1 | 1 |
| 2 | Am I over budget on anything this month? | 1 | 1 | 1 |
| 3 | How does my spending this month compare with last month? | 3 | 1 | 2 |
| 4 | Give me a realistic savings plan based on this month. | 1 | 1 | 1 |
| 5 | What are my top spending categories this month, and where could I cut back? | 2 | 2 | 2 |
| 6 | Compare this month with last month and suggest which budgets I should tighten. | 2 | 2 | 2 |
| | **Total tool calls** | **10** | **8** | **9** |
| | Total answer words | 455 | 545 | 454 |
| | Total time (s) | 41 | 39 | 35 |

### Why PROMPT_B

- **It fixes the redundant tool calls in Q3.** It made 1 call instead of 3:
  A called `get_budget_status` for both months after
  `compare_monthly_spending`. C partly regressed: it still called
  `analyze_spending` after the comparison call, which its own rule forbids.
- **Its savings and budget suggestions are more actionable on Q4–Q6 than
  A's.** It names categories with amounts, and on Q5 and Q6 it gives real
  reductions with the arithmetic shown, for example an Entertainment budget
  of ₱1,200, ₱800 less than this month's ₱2,000. A mostly restated totals
  and said a budget was "worth considering".
- **It introduced no factual errors.** Every figure in its six answers
  matches the tool results. C did not: on Q6 it suggested an Education
  budget of ₱1,200 "to cover this month's spending", but this month's
  Education spending was ₱1,400.
- **It is the most efficient overall:** 8 tool calls in total, against 10
  for A and 9 for C.

Trade-off: B's answers are the longest (545 words in total). C's conciseness
rule barely shortened answers (454 words against A's 455), so it was not
worth C's regressions.

### Limits

- **One run per question and variant.** The model's answers vary from run to
  run, so small differences, such as a single tool call or a few dozen words,
  could be noise. Repeating each run several times would be needed to show
  that the differences are reliable.
- **Known remaining weakness.** A bare "give me a savings plan" question (Q4)
  can still get budgets equal to the current spending, which is tracking, not
  saving. B's reductions came when the question asked where to cut back or
  what to tighten (Q5 and Q6).
- Six questions on one test account's data. Months with over-budget
  categories, no budgets, or no transactions were not part of this
  comparison.
