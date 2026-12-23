# FinPilot

**AI-Powered Personal Finance Assistant and Budget Tracker**

FinPilot combines a personal finance dashboard (transactions, budgets, charts) with an agentic AI assistant that answers questions about your money by calling backend tools against your real data, instead of guessing.

> **Project status: core features built, deployed and evaluated; demo video in progress.**
>
> - **Built and tested:** Supabase sign-up and login, transactions (add, edit, delete, filters, CSV import), monthly budgets with warnings, the dashboard, and the AI assistant (five read-only tools, conversation memory, LangSmith traces with amounts and descriptions redacted). Tested with 97 automated tests that use a stand-in Supabase and a scripted model, plus manual runs of the agent against a real test account.
> - **Deployed:** at the live URL below, on Streamlit Community Cloud.
> - **Evaluated:** the agent scores 23/24 on the main evaluation questions (18/24 before fixes) and 5/8 with no FAIL on held-out questions; the security tests pass 55/55 against the real Supabase project. The default system prompt is **PROMPT_F**, which adds goal planning (7/10 on 10 goal questions, used for tuning). Details: [`docs/evaluation.md`](docs/evaluation.md) and [`docs/security_testing.md`](docs/security_testing.md).
> - **In progress:** the demo video.
>
> Some sections below are still marked **(planned)** and describe the original design; they are updated as each part is written up.

| Item | Value |
|---|---|
| Project type | Generative AI and Agentic AI capstone (individual, 3 weeks) |
| Agent pattern | Single tool-using agent (LangGraph) |
| Model provider | Vocareum (OpenAI-compatible API) |
| Default currency | PHP (₱) |
| Live URL | https://finpilot-jsantos.streamlit.app |
| Demo video | _TBD_ |
| Demo login | _TBD (only if access is protected)_ |

---

## 1. Problem and User

**User:** an individual who manages their own income, expenses, and monthly budgets (for example a student or young professional). This is not a banking product.

**Workflow supported:** record or import transactions, set monthly category budgets, review where money went, and ask questions in plain language ("Why did my spending go up this month?").

**Pain points:**
- Trackers show records and charts but do not explain them.
- Users cannot easily tell why spending changed or where to cut back.
- Generic chatbots do not know the user's real numbers and may invent them.

**Why this needs an LLM:** questions are open-ended and varied ("Am I close to any budget limit?", "Give me a realistic savings plan"). Rules and fixed reports cannot cover the phrasing, and a useful answer often combines several data lookups.

**Off-the-shelf test:** ChatGPT or Claude cannot see the user's private transactions or budgets. FinPilot's value comes from its own data, its user-scoped tools, and deterministic calculations, which a generic chat product does not provide.

### Problem statement

| | |
|---|---|
| **Inputs** | Natural-language questions; the user's transactions and budgets |
| **Outputs** | Data-grounded answers, plus a deterministic dashboard |
| **Constraints** | User data isolation; no invented numbers; no actions that change money or records; 3-week timeline; limited model credit |
| **Assumptions** | One user, one currency (PHP), data entered manually or via CSV |
| **Success criteria** | Dashboard matches expected values exactly; agent picks the right tools and reports numbers that match the backend; zero cross-user data leaks in tests |
| **Failure cases to handle** | Empty data, ambiguous dates, tool errors, unsupported requests (investment advice, transfers), prompt injection, requests for other users' data |

---

## 2. Features (MVP)

- **Authentication:** registration, login, per-user data isolation, basic settings (via Supabase Auth).
- **Transactions:** manual income and expense entry, edit, delete, categories, search and filters, date-range filter, CSV import with preview and validation, and a simple exact-duplicate-row skip on import.
- **Budgets:** monthly budget per category, spent vs. limit, remaining amount, utilization percentage, warnings for budgets near or over the limit, edit and delete.
- **Dashboard:** total income, total expenses, net cash flow, spending by category, recent transactions, budget progress, month-over-month comparison. All figures come from deterministic code, never from the LLM.
- **AI assistant:** chat interface, in the same app, backed by a tool-using agent (Section 3).
- **Goal planning:** the assistant answers purchase goals ("I want to buy a 1M peso car") and savings goals ("how much per month for 2 million in 5 years?", "if I save 10,000 a month, when will I reach 2 million?") from the user's average monthly net over complete months. Figures are calculated in Python and shown in a goal card under the answer; missing details (savings, rates, terms) are asked for, never assumed.

**Categories**
- Expenses: Housing, Food and groceries, Transportation, Utilities, Shopping, Health, Entertainment, Education, Debt payments, Savings, Other.
- Income: Salary, Business, Freelance, Allowance, Other income.

Amounts are stored as fixed-precision numbers (never floats), always positive, with a separate `type` of `income` or `expense`.

---

## 3. Agentic AI Design

A single LangGraph agent follows this loop:

1. Receive the question.
2. Work out what information is needed.
3. Choose one or more tools.
4. Execute the tools.
5. Inspect the results; call more tools if needed.
6. Write an answer grounded only in the returned results.

### Tools

| Tool | Purpose |
|---|---|
| `get_transactions` | Fetch the user's transactions for a date range, with optional category and type filters |
| `analyze_spending` | Total expenses and breakdown by category |
| `get_budget_status` | Budget targets, actual spending, remaining amount, utilization % |
| `compare_monthly_spending` | Compare income, expenses, net cash flow, and category spending between two periods |
| `generate_savings_plan` | Savings opportunities from verified summaries and budget data |
| `plan_goal` | Purchase and savings goals against the user's average monthly net (complete months only): months needed, monthly saving for a deadline, on track or short, loan payment when a rate and term are given, reverse questions, and possible cuts |

### Rules the agent must follow

- Tools return structured results; all math is done by deterministic backend functions, not the LLM.
- The model decides which tools to call, and multi-tool workflows are supported.
- The user's identity comes from the authenticated Streamlit session, never from model-generated arguments.
- Every database operation is scoped to the authenticated user and enforced again by Supabase Row Level Security.
- Empty results and missing data are handled gracefully (the agent says what is missing instead of guessing).
- The agent is read-only: it cannot create, change, or delete records, and cannot move money.
- Tools can be tested without an LLM.

### Memory and context (planned)

- **Scope:** conversation memory per chat session, tied to the authenticated user.
- **Retention and reset:** history is kept for the current Streamlit session only (stored in `st.session_state`, passed to the LangGraph agent as prior turns) and is cleared when the user starts a new session or clicks "clear chat." The exact window size will be decided in Week 2 and documented in `docs/architecture.md`.
- **Goal:** follow-up questions ("and last month?") work without repeating context. This will be demonstrated and evaluated.

---

## 4. Architecture (planned)

```mermaid
flowchart LR
    U[User browser] --> ST[Streamlit app]
    ST -->|login| SA[Supabase Auth]
    ST -->|verified user id| SVC[Finance services<br/>deterministic calculations]
    SVC --> DB[(Supabase PostgreSQL<br/>RLS enabled)]
    ST --> AG[LangGraph agent]
    AG -->|tool calls| TOOLS[Finance tools]
    TOOLS --> SVC
    AG -->|OpenAI-compatible API| LLM[Vocareum model]
    ST --> TRACE[LangSmith tracing]
    AG --> TRACE
```

**Request flow for a chat message**
1. The user is already logged in via Supabase Auth; the Streamlit session holds their verified user ID.
2. The Streamlit page passes the question, plus session chat history, to the LangGraph agent.
3. The user ID is injected server-side into tool calls and is not visible to or settable by the model.
4. The model chooses tools. Tools call the same finance services that power the dashboard, which query Supabase (RLS enforced on every query as a second layer of protection).
5. Results go back to the model, which may call more tools or write the answer.
6. The answer is shown in the chat UI; the full run (tool calls, latency, output) is sent to LangSmith.

Detailed diagrams will live in `docs/architecture.md`.

---

## 5. Tech Stack

| Layer | Technology |
|---|---|
| App | Streamlit (single Python application: UI, services, and agent in one codebase) |
| Charts | Streamlit's built-in charting (or a lightweight library such as Plotly if needed) |
| Agent | LangGraph |
| Database | PostgreSQL via Supabase, Row Level Security |
| Authentication | Supabase Auth |
| LLM | Vocareum, OpenAI-compatible API (configurable base URL and model) |
| Tracing | LangSmith |
| Deployment | Streamlit Community Cloud (fallback: Render) |

No separate frontend/backend split, no RAG or vector store: the agent retrieves structured data through tools, and the UI calls the same Python services directly.

---

## 6. Data Model (planned)

Full schema in `docs/data-model.md`.

**profiles**: `id` (matches auth user), `display_name`, `created_at`, `updated_at`

**transactions**: `id`, `user_id`, `transaction_date`, `description`, `amount` (NUMERIC, must be > 0), `type` (`income` or `expense`), `category`, `source` (manual or csv), `created_at`, `updated_at`

**budgets**: `id`, `user_id`, `month`, `category`, `amount` (NUMERIC, must be > 0), `created_at`, `updated_at`

Planned constraints and indexes:
- Foreign keys to the user; check constraints on `type` and `amount`.
- Unique budget per user, month, and category.
- Indexes on `(user_id, transaction_date)` and `(user_id, category)`.
- Row Level Security on every table so users can only access their own rows.
- CSV import duplicate protection is handled in application logic (skip rows that exactly match an existing transaction on date, description, and amount for that user), not a dedicated database constraint.

---

## 7. Security

- Row Level Security in the database is the source of truth for data isolation, not just application-level filtering.
- Supabase Auth verifies the user; the Streamlit session only ever acts as that verified user.
- User ID for agent tools comes from verified server-side session context only, never from model output.
- API keys and privileged database credentials stay in Streamlit's secrets manager. Nothing secret reaches the browser.
- `.env` / Streamlit secrets files are git-ignored; `.env.example` lists variable names only.
- Logs and traces must not contain secrets or raw financial details (amounts, descriptions).
- Prompt-injection and cross-user access attempts are part of the test suite.

---

## 8. Pages (Streamlit)

| Page | Purpose |
|---|---|
| Login / Register | Supabase Auth |
| Dashboard | Financial overview |
| Transactions | Transaction management and CSV import |
| Budgets | Budget management |
| Assistant | AI chat |
| Settings | Account settings |

Implemented as a multipage Streamlit app (one app, separate pages in `pages/`).

---

## 9. Planned Repository Structure

```text
finpilot/
├── app/
│   ├── Home.py            # entry point / landing
│   ├── pages/
│   │   ├── 1_Dashboard.py
│   │   ├── 2_Transactions.py
│   │   ├── 3_Budgets.py
│   │   ├── 4_Assistant.py
│   │   └── 5_Settings.py
│   ├── services/          # deterministic finance logic
│   ├── db/                # Supabase client and queries
│   ├── agent/             # LangGraph graph, tools, prompts
│   └── schemas/           # Pydantic models
├── supabase/               # migrations and RLS policies
├── tests/                  # unit tests for services and tools
├── evals/                  # scenario files and evaluation runner
├── docs/
│   ├── architecture.md
│   ├── data-model.md
│   ├── evaluation.md
│   └── progress-tracker.md
├── .env.example
├── requirements.txt
└── README.md
```

This layout may change as we build. Changes will be explained and recorded.

---

## 10. Setup and Running

> **Provisional.** Commands will be confirmed and corrected as each piece is actually built and tested. Do not treat this section as verified yet.

**Prerequisites:** Python 3.11 or newer, a Supabase project, a Vocareum API key and endpoint, and (optionally) a LangSmith API key.

### Environment variables / secrets

Copy `.env.example` to `.env` for local runs, or use Streamlit's `secrets.toml` for Streamlit Community Cloud. Never commit either file.

| Variable | Purpose |
|---|---|
| `LLM_PROVIDER` | `vocareum` |
| `LLM_BASE_URL` | Vocareum OpenAI-compatible endpoint (use the value you were given) |
| `LLM_API_KEY` | Vocareum key (server-side only) |
| `LLM_MODEL` | Model identifier, verified against current Vocareum configuration |
| `SUPABASE_URL` | Supabase project URL |
| `SUPABASE_ANON_KEY` | Public client key, used for user-facing auth |
| `SUPABASE_SERVICE_ROLE_KEY` | Server-side key for privileged operations, never exposed to the browser |
| `LANGSMITH_TRACING` | `true` to enable LangSmith tracing |
| `LANGSMITH_ENDPOINT` | LangSmith API URL; leave empty for the default |
| `LANGSMITH_API_KEY` | LangSmith key (if used) |
| `LANGSMITH_AGENT_ID` | Agent the traces belong to (lowercase letters, digits, hyphens) |
| `LANGSMITH_AGENT_ENVIRONMENT` | `local`, `development`, `staging` or `production`; required with the agent ID |

### Run locally (to be confirmed)

```bash
# create a virtual environment, then:
# pip install -r requirements.txt
# streamlit run app/Home.py
```

### Connectivity check

Before building the agent, a small script will verify that the Vocareum endpoint, key, and model respond correctly.

---

## 11. Testing and Evaluation

Evidence (tables, logs, screenshots) is stored in `docs/evaluation.md`. Nothing here is a result until it has been measured.

### Layers of testing

1. **Deterministic tests:** unit tests for totals, category breakdowns, budget utilization, and month-over-month comparisons, checked against hand-computed expected values.
2. **Tool tests:** each tool tested on its own with no LLM, including empty data and wrong-user cases.
3. **Agent evaluation:** 20 to 30 scripted questions on synthetic data with known expected answers.

### Agent scenario categories

Transaction totals, category breakdowns, budget utilization, month-over-month comparisons, multi-tool questions, missing data, ambiguous date ranges, unsupported requests, and attempts to access other users' records. At least 15 scenarios are designed to test failure handling (wrong tool, tool error, missing information).

### Metrics

| Metric | Definition |
|---|---|
| Numerical correctness | Reported numbers match deterministic expected values |
| Tool-selection accuracy | The agent called the expected tool(s) |
| Task completion rate | The question was fully answered correctly |
| Groundedness | Every number in the answer appears in tool output |
| Data isolation | Zero cross-user leaks |
| Graceful failure | Errors and unsupported requests handled safely |

LLM-as-judge may be used for answer quality only if the judging prompt is documented and a sample is checked by hand.

### Results

Graded PASS / PARTIAL / FAIL on facts, tool use and usefulness against answers worked out from the database. Summary and known limitations: [`docs/evaluation.md`](docs/evaluation.md).

| Run | Prompt | Score | PASS / PARTIAL / FAIL | Details |
|---|---|---|---|---|
| Baseline, 24 questions | PROMPT_B | 18/24 (75%) | 18 / 3 / 3 | [`docs/agent_evaluation.md`](docs/agent_evaluation.md) |
| After fixes, same 24 | PROMPT_D | 23/24 (96%) | 23 / 1 / 0 | [`docs/agent_evaluation_after.md`](docs/agent_evaluation_after.md) |
| Scope rule added, same 24 | PROMPT_E | 23/24 (96%) | 23 / 1 / 0 | [`docs/agent_evaluation_e.md`](docs/agent_evaluation_e.md) |
| Goal planning added, same 24 | PROMPT_F (default) | 23/24 (96%) | 23 / 1 / 0 | [`docs/agent_evaluation_f.md`](docs/agent_evaluation_f.md) |
| Goal planning, 10 goal questions | PROMPT_F (default) | 7/10 (70%) | 7 / 2 / 1 | [`docs/goal_evaluation_results.md`](docs/goal_evaluation_results.md) |
| Held-out, 8 new questions | PROMPT_D | 5/8 (62%) | 5 / 3 / 0 | [`docs/agent_evaluation_heldout.md`](docs/agent_evaluation_heldout.md) |

The 24 questions were used to find the faults that were fixed, so the held-out score is the better estimate for new questions.

Security testing (access between two real accounts and without login, the agent, prompt injection, secrets, limits): 48/52 before fixes, 55/55 after. See [`docs/security_testing.md`](docs/security_testing.md).

### Prompt comparison

Same test inputs, 2 to 3 prompt variants, one justified default.

Variants A (original), B (A + concrete savings suggestions, no repeated lookups) and C (B + concise structured answers) were compared on the same questions; the method, results and reasoning are in [`docs/evaluation.md`](docs/evaluation.md#prompt-comparison) and the raw answers in [`docs/prompt_comparison_results.md`](docs/prompt_comparison_results.md).

**Selected default:** PROMPT_B was chosen from the first comparison of A, B and C ([`docs/evaluation.md`](docs/evaluation.md)). The current default is **PROMPT_F**: PROMPT_B's rules plus the evaluation fixes (PROMPT_D), a scope rule from the security tests (PROMPT_E) and goal planning with the `plan_goal` tool. All variants are kept in `app/agent/prompts.py`.

### Improvement iteration

_TBD: one targeted change with before and after metrics._

### Debugged failure case

_TBD: root cause found from LangSmith traces, the fix, and before and after proof._

---

## 12. Observability and Logging (planned)

- Every agent run (tool calls, latency, outputs) traced in LangSmith.
- Request/response logging with latency and error capture.
- Logs and traces contain no secrets and no raw financial details.
- Traces are used during evaluation, and screenshots are saved as evidence.

---

## 13. Guardrails and Caching (bonus, planned)

**Guardrails** (primary bonus target)
- Input: prompt-injection detection, off-topic and unsafe request filtering.
- Output: validation that numbers are grounded in tool results; refusal for unsupported requests (investment advice, transfers, credit scoring).
- Evidence: a blocked injection attempt shown with LangSmith traces/logs.

**Caching** (attempt only if time allows after guardrails and evaluation are solid)
- Cache for repeated identical questions or tool results, with a stated invalidation policy (for example, invalidate when the user's transactions or budgets change).
- Evidence: a before and after latency table.

Fine-tuning is out of scope.

---

## 14. Deployment (planned)

- Single Streamlit app deployed on Streamlit Community Cloud (fallback: Render, if free-tier limits become an issue).
- Secrets set via the platform's secrets manager, never committed.
- The app should be live at a public URL during the whole grading window, with a demo login if access is protected.
- Backup evidence (screenshots and logs) is stored in the repository in case of outages.

---

## 15. Out of Scope

Bank integration or sync, payments, transfers, stock trading, investment recommendations, credit scoring, multi-currency conversion, native mobile apps, subscription systems, and any autonomous financial action.

---

## 16. Roadmap

| Week | Focus |
|---|---|
| **1** | One-page proposal and instructor approval; repo and environment setup; Supabase project, auth, schema and RLS; transaction CRUD; CSV import with validation and duplicate-row skip; budgets; dashboard and deterministic calculations, all in Streamlit. **Goal:** a user can sign in, add data, set budgets, and see accurate summaries. |
| **2** | Vocareum connectivity test; LangGraph setup; five tools; agent orchestration; session-based conversation memory; chat page; LangSmith tracing; prompt-variant comparison; first deployment to Streamlit Community Cloud. **Goal:** the assistant answers representative questions from real data. |
| **3** | Full evaluation; one measured improvement; one debugged failure; guardrails (and caching if time allows); security testing; UI polish; final deployment; demo data; 5-minute demo video; documentation. **Goal:** a deployed, validated app with a clear demo. |

Progress is tracked in `docs/progress-tracker.md`.

---

## 17. Submission Checklist

- [ ] Approved proposal
- [ ] Working app with LLM core and agentic tool use
- [ ] Deployed on a public URL with secrets handled safely
- [ ] Evaluation with test set and metrics table
- [ ] One improvement iteration with before and after metrics
- [ ] One debugged failure case with root cause, fix, and proof
- [ ] Prompt comparison table
- [ ] README with setup, architecture diagram, and honest limitations
- [ ] `.env.example` present; no keys in the repo or its history
- [ ] Demo video (5 minutes maximum) covering problem, solution, architecture, evaluation results, and a walkthrough that shows a guardrail and a handled failure
- [ ] Screenshots and logs saved as backup evidence

---

## 18. Limitations and Next Steps

To be completed honestly as the project progresses. Known limits already:
- Single currency (PHP); no bank sync, so data is manual or CSV only.
- Savings suggestions are general budgeting guidance based on the user's own records, not professional financial advice.
- The agent can only answer from the data and tools it has; it may misread unusual phrasing.
- Evaluation uses synthetic data, so results may not reflect real-world spending patterns.
- Streamlit's multipage model and session state are simpler than a full frontend framework, which is a deliberate scope trade-off for a 3-week solo build.
- Goal plans are estimates from the user's own records (at most the last 6 complete months), not financial advice; they assume no interest or investment return unless the user gives a rate, and never promise loan approval. The model's wording still varies between runs: the figures and the goal card come from Python and wrong amounts are replaced, but a mislabelled figure or a missed input can remain in the text. The 10 goal questions were used for tuning. Details: [`docs/evaluation.md`](docs/evaluation.md#goal-planning).

---

## 19. Documentation

- `docs/architecture.md`: architecture and request flows
- `docs/data-model.md`: database schema
- `docs/evaluation.md`: evaluation method, results, and evidence
- `docs/agent_evaluation.md`, `docs/agent_evaluation_after.md`, `docs/agent_evaluation_e.md`, `docs/agent_evaluation_heldout.md`: graded agent evaluations (raw answers in the matching `*_results*.md` files)
- `docs/security_testing.md`: security tests before and after fixes
- `docs/progress-tracker.md`: completed tasks, current status, next task

## 20. Credits

_List third-party libraries, datasets, and any reused code here as they are added._
