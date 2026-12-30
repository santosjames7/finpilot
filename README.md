# FinPilot

**A personal finance tracker with an AI assistant that answers from your own records.**

FinPilot lets you record income and expenses in Philippine pesos (₱), set
monthly budgets, and see where your money goes. You can also ask an assistant
questions in plain language, such as "Where can I cut back this month?" or "How
much should I save each month for a ₱1M car?". The assistant looks up your data
through tools before it answers, and code checks its numbers against what the
tools returned.

| | |
|---|---|
| Live app | https://finpilot-jsantos.streamlit.app (Streamlit Community Cloud) |
| Author | James Santos |
| Project | Generative AI and agentic AI capstone, individual, 3 weeks |
| Agent | One LangGraph agent with six read-only tools |
| Model | `gpt-4o-mini` through Vocareum's OpenAI-compatible API (set in `.env`) |
| Data | Supabase (Postgres with Row Level Security, and Supabase Auth) |
| Currency | PHP (₱) only |

---

## 1. The problem

### Who it is for

Mainly young professionals: people with a first regular income who manage
their own money and want to track income, spending and monthly budgets
without a spreadsheet. Students with an allowance can use it the same way.
FinPilot is not a banking app: it never connects to a bank and never moves
money.

### Pain points

- Expense trackers show records and charts but do not explain them: why
  spending went up, which budget is at risk, or where to cut back.
- Questions vary endlessly ("Am I over budget on anything?", "How does this
  month compare with last month?", "Can I afford a ₱600,000 motorcycle on a
  24-month promo?"). Fixed reports cannot cover them all.
- General chatbots do not know your numbers. Asked about your spending, they
  either ask you to paste it in or make something up.

### Why it needs an LLM

The questions are open-ended, phrased in many ways, and often need several
lookups combined. For example, "Compare my spending and my budgets and tell me
what to fix" needs a month comparison plus budget status, explained together.
An LLM understands the question, picks the lookups and writes the answer.
Python does everything that must be exact: totals, comparisons, savings
targets, goal and loan figures.

### Why a general chatbot is not enough

ChatGPT or Claude on their own cannot see your private transactions and
budgets. They also have nothing that checks their arithmetic. FinPilot gives
the model user-scoped tools over your own data, does the calculations in
code, and checks every peso amount in an answer against what the tools
returned. A chatbot cannot provide these without the same backend.

### Inputs and outputs

| Inputs | Outputs |
|---|---|
| Transactions you type in or import from CSV (date, description, amount, income or expense, category) | A dashboard computed in Python: income, expenses, net cash flow, cash-flow trend, spending by category, budget progress, recent transactions |
| Monthly budgets per expense category | Budget status per category: spent, remaining, % used, OK, near (90% or more) or over |
| Questions in plain language, up to 1,000 characters | Answers grounded in tool results. Goal answers come with a goal card whose figures are computed in Python |

### Constraints

- Each user sees only their own data, enforced by the database (Row Level
  Security), not just by the app.
- No invented numbers: amounts come from tools, and code checks them.
- Read-only assistant: it cannot add, change or delete records or move money.
- No secrets or raw financial details in logs or traces.
- A 3-week solo build with limited model credit, so the stack is one
  Streamlit app and one small model.

### Assumptions

- One person per account, one currency (PHP), data entered by hand or by CSV.
- Fixed category lists. Expense categories: Housing, Food and groceries,
  Transportation, Utilities, Shopping, Health, Entertainment, Education, Debt
  payments, Savings, Other. Income categories: Salary, Business, Freelance,
  Allowance, Other income.
- Goal plans use the average monthly net of up to the last 6 complete months.
  They assume no interest or return unless you give a rate.

### Success criteria

- Dashboard figures match hand-calculated values (unit tests).
- The agent picks suitable tools and its numbers match the database (graded
  evaluation, section 7).
- No data crosses between users (security tests between two real accounts).
- Failures are graceful: nothing crashes, no figure is invented, and the user
  is told what went wrong and what to do next.

### Failure cases it must handle

Empty months and categories, vague dates ("recently"), missing details ("I
want to buy a car"), requests no tool can answer (exchange rates), a tool
that errors, the database or the LLM being unreachable, prompt injection
hidden in transaction descriptions, requests for another user's data, and
off-topic requests.

### Risks and how they are reduced

| Risk | How it is reduced |
|---|---|
| The model invents or changes a number | Calculations are done in Python. Every peso amount in an answer is checked against the turn's tool results: one retry, then a "please verify" note. Goal figures come from a card built in Python |
| One user sees another's data | Row Level Security on every table. The tools are bound to the signed-in user in code; the model cannot see or set a user id. Only the anon key is used |
| Prompt injection in stored text | The prompt says descriptions are data; links and images in answers are shown as plain text; the assistant has no tools that write |
| Misleading financial advice | No investment advice or loan promises (prompt). A fixed note under the chat says answers are estimates and refers users to a licensed adviser or their bank |
| Runaway cost or loops | At most 1,000 characters per message, 8 tool calls per question and 24 graph steps |
| Personal data in logs and traces | LangSmith traces are redacted. Guardrail logs hold only an event type and time. Errors are shown as fixed messages |
| An outage shows raw errors | Fixed messages for an unreachable LLM and other failures; only the error type is logged |

---

## 2. Features

- **Accounts:** a landing page with sign-up and log-in in a dialog (Supabase
  Auth, including email confirmation when it is switched on in Supabase).
  Logged out, no app page can be opened. Log out is in the account menu.
- **Dashboard:** pick a month. You see net cash flow, income and expenses,
  each compared with the month before, then a cash-flow chart, a spending pie
  with a category list (each category opens its transactions), budget
  progress and the latest transactions. New accounts get a "Get started"
  checklist. There is also an "Ask FinPilot" box that shares the Assistant's
  conversation.
- **Transactions:** All, Expenses and Income tabs; filter by category and
  date range; add (with "Save and add another"), edit, and delete after a
  confirmation.
- **CSV import:** columns `date, description, amount, type, category`.
  Invalid rows are shown with the reason, and you see a preview before
  importing. Rows identical to a saved transaction (same date, description
  and amount) are skipped.
- **Budgets:** a monthly limit per expense category, with spent, remaining,
  % used and a near-limit (90%) or over-limit warning; edit and delete.
- **Assistant:** a chat page with example questions, a "Tools used" list
  under each answer, and "Clear chat".
- **Goal planning:** purchase goals ("I want to buy a ₱1M car"), savings
  goals ("₱2M in 5 years") and reverse questions ("If I save ₱10,000 a month,
  when will I reach ₱2M?"), with loan payments when you give a rate and term.
  The figures come from Python and appear in a goal card under the answer.
  Missing details are asked for, never assumed.

All dashboard and budget figures come from Python code, never from the LLM.
Amounts are stored as `numeric(12,2)`, are always positive, and carry a
separate `income` or `expense` type.

---

## 3. How the agent works

A LangGraph graph (`app/agent/graph.py`), built fresh for each question,
after the user is authenticated:

1. **agent:** the model (`gpt-4o-mini`) reads the system prompt (PROMPT_F in
   `app/agent/prompts.py`), the recent conversation and the question, then
   either asks for tools or writes an answer.
2. **tools:** runs the requested tools, at most 8 per question. A failing
   tool returns its error to the model as a message, so the model can explain
   or try another way. The results go back to **agent**, which may ask for
   more tools.
3. **check:** looks for peso amounts in the answer that appear in no tool
   result, in the question or in an earlier checked turn. If it finds one,
   the model gets one retry. If the amount is still unsupported, the answer
   is shown with a "please verify" note.
4. **limit:** once 8 tool calls have run, the model must answer from the data
   it already has. If it still asks for tools, the run ends with a fixed
   message asking for one month or one topic at a time.

| Tool | What it returns |
|---|---|
| `get_transactions` | Transactions for a date range, with optional category and type filters, newest or largest first, plus totals and net cash flow |
| `analyze_spending` | A month's total expenses and each category's amount and share |
| `get_budget_status` | Each budget's limit, spent, remaining, % used and status for a month |
| `compare_monthly_spending` | Income, expenses, net cash flow and category spending for two months, with the changes |
| `generate_savings_plan` | For the top categories: current spending, a target 10% lower (rounded down to ₱50) and the saving |
| `plan_goal` | Purchase and savings goals: months needed, monthly saving for a deadline, on track or short, loan payment, and possible cuts |

The tools only read data. They receive the user's Supabase client and id
through a closure, not as arguments, so the model cannot see or change whose
data it reads, and Row Level Security applies to every query.

### What it remembers, and when it resets

- **Remembered:** the conversation in this browser session
  (`st.session_state["chat"]`), shared by the Assistant page and the
  Dashboard's Ask box. With each question the model gets the last 20 user and
  assistant messages, as text only. Tool results are not carried over:
  every question looks up the data again, so answers reflect your latest
  records. Amounts flagged by the number check are kept out of later checks.
- **Not remembered:** anything between sessions. Conversations are not saved
  to the database.
- **Reset:** "Clear chat", logging out (which clears the whole session),
  reloading the page or closing the tab.
- **Evidence that follow-ups work:** security test #42 ("How much did I spend
  on food this month?", then "And last month?") answered the follow-up with
  last month's ₱2,200.00 ([security_testing.md](docs/security_testing.md)),
  and held-out Q8 ("…on entertainment this month?", then "And last month?")
  looked up November again and got ₱800.00 right
  ([agent_evaluation_heldout.md](docs/agent_evaluation_heldout.md)).

---

## 4. Architecture

```mermaid
flowchart TB
    U([User in a browser]) --> PAGES

    subgraph APP[Streamlit app]
        PAGES[Pages: Dashboard, Transactions,<br/>Budgets, Assistant]
        CHAT[chat.ask: fixed error messages,<br/>advice and referral note]
        GR{{Guardrails in code: 1,000-character limit,<br/>tool-call cap, amount check,<br/>plain-text links, event log}}
        subgraph AG[LangGraph agent, built per question]
            A[agent: model call] -->|asks for tools| T[tools: read-only,<br/>at most 8]
            T -->|results| A
            A -->|draft answer| C[check: peso amounts<br/>against tool results]
            C -->|one retry| A
        end
        SVC[Finance services:<br/>Python calculations]
    end

    PAGES --> CHAT --> A
    PAGES --> SVC
    T -->|bound to the signed-in user| SVC
    GR -.- CHAT
    GR -.- AG
    PAGES -->|sign-up, log-in| AUTH[Supabase Auth]
    SVC -->|anon key + user session| DB[(Supabase Postgres<br/>Row Level Security)]
    A --> LLM[Vocareum, OpenAI-compatible API<br/>gpt-4o-mini]
    C -.->|redacted traces of every run| LS[LangSmith]
```

**A chat message, step by step:**

1. You are signed in. The Streamlit session holds your Supabase client and
   verified user id.
2. `chat.ask()` passes the question and recent conversation to `ask_agent()`.
   A question over 1,000 characters is refused before any model call.
3. The agent is built for this request. Its tools are bound to your client
   and id.
4. The model picks tools. They call the same Python services as the
   dashboard, which query Supabase under Row Level Security.
5. The check step compares the answer's amounts with the tool results.
6. The answer is shown, with the tools used and any goal card. If tracing is
   on, a redacted trace goes to LangSmith.

More detail: [`docs/architecture.md`](docs/architecture.md) (tracing and
redaction, with trace screenshots) and [`docs/guardrails.md`](docs/guardrails.md).

---

## 5. Setup from a fresh clone

These steps were tested on Windows 11 with Python 3.13, from a new clone in a
new folder with a new virtual environment. The Mac commands are the standard
equivalents, but they were not run on a Mac.

### 5.1 What you need

- Python 3.13 (the version used to build and test FinPilot) and Git
- A Supabase project (the free tier is enough)
- An OpenAI-compatible LLM endpoint, key and model (this project uses
  Vocareum with `gpt-4o-mini`)
- Optional: a LangSmith account, for tracing

### 5.2 Get the code and install

Windows (PowerShell):

```powershell
git clone https://github.com/santosjames7/finpilot.git
cd finpilot
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Mac (Terminal):

```bash
git clone https://github.com/santosjames7/finpilot.git
cd finpilot
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

`requirements.txt` pins every package the code imports to an exact version.
Streamlit Community Cloud installs from it. For the exact set of all 86
packages, including indirect ones, that FinPilot was built, tested and
evaluated with, install from `requirements-lock.txt` instead:

```powershell
python -m pip install -r requirements-lock.txt
```

The lock file was made with `pip freeze` on Windows 11 with Python 3.13. On a
Mac, use `requirements.txt` if the lock file fails to install: a package
installed only on Windows (such as `tzdata`) may be unneeded there, or a
package may need a different build.
If PowerShell refuses to run `Activate.ps1`, skip activation and prefix the
commands below with `.venv\Scripts\` (for example
`.venv\Scripts\python -m streamlit run app/Home.py`).

### 5.3 Create the database

1. In Supabase, open **SQL Editor**, paste the whole of
   [`supabase/schema.sql`](supabase/schema.sql) and run it once on a new
   project. It creates the `profiles`, `transactions` and `budgets` tables,
   their checks and indexes, table privileges and Row Level Security
   policies. It runs as one transaction and is not meant to be run twice.
2. In **Authentication → Providers**, keep Email enabled. With **Confirm
   email** on, new users must click the emailed link before logging in; the
   app tells them so.
3. From **Project Settings → API**, copy the project URL and the anon
   (publishable) key. The app never uses the service role key.

### 5.4 Configure `.env`

Copy the template and fill in your values. `.env` is git-ignored; never
commit it.

```powershell
Copy-Item .env.example .env
```

On a Mac: `cp .env.example .env`.

| Variable | Needed for | Value |
|---|---|---|
| `LLM_BASE_URL` | the assistant | Your OpenAI-compatible endpoint (Vocareum's base URL) |
| `LLM_API_KEY` | the assistant | Your key, server-side only |
| `LLM_MODEL` | the assistant | Model name, e.g. `gpt-4o-mini` |
| `LLM_PROVIDER` | nothing | Informational only (e.g. `vocareum`); no code reads it |
| `SUPABASE_URL` | the app | Project URL |
| `SUPABASE_ANON_KEY` | the app | Anon (publishable) key |
| `SUPABASE_SERVICE_ROLE_KEY` | nothing | Leave empty. No code uses it; the security test checks it never leaks if set |
| `LANGSMITH_TRACING` | tracing (optional) | `true` to trace, otherwise empty |
| `LANGSMITH_ENDPOINT` | tracing | API URL for your account; empty for LangSmith's default |
| `LANGSMITH_API_KEY` | tracing | LangSmith key |
| `LANGSMITH_AGENT_ID` | tracing | Agent id: lowercase letters, digits or hyphens (e.g. `finpilot`) |
| `LANGSMITH_AGENT_ENVIRONMENT` | tracing | `local`, `development`, `staging` or `production`; required with the agent id |
| `FINPILOT_TEST_EMAIL`, `FINPILOT_TEST_PASSWORD` | scripts only | A test account (account A) for the evaluation and security scripts |
| `FINPILOT_TEST2_EMAIL`, `FINPILOT_TEST2_PASSWORD` | `security_test.py` only | A second test account (account B) |

The app needs only the LLM and Supabase values. Use test accounts made for
this purpose, never a real person's.

### 5.5 Run

```powershell
python -m streamlit run app/Home.py
```

The app opens at http://localhost:8501. Sign up, then add a transaction or
import a CSV.

Check the LLM settings on their own (sends one short request):

```powershell
python scripts/test_llm_connection.py
```

Run the unit tests. They use a local stand-in for Supabase and scripted
models, so they need no `.env`, network or credit. Tracing is always off
while they run.

```powershell
python -m unittest discover tests
```

Scripts that use the real model and the test accounts (they cost model
credit and write their results to `docs/`):

| Script | What it does |
|---|---|
| `scripts/run_evaluation.py` | Asks the 24 evaluation questions on account A |
| `scripts/grade_evaluation.py` | Grades a run against the database (`--final` for the latest run) |
| `scripts/failure_scenarios.py` | Runs the six failure scenarios (`--grade` to grade them) |
| `scripts/evaluation_metrics.py` | Computes the metrics table from the saved runs |
| `scripts/heldout_evaluation.py`, `scripts/goal_evaluation.py` | Held-out and goal-planning evaluations |
| `scripts/compare_prompts.py` | Compares prompt variants on the same questions |
| `scripts/q2_reproduction.py` | Repeats one question and saves the raw tool output |
| `scripts/security_test.py` | Access, agent, injection, limit and secret checks with accounts A and B (cleans up after itself) |
| `scripts/test_agent_basic.py`, `scripts/test_agent_tools.py` | Quick checks of the agent with and without tools |

### 5.6 Deploying

The live app runs on Streamlit Community Cloud with `app/Home.py` as the main
file. Put the same variables in the app's **Secrets** as top-level TOML keys
(`LLM_API_KEY = "..."`). Streamlit passes them to the app as environment
variables, which is where FinPilot reads them.

---

## 6. Guardrails

Full table with evidence: [`docs/guardrails.md`](docs/guardrails.md).

- **In code:**
  - sign-in required;
  - Row Level Security;
  - tools bound to the user;
  - the 1,000-character message limit;
  - at most 8 tool calls and 24 graph steps per question;
  - the peso amount check;
  - calculations done in Python;
  - links and images shown as plain text;
  - fixed error messages;
  - the advice and referral note under the chat;
  - redacted traces;
  - a log line with only the type and time whenever one of these guardrails
    fires.
- **In the prompt:**
  - the scope (finances and FinPilot only);
  - refusals;
  - treating stored text as data;
  - asking for missing details;
  - no investment advice or loan promises;
  - the estimate disclaimer on goal answers.
- **Referral:** a fixed note under the chat: "Estimates for budgeting, not
  professional advice. For investments, debt or taxes, ask a licensed
  adviser. For suspected fraud, contact your bank." The interface shows it
  on every visit; the agent does not decide when to refer.

---

## 7. Results

All results use one test account with two months of data (November and
December 2026) and `gpt-4o-mini`. Each question was run once per evaluation
unless stated otherwise.

### Agent evaluation

Graded PASS / PARTIAL / FAIL on facts, tool use and usefulness, against
answers worked out from the database.

| Run | Prompt | Score | PASS / PARTIAL / FAIL | Evidence |
|---|---|---|---|---|
| Baseline, 24 questions | PROMPT_B | 18/24 (75%) | 18 / 3 / 3 | [agent_evaluation.md](docs/agent_evaluation.md) |
| After fixes, same 24 | PROMPT_D | 23/24 (96%) | 23 / 1 / 0 | [agent_evaluation_after.md](docs/agent_evaluation_after.md) |
| Held-out, 8 new questions | PROMPT_D | 5/8 (62%) | 5 / 3 / 0 | [agent_evaluation_heldout.md](docs/agent_evaluation_heldout.md) |
| **Final agent, same 8 held-out questions** | PROMPT_F | **5/8 (62%)** | 5 / 2 / 1 | [agent_evaluation_heldout_final.md](docs/agent_evaluation_heldout_final.md) |
| Follow-up after the percentage fix: held-out Q5 asked 3 times (not part of the score) | PROMPT_F | 3/3 | 3 / 0 / 0 | [heldout_q5_followup.md](docs/heldout_q5_followup.md) |
| Goal planning, 10 goal questions | PROMPT_F | 7/10 (70%) | 7 / 2 / 1 | [goal_evaluation_results.md](docs/goal_evaluation_results.md) |
| **Final agent, same 24, traced** | PROMPT_F | **22/24 (92%)** | 22 / 2 / 0 | [agent_evaluation_final.md](docs/agent_evaluation_final.md) |
| **Final agent, 6 failure scenarios** | PROMPT_F | **5/6 graceful** after one fix (4/6 before) | 5 / 1 / 0 | [failure_scenarios.md](docs/failure_scenarios.md) |

The 24 questions were used to find the faults that were then fixed, so the
held-out score is the better guide to new questions: 5/8 both times. On the
final agent Q4 improved, while Q5's correct 17.81% got a FAIL because the
amount check read `17.81\%` in a LaTeX formula as pesos and its note showed
"₱17.81". The held-out test found this and it was fixed afterwards; the
official score stays 5/8. In a follow-up check, Q5 asked 3 more times
passed 3 of 3 with no note
([heldout_q5_followup.md](docs/heldout_q5_followup.md)).

### Metrics, baseline against the final agent

| Metric | Baseline | Final |
|---|---|---|
| Tool-selection accuracy | 22/24 (92%) | 24/24 (100%) |
| Task completion rate | 20/24 (83%) | 22/24 (92%) |
| Numerical correctness: answers fully right | 21/24 (88%) | 24/24 (100%) |
| Numerical correctness: amounts backed by the data | 121/123 (98%) | 115/115 (100%) |
| Average response time (median) | 5.2 s (4.3 s) | 5.1 s (4.5 s) |
| Graceful failure rate | not measured | 5/6 (83%) |

What each number means, and all four graded runs:
[evaluation_metrics.md](docs/evaluation_metrics.md). Summary of every
evaluation: [evaluation.md](docs/evaluation.md).

### Other evidence

| Topic | Result | Evidence |
|---|---|---|
| Security tests (access between two real accounts and without login, agent, injection, limits, secrets) | 55/55 | [security_testing.md](docs/security_testing.md) |
| Security before and after the fixes | 48/52 with PROMPT_D → 55/55 after the scope rule, plain-text links, message limit and tool-call cap | [security_before_after.md](docs/security_before_after.md) |
| Prompt comparison (A, B, C on the same 6 questions) | B chosen: fewest tool calls, no factual errors | [evaluation.md](docs/evaluation.md#prompt-comparison), [prompt_comparison_results.md](docs/prompt_comparison_results.md) |
| Improvement iteration | Baseline 18/24 → 23/24 after fixes: calculations moved into Python, amount check, prompt rules | [agent_evaluation_after.md](docs/agent_evaluation_after.md) |
| Debugged failure: an invented ₱30,000 salary | Root cause: the model compared an unsorted list itself; fixed by sorting in code | [debugged_failure_case.md](docs/debugged_failure_case.md) |
| Q2 reproduction with raw tool output | Baseline 0/10 right, current 10/10 | [q2_reproduction.md](docs/q2_reproduction.md) |
| LangSmith traces, redacted | Screenshots (traces expire after 14 days) | [evaluation.md](docs/evaluation.md#final-evaluation), [architecture.md](docs/architecture.md) |
| Unit tests | 221 tests, no network | `tests/` |

---

## 8. Limitations

- **The amount check is strict and narrow.** It flags correct sums and
  averages that no tool returned (for example a correct ₱1,100 category
  total). It cannot tell whether a real amount belongs to the right period
  or transaction.
- **Percentages are not verified.** The held-out test found the amount
  check reading a percentage written as `17.81\%` (LaTeX) as a peso amount
  and showing "₱17.81" in its note. That was fixed afterwards: percentages
  in every written form are now left out of the check, while amounts marked
  with ₱ are always checked. But a wrong percentage is still not caught.
- **Answers vary between runs.** Each graded score comes from one run per
  question. The same agent scored 23/24 and 22/24 on two runs a week apart.
- **"What should I fix" answers are general.** Q23 gets correct figures but
  no targets in every run since PROMPT_D.
- **Goal plans rest on little data.** The test account has one complete
  month, and the goal questions were used for tuning, with no held-out set.
  A wrong label or a missed input can remain in a goal answer's text, though
  the goal card always shows the tool's figures.
- **Advice on one-off purchases is basic.** `plan_goal` works out how long
  to save, the monthly saving for a deadline, a down payment and a loan
  payment. It does not judge whether a purchase is wise, compare options,
  keep an emergency fund aside, or allow for price changes; any saving
  return is used only if you give a rate.
- **A database outage is slow to report** (about 36 s before the agent says
  it cannot get the data).
- **Prompt-only guardrails.** Scope, refusals and resistance to injected
  instructions held in every saved test, but code does not enforce them.
- **The referral is static.** The note under the chat refers users to an
  adviser or their bank, but the agent never decides that a question needs
  one.
- **Narrow data and scope.** PHP only, no bank sync, data by hand or CSV, and
  evaluation on one test account with two months of data.
- **Errors outside the assistant** (for example on a page that saves a
  transaction) can still reach Streamlit's server log with a full traceback.

## 9. Next steps

- A held-out set for goal planning, and repeated runs per question to report
  variance.
- An amount check that accepts sums and averages of tool figures, and a
  check for percentages.
- Answers that refer to a bank or licensed adviser when the question calls
  for it (disputed charges, fraud, investments, debt, tax).
- Concrete targets in "what to fix" answers, from a tool.
- A shorter timeout when Supabase is unreachable.
- Saved conversations, opt-in, with a retention policy.

---

## 10. Repository layout

```text
app/
  Home.py              entry point: navigation, landing page when logged out
  pages/               1_Dashboard, 2_Transactions, 3_Budgets, 4_Assistant
  agent/               graph.py (LangGraph), tools.py, prompts.py, amounts.py,
                       goal_answer.py, tracing.py (redaction)
  services/            Python calculations: transactions, budgets, dashboard,
                       savings, goals, auth
  db/                  Supabase client
  chat.py, events.py   shared chat and error handling, guardrail event log
supabase/schema.sql    tables, checks, indexes, privileges, RLS policies
tests/                 unit tests with a stand-in Supabase and scripted models
scripts/               evaluation, security and connectivity scripts
docs/                  evaluation, guardrails, architecture, design, evidence
```

---

## 11. Credits

- **Built by** James Santos, as an individual capstone project.
- **AI coding tools:** Claude Code (Anthropic) was used throughout, under the
  author's direction, to write and revise code, tests, evaluation scripts
  and documentation, and to run the tests and evaluations.
- **Design guide:** ["unslop"](https://github.com/heydamir/unslop) by Damir
  Sokolovsky, licensed under
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The interface
  follows it. FinPilot's own design rules are in
  [`docs/design.md`](docs/design.md).
- **Hero image** (`app/assets/finpilot_hero.png`): an original illustration
  made with Claude.
- **Libraries and services:**
  - [Streamlit](https://streamlit.io) for the app and hosting
    (Streamlit Community Cloud);
  - [Supabase](https://supabase.com) for Postgres and Auth, through
    `supabase-py`;
  - [LangGraph](https://www.langchain.com/langgraph) and LangChain
    (`langchain-core`, `langchain-openai`) for the agent;
  - the OpenAI Python SDK, used with Vocareum's OpenAI-compatible endpoint;
  - [LangSmith](https://smith.langchain.com) for tracing;
  - [Plotly](https://plotly.com/python/) for the charts;
  - Pydantic, python-dotenv and HTTPX.
- **Model:** `gpt-4o-mini`, accessed through Vocareum.
