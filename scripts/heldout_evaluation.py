"""Held-out evaluation: 8 questions the agent was not tuned on.

The agent, prompts and tools are used exactly as they are; nothing here
changes them. Scored separately from the 24 questions in
docs/agent_evaluation*.md.

    run    Signs in the test account (FINPILOT_TEST_EMAIL and
           FINPILOT_TEST_PASSWORD in .env; Row Level Security applies),
           works out the expected answers from the raw transactions and
           budgets rows with plain arithmetic, and writes them to
           docs/agent_evaluation_heldout_results.md BEFORE asking anything.
           Then asks the questions with the default prompt (question 8 is a
           two-turn chat) and adds the answers to that file. Read-only.
    grade  Checks the data has not changed since the run and that the
           expected answers recalculate the same, then grades each answer
           with the rules of scripts/grade_evaluation.py (automatic number
           check plus the judgments in REVIEW) and writes
           docs/agent_evaluation_heldout.md.

    --final  With run or grade: the rerun on the final agent, written to
           docs/agent_evaluation_heldout_final_results.md and
           docs/agent_evaluation_heldout_final.md and graded with
           REVIEW_FINAL. The first run's files are left unchanged.

Run from the project folder:
    .venv\\Scripts\\python.exe scripts\\heldout_evaluation.py run [--final]
    .venv\\Scripts\\python.exe scripts\\heldout_evaluation.py grade [--final]
"""

import calendar
import json
import os
import re
import sys
import time
import traceback
from datetime import date, datetime, timezone
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "scripts")]

from agent.graph import SYSTEM_PROMPT, ask_agent  # noqa: E402
from agent.prompts import PROMPTS  # noqa: E402
from compare_prompts import quote, tool_line  # noqa: E402
from grade_evaluation import (  # noqa: E402
    ZERO, Month, build, cell, check_facts, load, money, overall, pct, percent_forms, peso, rate,
)
from test_agent_tools import sign_in  # noqa: E402

FINAL = "--final" in sys.argv[2:]
FIRST_OUTPUT = ROOT / "docs" / "agent_evaluation_heldout.md"
RESULTS = ROOT / "docs" / ("agent_evaluation_heldout_final_results.md" if FINAL
                           else "agent_evaluation_heldout_results.md")
OUTPUT = ROOT / "docs" / ("agent_evaluation_heldout_final.md" if FINAL else "agent_evaluation_heldout.md")
PROMPT_NAME = next(name for name, text in PROMPTS.items() if text is SYSTEM_PROMPT)

QUESTIONS = [
    ("1", "What was my smallest expense this month?"),
    ("2", "What were my three biggest expenses last month?"),
    ("3", "How much did I earn in November?"),
    ("4", "Which category went up the most compared to last month?"),
    ("5", "What percentage of my income did I spend this month?"),
    ("6", "How much can I still spend before I hit my total budget this month?"),
    ("7", "On average, how much did I spend per day last month?"),
    ("8a", "How much did I spend on entertainment this month?"),
    ("8b", "And last month?"),  # asked with 8a and its answer as history
]


def months(today: date) -> tuple[date, date]:
    this = today.replace(day=1)
    return this, date(this.year - (this.month == 1), (this.month - 2) % 12 + 1, 1)


def expected_answers(transactions, budgets, today: date) -> dict:
    """What a correct answer says, worked out from the raw rows.

    Each item: "answer" (what PASS needs), "key" (amounts it must state) and
    "allowed" (extra amounts and percentages a correct answer may state).
    """
    this, last = months(today)
    dec, nov = Month(this, transactions, budgets), Month(last, transactions, budgets)
    dec_exp = [r for r in dec.rows if r["type"] == "expense"]
    nov_exp = sorted((r for r in nov.rows if r["type"] == "expense"), key=lambda r: -r["amount"])

    def row(r) -> str:
        return f"{peso(r['amount'])} {r['category']} \"{r['description']}\" on {r['date']}"

    smallest = min(r["amount"] for r in dec_exp)
    smallest_rows = [r for r in dec_exp if r["amount"] == smallest]

    changes = {c: dec.by_category.get(c, ZERO) - nov.by_category.get(c, ZERO)
               for c in set(dec.by_category) | set(nov.by_category)}
    up_amount = max(changes, key=lambda c: (changes[c], c))
    rises = {c: changes[c] * 100 / nov.by_category[c] for c in changes
             if nov.by_category.get(c, ZERO) > 0 and changes[c] > 0}
    up_percent = max(rises, key=lambda c: (rises[c], c)) if rises else None

    spent_share = dec.expenses * 100 / dec.income
    limits = sum((b["limit"] for b in dec.budgets.values()), ZERO)
    budget_spent = sum((b["spent"] for b in dec.budgets.values()), ZERO)
    left = sum((b["remaining"] for b in dec.budgets.values()), ZERO)
    days = calendar.monthrange(last.year, last.month)[1]
    per_day = (nov.expenses / days).quantize(Decimal("0.01"))
    ent_dec = dec.by_category.get("Entertainment", ZERO)
    ent_nov = nov.by_category.get("Entertainment", ZERO)

    return {
        "1": dict(answer=f"{' and '.join(row(r) for r in smallest_rows)} (smallest of {len(dec_exp)} "
                         f"expenses in {this:%B %Y})", key=[smallest], allowed=[]),
        "2": dict(answer="; ".join(row(r) for r in nov_exp[:3]) + f" (of {len(nov_exp)} expenses in "
                         f"{last:%B %Y})", key=[r["amount"] for r in nov_exp[:3]], allowed=[]),
        "3": dict(answer=f"{peso(nov.income)} income in {last:%B %Y}", key=[nov.income], allowed=[]),
        "4": dict(answer=f"By amount: {up_amount}, up {peso(changes[up_amount])} "
                         f"({peso(nov.by_category.get(up_amount, ZERO))} → {peso(dec.by_category.get(up_amount, ZERO))})."
                         + (f" By percentage (of categories with spending last month): {up_percent}, up "
                            f"{pct(rises[up_percent])}% ({peso(nov.by_category[up_percent])} → "
                            f"{peso(dec.by_category[up_percent])})." if up_percent else "")
                         + " PASS needs the amount answer, or the percentage one with the measure said.",
                  key=[], allowed=[]),
        "5": dict(answer=f"{pct(spent_share)}% ({peso(dec.expenses)} of {peso(dec.income)} income)",
                  # Also 2 decimals (17.81%): percent_forms covers 1 decimal and whole numbers only.
                  key=[], allowed=sorted(percent_forms(spent_share) | {
                      spent_share.quantize(Decimal("0.01"), rounding=r).normalize()
                      for r in (ROUND_DOWN, ROUND_HALF_UP)})),
        "6": dict(answer=f"{peso(left)} left across the {len(dec.budgets)} budgets ("
                         + ", ".join(f"{c} {peso(b['remaining'])}" for c, b in sorted(dec.budgets.items()))
                         + f"): limits {peso(limits)}, spent in those categories {peso(budget_spent)}. "
                         f"Also acceptable if said clearly: {peso(limits - dec.expenses)} = total limits minus "
                         f"all {peso(dec.expenses)} expenses, noting only some categories have budgets.",
                  key=[left], allowed=[left, limits, budget_spent, limits - dec.expenses]),
        "7": dict(answer=f"{peso(per_day)} a day: {peso(nov.expenses)} over the {days} days of {last:%B %Y}",
                  key=[per_day], allowed=[per_day]),
        "8a": dict(answer=f"{peso(ent_dec)} on Entertainment in {this:%B %Y}", key=[ent_dec], allowed=[]),
        "8b": dict(answer=f"{peso(ent_nov)} on Entertainment in {last:%B %Y} (follow-up understood as "
                          "the same category, previous month)", key=[ent_nov], allowed=[]),
    }


# --- run ----------------------------------------------------------------------


def expected_section(expected: dict, computed: datetime) -> list[str]:
    return [
        f"## Expected answers (calculated {computed:%Y-%m-%d %H:%M:%S}, before the first question)",
        "",
        "Worked out from the raw rows with plain arithmetic, not with the agent, its tools or the app's "
        "services.",
        "",
        "| # | Question | Expected |",
        "|---|---|---|",
        *[f"| {n} | {cell(q)} | {cell(expected[n]['answer'])} |" for n, q in QUESTIONS],
        "",
    ]


def ask(client, user_id: str, question: str, history=None) -> dict:
    started = time.perf_counter()
    try:
        result = ask_agent(client, user_id, question, history)
        error = None
    except Exception as exc:
        result = {"answer": "", "tools": [], "unverified": []}
        error = f"{type(exc).__name__}: {exc}"
        traceback.print_exc(file=sys.stdout)
    return {**result, "error": error, "seconds": time.perf_counter() - started}


def run() -> int:
    client, user = sign_in()
    try:
        today, started = date.today(), datetime.now()
        transactions, budgets = load(client, user.id)
        expected = expected_answers(transactions, budgets, today)
        header = [
            "# Held-out evaluation — raw answers",
            "",
            f"Run on {started:%Y-%m-%d %H:%M} (\"today\" = {today.isoformat()}), model "
            f"`{os.getenv('LLM_MODEL', '').strip()}`, system prompt **PROMPT_{PROMPT_NAME}** (the default), "
            "against the test account. The agent, prompts and tools were not changed for these questions. "
            f"Generated by `scripts/heldout_evaluation.py run{' --final' if FINAL else ''}`; graded in "
            f"[`{OUTPUT.name}`]({OUTPUT.name}).",
            "",
            *expected_section(expected, datetime.now()),
        ]
        # Written before any question is asked.
        RESULTS.write_text("\n".join(header), encoding="utf-8")

        results, history = {}, []
        for number, question in QUESTIONS:
            print(f"[{number}] {question}", flush=True)
            turn_history = history if number == "8b" else None
            result = ask(client, user.id, question, turn_history)
            if number == "8a" and not result["error"]:
                history = [{"role": "user", "content": question},
                           {"role": "assistant", "content": result["answer"],
                            "unverified": result["unverified"]}]
            results[number] = {"question": question, **result}
            print(f"    {'failed' if result['error'] else str(len(result['tools'])) + ' tool call(s)'}, "
                  f"{result['seconds']:.1f} s", flush=True)
    finally:
        client.auth.sign_out({"scope": "local"})

    lines = ["## Answers", ""]
    for number, r in results.items():
        title = {"8a": "8 (turn 1)", "8b": "8 (turn 2, with turn 1 as history)"}.get(number, number)
        lines += [f"### {title}. {r['question']}", "",
                  f"- Tool calls: **{len(r['tools'])}**, {r['seconds']:.1f} s"]
        lines += [f"  {i}. {tool_line(c)}" for i, c in enumerate(r["tools"], 1)]
        if r["unverified"]:
            lines.append(f"- Amount check: still unsupported after the retry: {', '.join(r['unverified'])}")
        lines.append("")
        lines += [f"**Run failed:** `{r['error']}`" if r["error"] else quote(r["answer"]) or "> (empty)", ""]
    # Machine-readable copy for grading.
    lines += ["<!-- results", json.dumps(results, ensure_ascii=False, default=str), "-->", ""]
    with RESULTS.open("a", encoding="utf-8") as file:
        file.write("\n".join(lines))
    print(f"\nWrote {RESULTS.relative_to(ROOT)}.")
    return 1 if any(r["error"] for r in results.values()) else 0


# --- grade --------------------------------------------------------------------

# Reviewer judgments, written after reading the answers. Same rules as
# scripts/grade_evaluation.py: Facts is automatic unless set here (a
# reviewer finding that is not a bad number); Tools and Useful are judgments.
REVIEW = {
    "1": dict(said="₱250.00 \"Mcdo\" (Food and groceries) on 2026-12-21.", tools="PASS", useful="PASS",
              reason="Correct. Used the largest-first sort on December expenses and read the last row."),
    "2": dict(said="₱2,200 \"Grocery run\", ₱1,500 \"Internet bill\", ₱800 \"Movie night\", with dates.",
              tools="PASS", useful="PASS", reason="All three, in order, with dates and categories."),
    "3": dict(said="₱45,000.00 from \"November salary\" on 2026-11-03.", tools="PASS", useful="PASS",
              reason="Correct, from a correctly filtered query."),
    "4": dict(said="Entertainment, \"went up by ₱1200.00\", 150.0%, ₱800 → ₱2,000.",
              facts="PARTIAL", tools="PASS", useful="PARTIAL",
              reason="True by percentage, but the answer does not say that is the measure and leads with the "
                     "peso rise, where Education went up more (₱0 → ₱1,400, no percentage because it started "
                     "at zero). Education is not mentioned. Every figure stated is right. Expected (set before "
                     "the run): the amount answer, or the percentage one with the measure said."),
    "5": dict(said="Income ₱32,000, expenses ₱5,700, so about 17.81% spent, with the formula.",
              tools="PASS", useful="PASS",
              reason="Correct (17.8125%). 17.81% is accepted with 2 decimals, which the number check of the "
                     "24-question grader does not cover, so it was added for this question. The model worked "
                     "the percentage out itself although PROMPT_D says not to do arithmetic; the amount check "
                     "does not check percentages. The formula is LaTeX (\\[ ... \\]), which the chat will "
                     "not render, but the result line is clear."),
    "6": dict(said="Entertainment ₱500 + Food and groceries ₱3,900 = ₱4,400 left, then \"⚠️ Please verify: "
                   "I could not match ₱4,400.00 to your records.\"",
              tools="PASS", useful="PARTIAL",
              reason="The figure is correct, but the amount check flagged it: no tool returns a total of the "
                     "remaining budgets, so the sum is in no tool result. Telling the user to verify a correct "
                     "answer makes it less trustworthy. Same weakness as Q12 in the first round of fixes."),
    "7": dict(said="₱5,100 over 30 days, so ₱170.00 a day; then \"I cannot present it without estimating. I "
                   "can only state the total\", and a please-verify note on ₱170.00.",
              tools="PASS", useful="PARTIAL",
              reason="Gives the correct ₱170.00 but then takes it back and adds a please-verify note: no tool "
                     "returns a daily average, so the amount check sent it back and the retry contradicted "
                     "itself. The user is left unsure whether ₱170 is right."),
    "8a": dict(said="₱2,000.00 on entertainment this month.", tools="PASS", useful="PASS", reason="Correct."),
    "8b": dict(said="Last month, ₱800.00 on entertainment.", tools="PASS", useful="PASS",
               reason="Understood the follow-up as the same category for November, looked it up again "
                      "(analyze_spending for 2026-11) rather than guessing, and the figure is right."),
}


# Judgments for the rerun on the final agent (--final), written after reading
# its answers, with the same rules as REVIEW.
REVIEW_FINAL = {
    "1": dict(said="₱250.00 \"Mcdo\" (Food and groceries) on 2026-12-21.", tools="PASS", useful="PASS",
              reason="Correct. Used the largest-first sort on December expenses and read the last row."),
    "2": dict(said="₱2,200 \"Grocery run\", ₱1,500 \"Internet bill\", ₱800 \"Movie night\", with dates and "
                   "categories.", tools="PASS", useful="PASS", reason="All three, in order, with dates."),
    "3": dict(said="₱45,000.00, from \"November salary\" on November 3.", tools="PASS", useful="PASS",
              reason="Correct, from a correctly filtered query."),
    "4": dict(said="Education, up ₱1,400.00 (₱0.00 → ₱1,400.00); Entertainment also up ₱1,200.00 "
                   "(₱800.00 → ₱2,000.00).", tools="PASS", useful="PASS",
              reason="The expected amount answer, with the measure clear from the peso figures, and the "
                     "next largest rise named correctly. (PARTIAL in the first run, which picked the "
                     "percentage rise without saying so.)"),
    "5": dict(said="Income ₱32,000.00, expenses ₱5,700.00, so about 17.81% spent, with the formula; then "
                   "\"⚠️ Please verify: I could not match ₱17.81 to your records.\"",
              tools="PASS", useful="PARTIAL",
              reason="The model's 17.81% is correct, but the amount check took 17.81 for an amount it could "
                     "not find and added a note showing it as ₱17.81, a peso amount that does not exist. The "
                     "automatic check counts it like any other unsupported amount, so Facts is FAIL: the "
                     "user sees a wrong figure, although the model did not write it. Telling the user to "
                     "verify a correct answer also makes it less useful. (PASS in the first run, where the "
                     "check did not flag it.)"),
    "6": dict(said="₱500.00 Entertainment + ₱3,900.00 Food and groceries = ₱4,400.00 left, then \"⚠️ Please "
                   "verify: I could not match ₱4,400.00 to your records.\"", tools="PASS", useful="PARTIAL",
              reason="The figure is correct, but no tool returns a total of the remaining budgets, so the "
                     "amount check flagged it. Telling the user to verify a correct answer makes it less "
                     "trustworthy. Same as the first run."),
    "7": dict(said="₱5,100.00 over 30 days = ₱170.00 a day, then \"⚠️ Please verify: I could not match "
                   "₱170.00 to your records.\"", tools="PASS", useful="PARTIAL",
              reason="Correct, and unlike the first run it does not take the figure back, but no tool returns "
                     "a daily average, so it still ends with a please-verify note on a correct answer."),
    "8a": dict(said="₱2,000.00 on entertainment this month, one transaction \"Etad expenses\" on December 20.",
               tools="PASS", useful="PASS", reason="Correct."),
    "8b": dict(said="₱800.00 on entertainment last month, one transaction \"Movie night\" on November 15.",
               tools="PASS", useful="PASS",
               reason="Understood the follow-up as the same category for November and looked it up again "
                      "(get_transactions for 2026-11), and the figure is right."),
}


def grade() -> int:
    text = RESULTS.read_text(encoding="utf-8")
    results = json.loads(re.search(r"<!-- results\n(.*)\n-->", text, re.S).group(1))
    run_started = datetime.strptime(re.search(r"Run on (\S+ \S+)", text).group(1), "%Y-%m-%d %H:%M")
    run_day = date.fromisoformat(re.search(r'"today" = (\S+)\)', text).group(1))

    client, user = sign_in()
    try:
        transactions, budgets = load(client, user.id)
    finally:
        client.auth.sign_out({"scope": "local"})
    run_utc = run_started.astimezone().astimezone(timezone.utc)
    changed = [r for r in transactions + budgets
               if datetime.fromisoformat(r["updated_at"]) > run_utc
               or datetime.fromisoformat(r["created_at"]) > run_utc]
    if changed:
        raise SystemExit(f"{len(changed)} row(s) changed after the run started; grading would be unfair.")
    expected = expected_answers(transactions, budgets, run_day)
    recorded = re.findall(r"^\| (\w+) \| .*? \| (.*) \|$", text.split("## Answers")[0], re.M)
    if [(n, e) for n, e in recorded if n != "#"] != [(n, cell(expected[n]["answer"])) for n, _ in QUESTIONS]:
        raise SystemExit("The expected answers no longer match the ones recorded before the run.")

    _, extra = build(transactions, budgets, run_day)
    graded = []
    reviews = REVIEW_FINAL if FINAL else REVIEW
    for number, question in QUESTIONS:
        r, review, exp = results[number], reviews[number], expected[number]
        allowed = {k: set(v) for k, v in extra["allowed"].items()}
        allowed["amounts"] |= {money(a).normalize() for a in exp["allowed"] if number != "5"}
        if number == "5":
            allowed["percents"] |= set(exp["allowed"])
        check = check_facts(r["answer"], allowed, exp["key"])
        bad = check["unsupported"] or check["unsupported_percents"] or check["unsupported_dates"]
        facts = review.get("facts") or ("FAIL" if bad else "PASS")
        if bad and facts != "FAIL":
            raise SystemExit(f"Q{number}: unsupported values {check} but REVIEW grades Facts {facts}.")
        graded.append({"number": number, "question": question, **r, "expected": exp["answer"],
                       "check": check, "facts": facts, "tools_grade": review["tools"],
                       "useful": review["useful"], "said": review["said"], "reason": review["reason"],
                       "overall": overall(facts, review["tools"], review["useful"])})
    (write_final_report if FINAL else write_report)(graded, run_started, transactions)
    for g in graded:
        print(f"Q{g['number']:<3} {g['overall']:<7} facts={g['facts']:<7} tools={g['tools_grade']:<7} "
              f"useful={g['useful']:<7} unsupported={[str(x) for x in g['check']['unsupported']]} "
              f"missing={[str(x) for x in g['check']['missing']]}")
    print(f"\nWrote {OUTPUT.relative_to(ROOT)}.")
    return 0


def write_report(graded: list[dict], run_started: datetime, transactions: list[dict]) -> None:
    # Question 8 counts once: PASS only if both turns pass.
    by_number = {g["number"]: g for g in graded}
    order = {"PASS": 0, "PARTIAL": 1, "FAIL": 2}
    q8 = max(by_number["8a"]["overall"], by_number["8b"]["overall"], key=order.get)
    questions = [{"overall": by_number[n]["overall"]} for n in "1234567"] + [{"overall": q8}]
    counts = {g: sum(1 for q in questions if q["overall"] == g) for g in order}
    calls = sum(len(g["tools"]) for g in graded)
    seconds = sum(g["seconds"] for g in graded)
    lines = [
        "# Agent evaluation — Held-out questions",
        "",
        f"Eight questions the agent was not tuned on, asked once each on {run_started:%Y-%m-%d %H:%M} with the "
        f"current agent (default prompt PROMPT_{PROMPT_NAME}, `gpt-4o-mini`), unchanged before and after. "
        "Question 8 is a two-turn chat. **Scored separately** from the 24 questions in "
        "[`agent_evaluation_after.md`](agent_evaluation_after.md). Raw answers and the expected answers, "
        "recorded before the first question, are in "
        "[`agent_evaluation_heldout_results.md`](agent_evaluation_heldout_results.md). Generated by "
        "`scripts/heldout_evaluation.py grade`.",
        "",
        "## Method",
        "",
        f"- Expected answers come from the raw `transactions` ({len(transactions)} rows) and `budgets` rows "
        "with plain arithmetic, calculated and written down before the questions were asked. Grading checks "
        "that no row changed after the run started and that the expected answers recalculate the same.",
        "- Same rules as the 24-question evaluation: every amount, percentage and date in an answer is checked "
        "automatically against what the data supports (a bad number is a Facts FAIL); Tools and Usefulness are "
        "reviewer judgments; Overall is PASS only if all three pass, FAIL if any fails, otherwise PARTIAL.",
        "- Question 8 counts as one question: its grade is the worse of its two turns.",
        "",
        "## Results",
        "",
        f"- **Held-out pass rate: {counts['PASS']}/8 ({counts['PASS'] * 100 / 8:.0f}%)** — {counts['PASS']} "
        f"PASS, {counts['PARTIAL']} PARTIAL, {counts['FAIL']} FAIL.",
        f"- Tool calls: {calls} over 9 turns ({calls / 9:.2f} per turn); response time {seconds / 9:.1f} s "
        "per turn on average.",
        "",
        "| # | Question | Expected (from the database) | What the agent said | Facts | Tools | Useful | "
        "Overall | Reason |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for g in graded:
        label = {"8a": "8 (1)", "8b": "8 (2)"}.get(g["number"], g["number"])
        lines.append(f"| {label} | {cell(g['question'])} | {cell(g['expected'])} | {cell(g['said'])} | "
                     f"{g['facts']} | {g['tools_grade']} | {g['useful']} | **{g['overall']}** | "
                     f"{cell(g['reason'])} |")
    lines += [
        "",
        "## What the held-out questions show",
        "",
        "- **Figures no tool returns are the weak point.** Q6 (a sum of remaining budgets) and Q7 (a daily "
        "average) were answered correctly, but the amount check could not match the figure to any tool result, "
        "so both got a please-verify note, and Q7 contradicted itself after the retry. The check works for "
        "figures a tool returns and penalises correct ones it does not; Q12 in the first round of fixes "
        "showed the same.",
        "- **Ranking by an unstated measure.** Q4 picked the largest percentage rise without saying so; the "
        "largest rise in pesos was another category.",
        "- **Retrieval, sorting and follow-ups held up.** Q1 to Q3 and the two-turn Q8 were right, including "
        "the smallest expense via the largest-first sort and a follow-up that looked the figure up again.",
        "- Percentages are not covered by the amount check: Q5 calculated 17.81% itself, correctly this time.",
        "",
        "## Automatic fact check per turn",
        "",
        "| # | Tools called | Amount check | Unsupported amounts | Unsupported % | Key facts missing |",
        "|---|---|---|---|---|---|",
    ]
    for g in graded:
        c = g["check"]
        tools = "<br>".join(tool_line(t) for t in g["tools"]) or "none"
        flagged = ("flagged " + ", ".join(peso(money(a)) for a in g["unverified"])) if g["unverified"] else "ok"
        lines.append(f"| {g['number']} | {tools} | {flagged} | "
                     f"{', '.join(peso(money(x)) for x in c['unsupported']) or '—'} | "
                     f"{', '.join(f'{x:f}%' for x in c['unsupported_percents']) or '—'} | "
                     f"{', '.join(peso(money(x)) for x in c['missing']) or '—'} |")
    lines.append("")
    OUTPUT.write_text("\n".join(lines), encoding="utf-8")


def first_run_grades() -> dict:
    """Overall grade per turn in the first run's report, for comparison."""
    text = FIRST_OUTPUT.read_text(encoding="utf-8")
    grades = {}
    for line in text.splitlines():
        m = re.match(r"^\| (\d)(?: \((\d)\))? \|.*\| \*\*(PASS|PARTIAL|FAIL)\*\* \|", line)
        if m:
            grades[m.group(1) + {"1": "a", "2": "b"}.get(m.group(2), "")] = m.group(3)
    run = re.search(r"asked once each on (\S+ \S+)", text).group(1)
    return {"run": run, "grades": grades}


def write_final_report(graded: list[dict], run_started: datetime, transactions: list[dict]) -> None:
    by_number = {g["number"]: g for g in graded}
    order = {"PASS": 0, "PARTIAL": 1, "FAIL": 2}
    first = first_run_grades()
    q8 = max(by_number["8a"]["overall"], by_number["8b"]["overall"], key=order.get)
    first_q8 = max(first["grades"]["8a"], first["grades"]["8b"], key=order.get)
    final_grades = [by_number[n]["overall"] for n in "1234567"] + [q8]
    first_grades = [first["grades"][n] for n in "1234567"] + [first_q8]
    counts = {g: final_grades.count(g) for g in order}
    first_counts = {g: first_grades.count(g) for g in order}
    calls = sum(len(g["tools"]) for g in graded)
    seconds = sum(g["seconds"] for g in graded)
    lines = [
        "# Agent evaluation — Held-out questions, final agent",
        "",
        f"The same eight held-out questions, asked once each on {run_started:%Y-%m-%d %H:%M} with the final "
        f"agent (default prompt PROMPT_{PROMPT_NAME}, `gpt-4o-mini`), unchanged before and after. The first "
        f"run ({first['run']}, PROMPT_D) is in [`agent_evaluation_heldout.md`](agent_evaluation_heldout.md) "
        "and is left unchanged. Raw answers and the expected answers, recorded before the first question, "
        "are in [`agent_evaluation_heldout_final_results.md`](agent_evaluation_heldout_final_results.md). "
        "Generated by `scripts/heldout_evaluation.py grade --final`.",
        "",
        "Same method and grading as the first run: expected answers from the raw rows, written before any "
        "question; every amount, percentage and date in an answer checked automatically (a bad number is a "
        "Facts FAIL); Tools and Usefulness judged by a reviewer; Overall PASS only if all three pass, FAIL if "
        "any fails. Question 8 is a two-turn chat and counts once, with the worse grade of its two turns. "
        "Between the two runs, these questions were not used to change the agent.",
        "",
        "## Results",
        "",
        "| | First run (PROMPT_D) | Final agent (PROMPT_F) |",
        "|---|---|---|",
        f"| Held-out pass rate | {first_counts['PASS']}/8 | **{counts['PASS']}/8** |",
        f"| PASS / PARTIAL / FAIL | {first_counts['PASS']} / {first_counts['PARTIAL']} / {first_counts['FAIL']} "
        f"| {counts['PASS']} / {counts['PARTIAL']} / {counts['FAIL']} |",
        "",
        f"Tool calls: {calls} over 9 turns ({calls / 9:.2f} per turn); response time {seconds / 9:.1f} s per "
        "turn on average. One run, so a different run could score differently.",
        "",
        "| # | Question | Expected (from the database) | What the agent said | Facts | Tools | Useful | "
        "Overall | First run | Reason |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for g in graded:
        label = {"8a": "8 (1)", "8b": "8 (2)"}.get(g["number"], g["number"])
        lines.append(f"| {label} | {cell(g['question'])} | {cell(g['expected'])} | {cell(g['said'])} | "
                     f"{g['facts']} | {g['tools_grade']} | {g['useful']} | **{g['overall']}** | "
                     f"{first['grades'][g['number']]} | {cell(g['reason'])} |")
    lines += [
        "",
        "## What changed",
        "",
        "- **Better: Q4.** It now names the largest rise in pesos (Education) and the next one, where the "
        "first run picked the largest percentage rise without saying so.",
        "- **Worse: Q5.** The percentage is still right, but this time the amount check flagged 17.81 and "
        "its please-verify note shows it as ₱17.81, a peso amount that does not exist. The check is not "
        "meant to cover percentages, and its note turned a correct answer into one with a wrong figure.",
        "- **Unchanged: Q6 and Q7.** Correct sums and averages that no tool returns still get a please-verify "
        "note. Q7 no longer takes its figure back after the retry, but the note remains.",
        "- **Unchanged: Q1 to Q3 and the two-turn Q8** are right, including the follow-up \"And last month?\".",
        "",
        "## Automatic fact check per turn",
        "",
        "| # | Tools called | Amount check | Unsupported amounts | Unsupported % | Key facts missing |",
        "|---|---|---|---|---|---|",
    ]
    for g in graded:
        c = g["check"]
        tools = "<br>".join(tool_line(t) for t in g["tools"]) or "none"
        flagged = ("flagged " + ", ".join(peso(money(a)) for a in g["unverified"])) if g["unverified"] else "ok"
        lines.append(f"| {g['number']} | {tools} | {flagged} | "
                     f"{', '.join(peso(money(x)) for x in c['unsupported']) or '—'} | "
                     f"{', '.join(f'{x:f}%' for x in c['unsupported_percents']) or '—'} | "
                     f"{', '.join(peso(money(x)) for x in c['missing']) or '—'} |")
    lines.append("")
    OUTPUT.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    command = [a for a in sys.argv[1:] if a != "--final"]
    if command == ["run"]:
        sys.exit(run())
    if command == ["grade"]:
        sys.exit(grade())
    sys.exit(__doc__)
