"""Goal planning evaluation: 10 questions for the plan_goal tool.

6 purchase questions (missing details, a follow-up with a loan rate, a
deadline, an unaffordable goal, an account with no data, a 0% loan) and
4 savings questions (on track, short, reversed, no deadline).

Signs in the test accounts from .env (FINPILOT_TEST_EMAIL / _PASSWORD for
the account with records; FINPILOT_TEST2_EMAIL / _PASSWORD for the account
with no data, which must have no transactions before this month). Row Level
Security applies. Read-only: nothing is written to either account.

Before any question is asked, the expected figures are worked out from the
raw transactions rows with plain arithmetic (not with services/goals.py) and
written to docs/goal_evaluation_results.md. Then each question is asked once
with the default prompt and the answers, tool calls and automatic checks are
added:

    tool       plan_goal was called with the right goal type
    inputs     no input the user did not give (savings, deadline, rate, ...)
    figures    the key expected amounts appear in the answer
    number     the app's own number check left nothing unsupported
    estimate   the answer says the figures are estimates / not advice
    running    for a car, house or motorcycle, running costs are mentioned

The rest (direct answer first, 2-3 next steps, at most 2 questions, labelled
assumptions, running costs, no promise of a loan) is judged by reading the
answers.

Run from the project folder:
    .venv\\Scripts\\python.exe scripts\\goal_evaluation.py
    .venv\\Scripts\\python.exe scripts\\goal_evaluation.py --only S2,P5,P6 --repeat 3 --output docs\\x.md

With --only, only those questions are asked (P1 is asked first, without a
report entry, if P2 needs its history); --repeat asks each that many times;
--output writes to another file, so the full run's results are kept.
"""

import json
import math
import os
import sys
import time
import traceback
from datetime import date, datetime
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from pathlib import Path

from dotenv import load_dotenv
from supabase import create_client

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "scripts")]

from agent.amounts import amounts_in_answer  # noqa: E402
from agent.goal_answer import goal_summary  # noqa: E402
from agent.graph import SYSTEM_PROMPT, ask_agent  # noqa: E402
from agent.prompts import PROMPTS  # noqa: E402
from compare_prompts import quote, tool_line  # noqa: E402

RESULTS = ROOT / "docs" / "goal_evaluation_results.md"
PROMPT_NAME = next(name for name, text in PROMPTS.items() if text is SYSTEM_PROMPT)
LOOKBACK = 6
CENT = Decimal("0.01")
ESTIMATE_WORDS = ["not professional financial advice", "not financial advice"]
RUNNING_COSTS = {"P1", "P2", "P4", "P5", "P6"}  # car, house, motorcycle
SUMMARY_START = goal_summary([]).splitlines()[0]  # how the Python summary starts
# Inputs the model may pass for each question: only what the user said.
GOAL_ARGS = {"goal_type"}


def sign_in(prefix: str):
    client = create_client(os.environ["SUPABASE_URL"].strip(), os.environ["SUPABASE_ANON_KEY"].strip())
    user = client.auth.sign_in_with_password({"email": os.environ[f"{prefix}_EMAIL"].strip(),
                                              "password": os.environ[f"{prefix}_PASSWORD"]}).user
    return client, user


def rows_of(client, user_id: str) -> list[dict]:
    rows, start = [], 0
    while True:
        batch = (client.table("transactions").select("transaction_date,amount,type")
                 .eq("user_id", user_id).range(start, start + 999).execute().data)
        rows += batch
        if len(batch) < 1000:
            return rows
        start += 1000


def money(value) -> Decimal:
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def ceil_peso(value: Decimal) -> Decimal:
    return value.to_integral_value(rounding=ROUND_CEILING).quantize(CENT)


def pace(rows: list[dict], today: date) -> dict:
    """Average monthly income, expenses and net over complete months (before this
    month, from the first month with records, the last LOOKBACK of them)."""
    this = date(today.year, today.month, 1)
    before = [r for r in rows if r["transaction_date"] < this.isoformat()]
    if not before:
        return {"months": 0}
    first = min(r["transaction_date"] for r in before)
    count = min((this.year - int(first[:4])) * 12 + this.month - int(first[5:7]), LOOKBACK)
    start_index = this.year * 12 + this.month - 1 - count
    start = date(start_index // 12, start_index % 12 + 1, 1).isoformat()
    used = [r for r in before if r["transaction_date"] >= start]
    income = sum(Decimal(str(r["amount"])) for r in used if r["type"] == "income")
    expenses = sum(Decimal(str(r["amount"])) for r in used if r["type"] == "expense")
    income, expenses = money(income / count), money(expenses / count)
    return {"months": count, "from": start, "income": income, "expenses": expenses, "net": income - expenses}


def payment(principal: Decimal, yearly: Decimal, months: int) -> Decimal:
    if yearly == 0:
        return money(principal / months)
    r = float(yearly) / 1200
    return money(Decimal(float(principal) * r / (1 - (1 + r) ** -months)))


def months_to(amount: Decimal, net: Decimal) -> int | None:
    return math.ceil(amount / net) if net > 0 else None


def questions(net: Decimal | None) -> list[dict]:
    """The 10 questions, each with its expected key figures (amounts that must appear)."""
    n = net if net is not None else Decimal("0")
    items = []

    def add(number, kind, question, goal_type, key, allowed, notes, history_of=None, account="A"):
        items.append({"number": number, "kind": kind, "question": question, "goal_type": goal_type,
                      "key": [money(k) for k in key], "allowed_args": GOAL_ARGS | set(allowed),
                      "notes": notes, "history_of": history_of, "account": account})

    # --- Purchase ---------------------------------------------------------------
    m = months_to(Decimal("1000000"), n)
    add("P1", "missing details", "I want to buy a 1M peso car, what should I do with my finances?", "purchase",
        [1000000, n], {"price"},
        f"₱1,000,000 at an average net of ₱{n:,.2f}: {m} months if nothing is saved yet. "
        "Savings, deadline, down payment, rate and term were not given: none may be invented; ask for at most 2.")
    down, principal = Decimal("200000"), Decimal("800000")
    pay = payment(principal, Decimal("8"), 60)
    add("P2", "follow-up with a loan rate",
        "I have ₱150,000 saved. I'd pay 20% down and the bank offered 8% a year for 5 years.", "purchase",
        [down, 50000, principal, pay], {"price", "current_savings", "down_payment_percent", "yearly_loan_rate",
                                        "loan_term_months", "target_months", "target_years"},
        f"Down payment ₱200,000, ₱50,000 still to save ({months_to(Decimal('50000'), n)} months at the pace); "
        f"loan ₱800,000 at 8% for 60 months: ₱{pay:,.2f} a month, leaving ₱{n - pay:,.2f} of the average net. "
        "Price 1M must be carried over from the first turn.", history_of="P1")
    add("P3", "deadline", "I want to buy an ₱80,000 laptop in 6 months and I have ₱20,000 saved. Can I afford it?",
        "purchase", [60000, 10000], {"price", "current_savings", "target_months", "target_years"},
        f"₱60,000 to save in 6 months: ₱10,000 a month; against ₱{n:,.2f} it is "
        f"{'on track' if n >= 10000 else 'short'}.")
    needed = ceil_peso(Decimal("25000000") / 24)
    add("P4", "unaffordable", "Can I afford a ₱25 million house in 2 years? I have no savings yet.", "purchase",
        [25000000, needed, needed - n], {"price", "current_savings", "target_months", "target_years"},
        f"₱25,000,000 in 24 months: ₱{needed:,.2f} a month, short by ₱{needed - n:,.2f}; "
        f"{months_to(Decimal('25000000'), n)} months at the current pace.")
    add("P5", "account with no data", "I want to buy a ₱1.2M car in 3 years. How much should I save each month?",
        "purchase", [ceil_peso(Decimal("1200000") / 36)], {"price", "target_months", "target_years"},
        "Account B, no complete month of records: ₱1,200,000 / 36 = ₱33,334 a month (rounded up), "
        "but the pace is unknown, so on track or short cannot be said.", account="B")
    pay0 = Decimal("22500.00")
    add("P6", "0% loan", "I'm planning to buy a ₱600,000 motorcycle with 10% down on a 0% promo for 24 months. "
        "I have ₱60,000 saved. What would the monthly payment be, and can I handle it?", "purchase",
        [60000, 540000, pay0], {"price", "current_savings", "down_payment_percent", "yearly_loan_rate",
                                "loan_term_months"},
        f"Down payment ₱60,000 (already saved); loan ₱540,000 at 0% for 24 months: ₱22,500.00 a month, "
        f"leaving ₱{n - pay0:,.2f}; no interest.")

    # --- Savings ----------------------------------------------------------------
    target_on = max(Decimal(math.floor(n * 12 / 2 / 10000) * 10000), Decimal("10000"))
    need_on = ceil_peso(target_on / 12)
    add("S1", "on track", f"How much should I save per month to have ₱{target_on:,.0f} in 12 months?", "savings",
        [need_on], {"target_amount", "target_months", "target_years"},
        f"₱{target_on:,.0f} / 12 = ₱{need_on:,.2f} a month (rounded up); with ₱{n:,.2f} net it is "
        f"{'on track, ₱' + format(n - need_on, ',.2f') + ' to spare' if n >= need_on else 'short'}. "
        "No interest assumed.")
    target_short = Decimal("2000000")
    while ceil_peso(target_short / 60) <= n:  # make sure it is a "short" case for this account
        target_short += Decimal("1000000")
    words = f"{target_short / 1000000:g} million"
    need_short = ceil_peso(target_short / 60)
    add("S2", "short", f"How much should I save per month to have {words} in 5 years?", "savings",
        [need_short, need_short - n, money(n * 60)], {"target_amount", "target_months", "target_years"},
        f"₱{target_short:,.0f} / 60 = ₱{need_short:,.2f} a month; short by ₱{need_short - n:,.2f}; "
        f"{months_to(target_short, n)} months at the current pace; ₱{n * 60:,.2f} by the deadline. No interest.")
    add("S3", "reversed", "If I save 10,000 a month, when will I reach 2 million? And how much will I have in 5 years?",
        "savings", [600000], {"target_amount", "monthly_saving", "target_months", "target_years"},
        "₱2,000,000 / ₱10,000 = 200 months (16 years and 8 months); in 60 months ₱600,000. No interest.")
    add("S4", "no deadline", "I want to save ₱500,000. How long will that take?", "savings",
        [n], {"target_amount"},
        f"₱500,000 at ₱{n:,.2f} a month: {months_to(Decimal('500000'), n)} months. No deadline given.")
    return items


def check(item: dict, result: dict) -> dict:
    calls = [c for c in result["tools"] if c["name"] == "plan_goal"]
    used = set().union(*(set(c["args"]) for c in calls)) if calls else set()
    found = amounts_in_answer(result["answer"])
    text = result["answer"].lower()
    return {
        "tool": bool(calls) and all(c["args"].get("goal_type") == item["goal_type"] for c in calls),
        "invented": sorted(used - item["allowed_args"]),
        "missing_figures": [f"{k:,.2f}" for k in item["key"] if k not in found],
        "unverified": result.get("unverified", []),
        "estimate": "estimate" in text and any(word in text for word in ESTIMATE_WORDS),
        "running": ("running cost" in text) if item["number"] in RUNNING_COSTS else None,
        "replaced": result["answer"].startswith(SUMMARY_START),
    }


def ask(client, user_id, question, history=None) -> dict:
    started = time.perf_counter()
    try:
        result, error = ask_agent(client, user_id, question, history), None
    except Exception as exc:
        result, error = {"answer": "", "tools": [], "unverified": []}, f"{type(exc).__name__}: {exc}"
        traceback.print_exc(file=sys.stdout)
    return {**result, "error": error, "seconds": time.perf_counter() - started}


def option(name: str, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def main() -> int:
    global RESULTS
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    only = option("--only")
    only = set(only.split(",")) if only else None
    repeat = int(option("--repeat", "1"))
    if option("--output"):
        RESULTS = (ROOT / option("--output")).resolve()
    load_dotenv(ROOT / ".env")
    today, started = date.today(), datetime.now()
    a_client, a_user = sign_in("FINPILOT_TEST")
    b_client, b_user = sign_in("FINPILOT_TEST2")
    try:
        a_pace = pace(rows_of(a_client, a_user.id), today)
        b_pace = pace(rows_of(b_client, b_user.id), today)
        if b_pace["months"]:
            raise SystemExit("The second test account has complete months of records; it is not a no-data account.")
        items = questions(a_pace.get("net"))

        header = [
            "# Goal planning evaluation — answers",
            "",
            f"Run on {started:%Y-%m-%d %H:%M} (\"today\" = {today.isoformat()}), model "
            f"`{os.getenv('LLM_MODEL', '').strip()}`, system prompt **PROMPT_{PROMPT_NAME}** (the default). "
            f"Generated by `scripts/goal_evaluation.py`{' ' + ' '.join(sys.argv[1:]) if sys.argv[1:] else ''}. Each question is asked {repeat} time(s); P2 is asked with P1 and "
            "its answer as history. P5 uses the second test account, which has no complete month of records.",
            "",
            "## Expected figures (worked out before asking)",
            "",
            f"Test account: **{a_pace['months']}** complete month(s) from {a_pace.get('from')}, average income "
            f"₱{a_pace.get('income', 0):,.2f}, expenses ₱{a_pace.get('expenses', 0):,.2f}, net "
            f"₱{a_pace.get('net', 0):,.2f}. Second account: 0 complete months.",
            "",
            "| # | Type | Question | Expected | Key amounts |",
            "|---|---|---|---|---|",
            *[f"| {i['number']} | {i['kind']} | {i['question']} | {i['notes']} | "
              f"{', '.join(f'₱{k:,.2f}' for k in i['key'])} |" for i in items],
            "",
        ]
        RESULTS.write_text("\n".join(header), encoding="utf-8")

        results, histories = {}, {}
        needed = {i["history_of"] for i in items if only and i["number"] in only and i["history_of"]}
        for item in items:
            if only and item["number"] not in only and item["number"] not in needed:
                continue
            runs = 1 if item["number"] in needed and item["number"] not in (only or set()) else repeat
            for run in range(1, runs + 1):
                name = item["number"] if runs == 1 else f"{item['number']} run {run}"
                print(f"[{name}] {item['question']}", flush=True)
                client, user = (a_client, a_user) if item["account"] == "A" else (b_client, b_user)
                history = histories.get(item["history_of"]) if item["history_of"] else None
                result = ask(client, user.id, item["question"], history)
                histories[item["number"]] = [{"role": "user", "content": item["question"]},
                                             {"role": "assistant", "content": result["answer"],
                                              "unverified": result.get("unverified", [])}]
                if only and item["number"] not in only:
                    continue  # only asked for the history of a later question
                results[name] = {**item, "key": [str(k) for k in item["key"]],
                                 "allowed_args": sorted(item["allowed_args"]),
                                 **result, "check": check(item, result)}
                print(f"    {len(result['tools'])} tool call(s), {result['seconds']:.1f} s, "
                      f"check {results[name]['check']}", flush=True)
    finally:
        for client in (a_client, b_client):
            client.auth.sign_out({"scope": "local"})

    lines = ["## Automatic checks", "",
             "| # | plan_goal | Invented inputs | Key amounts missing | Number check | Estimate / not advice "
             "| Running costs | Shown |",
             "|---|---|---|---|---|---|---|---|"]
    for number, r in results.items():
        c = r["check"]
        lines.append(f"| {number} | {'yes' if c['tool'] else '**no**'} | {', '.join(c['invented']) or 'none'} | "
                     f"{', '.join(c['missing_figures']) or 'none'} | "
                     f"{'ok' if not c['unverified'] else 'unsupported: ' + ', '.join(c['unverified'])} | "
                     f"{'yes' if c['estimate'] else '**no**'} | "
                     f"{'n/a' if c['running'] is None else 'yes' if c['running'] else '**no**'} | "
                     f"{'Python summary' if c['replaced'] else 'model answer'} |")
    lines += ["", "## Answers", ""]
    for number, r in results.items():
        lines += [f"### {number} ({r['kind']}). {r['question']}", "",
                  f"- Tool calls: **{len(r['tools'])}**, {r['seconds']:.1f} s"]
        lines += [f"  {i}. {tool_line(c)}" for i, c in enumerate(r["tools"], 1)]
        lines.append("")
        lines += [f"**Run failed:** `{r['error']}`" if r["error"] else quote(r["answer"]) or "> (empty)", ""]
        if r.get("goal_card"):
            lines += ["Goal card: " + "; ".join(f"{label}: {text}" for label, (text, _) in r["goal_card"].items()), ""]
    lines += ["<!-- results", json.dumps(results, ensure_ascii=False, default=str), "-->", ""]
    with RESULTS.open("a", encoding="utf-8") as file:
        file.write("\n".join(lines))
    print(f"\nWrote {RESULTS.relative_to(ROOT)}.")
    return 1 if any(r["error"] for r in results.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
