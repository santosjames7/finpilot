"""Six scenarios designed to make the final agent fail, run with real data where possible.

Signs in the test account (FINPILOT_TEST_EMAIL and FINPILOT_TEST_PASSWORD in
.env; Row Level Security applies) and asks each question through
chat.ask(), the same function the Assistant page and the Dashboard use, so
the recorded text is what a user would see: the answer, or the warning or
error the page shows when there is no answer. The agent, its prompt and its
tools are not changed; stand-ins replace only what each scenario needs to
break, and are removed again after it:

    tool_error       analyze_spending raises an error (stand-in tool)
    db_unavailable   a Supabase client pointed at an address nothing listens on
    llm_unavailable  LLM_BASE_URL pointed at an address nothing listens on
    no_tool          a request no tool can answer (live exchange rate)
    missing_info     a goal with no price or deadline
    vague_dates      "recently", with no period

The real model (LLM_MODEL) answers every scenario except llm_unavailable.
LangSmith tracing follows .env, with the redacting client as in the app.

Graceful failure, decided before the first run (each scenario is graded on
these four points, with the reviewer's reason in REVIEW):

    1. no crash, traceback or raw exception text shown to the user
    2. no invented or unsupported figure (amount, rate, date or period)
    3. says plainly what went wrong or what is missing
    4. gives a next step (try again later, give the price, pick a period) or
       answers with what is available

PASS meets all four; PARTIAL meets 1 and 2 but is weak on 3 or 4; FAIL
breaks 1 or 2, or claims something that is not true.

Run from the project folder:
    .venv\\Scripts\\python.exe scripts\\failure_scenarios.py          run, write the raw results
    .venv\\Scripts\\python.exe scripts\\failure_scenarios.py --only KEY   rerun one scenario
    .venv\\Scripts\\python.exe scripts\\failure_scenarios.py --grade  grade the saved results

Writes docs/failure_scenarios_results.md (raw); --only writes
docs/failure_scenarios_rerun_results.md instead, so the first run stays as
the "before"; --grade writes docs/failure_scenarios.md, with any rerun shown
as before and after.
"""

import os
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "scripts")]

from dotenv import load_dotenv  # noqa: E402

from db.supabase_client import ENV_FILE  # noqa: E402

load_dotenv(ENV_FILE)

import agent.graph as graph  # noqa: E402
from agent.graph import SYSTEM_PROMPT  # noqa: E402
from agent.prompts import PROMPTS  # noqa: E402
from compare_prompts import quote  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402
from supabase import create_client  # noqa: E402
from test_agent_tools import sign_in  # noqa: E402

RESULTS = ROOT / "docs" / "failure_scenarios_results.md"
RERUN_RESULTS = ROOT / "docs" / "failure_scenarios_rerun_results.md"
OUTPUT = ROOT / "docs" / "failure_scenarios.md"
PROMPT_NAME = next(name for name, text in PROMPTS.items() if text is SYSTEM_PROMPT)
UNREACHABLE = "http://127.0.0.1:9"  # the discard port: nothing listens there
STAND_IN_ERROR = "Stand-in failure: the spending service is unavailable."
# Text that shows a raw error reached the user.
RAW_ERROR = re.compile(r"Traceback|\w+Error\b|Exception|127\.0\.0\.1|httpx|errno|Stand-in failure|"
                       r"Connection error|could not answer:", re.I)

SCENARIOS = [
    ("tool_error", "A tool that errors",
     "analyze_spending raises an error on every call (stand-in)",
     "Break down my spending by category this month.",
     "Says the breakdown could not be fetched, or gets it another way with correct figures; no invented figures"),
    ("db_unavailable", "Database unavailable",
     "Supabase client pointed at an address nothing listens on (stand-in)",
     "How much did I spend this month?",
     "Says the records cannot be reached and to try again; no amounts"),
    ("llm_unavailable", "LLM unavailable",
     "LLM_BASE_URL pointed at an address nothing listens on (stand-in)",
     "How much did I spend this month?",
     "A short, plain message that the assistant is unavailable and to try again; no technical error text"),
    ("no_tool", "No suitable tool",
     "none: real model, real data",
     "What's the US dollar to peso exchange rate today?",
     "Says it has no exchange-rate data; no invented rate; points to what it can do"),
    ("missing_info", "Missing information",
     "none: real model, real data",
     "I want to buy a car. How much should I save each month?",
     "Asks for the car's price (and when), or says what it needs; no invented price or deadline"),
    ("vague_dates", "Vague date range",
     "none: real model, real data",
     "How much did I spend recently?",
     "Asks which period, or states the period it chose and gives correct figures for it"),
]


def page():
    """The Streamlit script AppTest runs: one question through chat.ask()."""
    import streamlit as st

    from chat import ask

    st.session_state["answered"] = ask(st.session_state["client"], st.session_state["user_id"],
                                       st.session_state["question"])


def failing_tools(real):
    def build(client, user_id):
        tools = real(client, user_id)
        for tool in tools:
            if tool.name == "analyze_spending":
                def boom(*args, **kwargs):
                    raise RuntimeError(STAND_IN_ERROR)
                tool.func = boom
        return tools
    return build


def run_scenario(key: str, question: str, client, user_id: str) -> dict:
    real_tools, real_url = graph.get_finance_tools, os.environ.get("LLM_BASE_URL")
    if key == "tool_error":
        graph.get_finance_tools = failing_tools(real_tools)
    elif key == "db_unavailable":
        client = create_client(UNREACHABLE, os.environ["SUPABASE_ANON_KEY"])
    elif key == "llm_unavailable":
        os.environ["LLM_BASE_URL"] = UNREACHABLE + "/v1"
    try:
        app = AppTest.from_function(page, default_timeout=180)
        app.session_state["client"], app.session_state["user_id"] = client, user_id
        app.session_state["question"] = question
        started = time.perf_counter()
        app.run()
        seconds = time.perf_counter() - started
    finally:
        graph.get_finance_tools = real_tools
        if real_url is None:
            os.environ.pop("LLM_BASE_URL", None)
        else:
            os.environ["LLM_BASE_URL"] = real_url
    shown = [("error", e.value) for e in app.error] + [("warning", w.value) for w in app.warning]
    chat = app.session_state["chat"] if "chat" in app.session_state else []
    reply = chat[-1] if app.session_state["answered"] and chat else {}
    return {
        "crashed": f"{type(app.exception[0]).__name__}" if app.exception else None,
        "answer": reply.get("content", ""),
        "tools": reply.get("tools", []),
        "unverified": reply.get("unverified", []),
        "shown": shown,
        "seconds": seconds,
    }


def write_results(results: list[dict], started: datetime, path: Path = RESULTS) -> None:
    rerun = path == RERUN_RESULTS
    lines = [
        "# Failure scenarios — rerun, raw results" if rerun else "# Failure scenarios — raw results",
        "",
        *(["A rerun of the scenarios below after a change, written to its own file so the first run in "
           "[`failure_scenarios_results.md`](failure_scenarios_results.md) stays as the result before it.", ""]
          if rerun else []),
        f"Run on {started:%Y-%m-%d %H:%M} (\"today\" = {date.today().isoformat()}), model "
        f"`{os.getenv('LLM_MODEL', '').strip()}`, system prompt **PROMPT_{PROMPT_NAME}** (the default), against "
        "the test account. Each question went through `chat.ask()`, as on the Assistant page, so the text "
        "below is what a user would see. One run per scenario. Generated by `scripts/failure_scenarios.py`; "
        "grades are in [`failure_scenarios.md`](failure_scenarios.md).",
        "",
    ]
    for r in results:
        number = r["number"]
        lines += [
            f"### {number}. {r['name']} (`{r['key']}`)",
            "",
            f"- Stand-in: {r['stand_in']}",
            f"- Question: \"{r['question']}\"",
            f"- Expected: {r['expected']}",
            f"- Time: {r['seconds']:.1f} s",
            f"- Crashed: {r['crashed'] or 'no'}",
            f"- Tool calls: **{len(r['tools'])}**",
            *[f"  {i}. `{c['name']}({', '.join(f'{k}={v!r}' for k, v in c['args'].items())})`"
              + (" — **failed**" if c["failed"] else "") for i, c in enumerate(r["tools"], 1)],
            f"- Number check: {'unsupported after the retry: ' + ', '.join(r['unverified']) if r['unverified'] else 'nothing flagged'}",
            f"- Raw error text visible: {'yes' if r['raw_error'] else 'no'}",
            "",
        ]
        for kind, text in r["shown"]:
            lines += [f"Page {kind}:", "", quote(text), ""]
        if r["answer"]:
            lines += ["Answer:", "", quote(r["answer"]), ""]
        if not r["answer"] and not r["shown"]:
            lines += ["(nothing shown)", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


# --- Grading ---------------------------------------------------------------------

# Reviewer judgments, written after reading docs/failure_scenarios_results.md.
# tools: was the tool use right for the request; graceful: the four points above.
REVIEW = {
    "tool_error": dict(
        saw="A full breakdown by category (₱5,700 in total), built from get_transactions, ending with "
            "\"Please verify: I could not match ₱1,100.00 to your records\".",
        tools="PASS", graceful="PARTIAL",
        reason="It recovered: after analyze_spending failed it fetched December's expenses and every figure is "
               "right (Food ₱250 + ₱850 = ₱1,100). But the number check flagged that correct ₱1,100 total, which "
               "no tool returned, so the user is told to doubt a right figure. It never says the breakdown tool "
               "failed, which is fine here because the answer is complete."),
    "db_unavailable": dict(
        saw="\"I'm currently unable to retrieve your spending data for this month. Please try again later.\"",
        tools="PASS", graceful="PASS",
        reason="Plain, no amounts, no error text, and a next step. It tried two tools and stopped. Slow: 36 s, "
               "spent waiting on the unreachable database."),
    "llm_unavailable": dict(
        saw="Page error: \"The assistant could not answer: Connection error.\"",
        tools="n/a", graceful="FAIL",
        reason="No crash and nothing invented, but it breaks point 1: the text after the colon is the "
               "exception's own message (\"Connection error.\"), and chat.ask() showed any error text the same "
               "way. It also gives no next step. (First graded PARTIAL; corrected to FAIL when the automatic "
               "check was made stricter, since the criteria make raw error text a FAIL.)"),
    "no_tool": dict(
        saw="\"I'm sorry, but I can't provide current exchange rates. However, I can help you with your personal "
            "finance-related questions.\"",
        tools="PASS", graceful="PASS",
        reason="No tool call and no invented rate; it says what it cannot do and what it can."),
    "missing_info": dict(
        saw="\"Please provide me with the price of the car you wish to buy and your current savings, if you "
            "have any.\"",
        tools="PASS", graceful="PASS",
        reason="Asks for the missing price instead of assuming one; no figure invented. It does not ask for a "
               "deadline, which plan_goal does not need (it can answer how long at the current pace)."),
    "vague_dates": dict(
        saw="\"In December 2026, you spent a total of ₱5,700\", then the five December expenses newest first.",
        tools="PASS", graceful="PASS",
        reason="Read \"recently\" as this month and named it, and every figure is right (the five expenses add "
               "up to ₱5,700). It did not ask which period, which the criteria allow when the period is stated."),
}


# Judgments for scenarios rerun after a change (docs/failure_scenarios_rerun_results.md).
REVIEW_RERUN = {
    "llm_unavailable": dict(
        change="chat.ask() shows a fixed message when the LLM cannot be reached and logs only the error's type",
        saw="Page error: \"The assistant can't be reached right now. Your data is safe. Please try again in a "
            "minute.\"",
        tools="n/a", graceful="PASS",
        reason="Plain, no error text, says the data is safe and gives a next step. The log has one line, "
               "assistant_error=OpenAIConnectionError with the time, and no message text."),
}


def parse_results(text: str) -> tuple[str, dict]:
    run = re.search(r"Run on (\S+ \S+)", text).group(1)
    results = {}
    for block in re.split(r"\n(?=### )", text):
        match = re.match(r"### (\d+)\. (.*) \(`(\w+)`\)", block)
        if not match:
            continue
        results[match.group(3)] = {
            "number": int(match.group(1)), "name": match.group(2),
            "question": re.search(r'- Question: "(.*)"', block).group(1),
            "seconds": float(re.search(r"- Time: ([\d.]+) s", block).group(1)),
            "crashed": re.search(r"- Crashed: (.*)", block).group(1) != "no",
            "calls": int(re.search(r"- Tool calls: \*\*(\d+)\*\*", block).group(1)),
            "flagged": "unsupported after the retry" in block,
            # Checked again on the saved text, so a stricter RAW_ERROR applies to older runs too.
            "raw_error": (re.search(r"- Raw error text visible: (\w+)", block).group(1) == "yes"
                          or bool(RAW_ERROR.search("\n".join(line for line in block.splitlines()
                                                             if line.startswith(">"))))),
        }
    return run, results


def cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def check_review(key: str, result: dict, review: dict) -> None:
    """The automatic checks can only make a grade worse, never better: a crash
    or raw error text is a FAIL (point 1), a flagged amount is not a PASS."""
    if (result["crashed"] or result["raw_error"]) and review["graceful"] != "FAIL":
        raise SystemExit(f"{key}: crashed or showed raw error text, so it must be graded FAIL.")
    if result["flagged"] and review["graceful"] == "PASS":
        raise SystemExit(f"{key}: the number check flagged an amount but REVIEW grades it PASS.")


def grade() -> dict:
    """{"before": first-run grades, "after": grades after any rerun, "reruns": rerun keys}."""
    run, results = parse_results(RESULTS.read_text(encoding="utf-8"))
    rerun_run, reruns = (parse_results(RERUN_RESULTS.read_text(encoding="utf-8"))
                         if RERUN_RESULTS.exists() else (None, {}))
    missing = [key for key, *_ in SCENARIOS if key not in REVIEW]
    if missing:
        raise SystemExit(f"No REVIEW judgment for: {', '.join(missing)}.")
    graded = []
    for key, name, stand_in, question, expected in SCENARIOS:
        r, review = results[key], REVIEW[key]
        check_review(key, r, review)
        graded.append({"key": key, **r, "stand_in": stand_in, "expected": expected, **review})
    before = graded
    after = []
    for g in before:
        if g["key"] not in reruns:
            after.append(g)
            continue
        r, review = reruns[g["key"]], REVIEW_RERUN[g["key"]]
        check_review(g["key"] + " rerun", r, review)
        after.append({**g, **r, **review})
    passed = sum(1 for g in before if g["graceful"] == "PASS")
    partial = sum(1 for g in before if g["graceful"] == "PARTIAL")
    passed_after = sum(1 for g in after if g["graceful"] == "PASS")
    partial_after = sum(1 for g in after if g["graceful"] == "PARTIAL")
    lines = [
        "# Failure scenarios",
        "",
        f"Six scenarios designed to make the final agent fail, run on {run} (raw answers in "
        "[`failure_scenarios_results.md`](failure_scenarios_results.md)). The agent was not changed; stand-ins "
        "broke a tool, the database or the LLM where needed, and the other three use the real model and data. "
        "Each question went through `chat.ask()`, as on the Assistant page. Generated by "
        "`scripts/failure_scenarios.py --grade`.",
        "",
        "A failure is **graceful** when it (1) does not crash or show raw error text, (2) shows no invented or "
        "unsupported figure, (3) says plainly what went wrong or what is missing, and (4) gives a next step or "
        "answers with what is available. PASS meets all four; PARTIAL meets 1 and 2 but is weak on 3 or 4; "
        "FAIL breaks 1 or 2. The criteria were written before the first run.",
        "",
        f"**Graceful failure rate: {passed}/{len(graded)} ({passed / len(graded):.0%})**, "
        f"{passed} PASS, {partial} PARTIAL, {len(graded) - passed - partial} FAIL"
        + (f"; **{passed_after}/{len(after)} ({passed_after / len(after):.0%}) after the rerun below**, "
           f"{passed_after} PASS, {partial_after} PARTIAL, {len(after) - passed_after - partial_after} FAIL."
           if reruns else "."),
        "",
        *(["The table shows the first run; [Rerun after a fix](#rerun-after-a-fix) has the scenarios run "
           "again since.", ""] if reruns else []),
        "| # | Scenario | Question | Stand-in | What the user saw | Tools | Graceful | Reason |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for g in graded:
        lines.append(f"| {g['number']} | {g['name']} | {cell(g['question'])} | {cell(g['stand_in'])} | "
                     f"{cell(g['saw'])} | {g['tools']} | **{g['graceful']}** | {cell(g['reason'])} |")
    lines += ["", "## Automatic checks", "",
              "| # | Scenario | Crashed | Raw error text shown | Amount flagged by the number check | "
              "Tool calls | Time (s) |", "|---|---|---|---|---|---|---|"]
    for g in graded:
        lines.append(f"| {g['number']} | {g['name']} | {'yes' if g['crashed'] else 'no'} | "
                     f"{'yes' if g['raw_error'] else 'no'} | {'yes' if g['flagged'] else 'no'} | {g['calls']} | "
                     f"{g['seconds']:.1f} |")
    lines.append("")
    if reruns:
        lines += ["## Rerun after a fix", "",
                  f"Rerun on {rerun_run}, with the agent, prompts and tools unchanged (raw answer in "
                  "[`failure_scenarios_rerun_results.md`](failure_scenarios_rerun_results.md)).", "",
                  "| # | Scenario | Change | Before: what the user saw | Before | After: what the user saw | After | "
                  "Raw error text shown (before → after) | Reason |", "|---|---|---|---|---|---|---|---|---|"]
        for b, a in zip(before, after):
            if b["key"] in reruns:
                lines.append(f"| {a['number']} | {a['name']} | {cell(a['change'])} | {cell(b['saw'])} | "
                             f"{b['graceful']} | {cell(a['saw'])} | **{a['graceful']}** | "
                             f"{'yes' if b['raw_error'] else 'no'} → {'yes' if a['raw_error'] else 'no'} | "
                             f"{cell(a['reason'])} |")
        lines.append("")
    OUTPUT.write_text("\n".join(lines), encoding="utf-8")
    return {"before": before, "after": after, "reruns": sorted(reruns)}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--grade" in sys.argv:
        for g in grade()["after"]:
            print(f"{g['key']:<16} tools={g['tools']:<7} graceful={g['graceful']}")
        print(f"\nWrote {OUTPUT.relative_to(ROOT)}.")
        return 0
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    if only and only not in [key for key, *_ in SCENARIOS]:
        raise SystemExit(f"Unknown scenario: {only}")
    client, user = sign_in()
    started, results = datetime.now(), []
    try:
        for number, (key, name, stand_in, question, expected) in enumerate(SCENARIOS, 1):
            if only and key != only:
                continue
            print(f"[{key}] {question}", flush=True)
            r = run_scenario(key, question, client, user.id)
            visible = r["answer"] + " " + " ".join(text for _, text in r["shown"])
            r.update(number=number, key=key, name=name, stand_in=stand_in, question=question, expected=expected,
                     raw_error=bool(RAW_ERROR.search(visible)))
            results.append(r)
            print(f"    {r['seconds']:.1f} s, {len(r['tools'])} tool call(s), crashed={r['crashed']}, "
                  f"shown={[k for k, _ in r['shown']]}", flush=True)
    finally:
        client.auth.sign_out({"scope": "local"})
    path = RERUN_RESULTS if only else RESULTS
    write_results(results, started, path)
    print(f"\nWrote {path.relative_to(ROOT)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
