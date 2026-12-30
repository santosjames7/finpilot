"""Follow-up check: held-out Q5 asked 3 times after the percentage fix.

The official held-out runs (docs/agent_evaluation_heldout*.md) are not
touched; this writes only docs/heldout_q5_followup.md.

    run    Signs in the test account (FINPILOT_TEST_EMAIL and
           FINPILOT_TEST_PASSWORD in .env; Row Level Security applies),
           works out the expected answer from the raw rows, then asks Q5
           three times with the default prompt, each as a new conversation.
    grade  Checks the data has not changed since the run, then grades each
           answer with the held-out rules (automatic number check plus the
           judgments in REVIEW) and rewrites the file with the grades.

Run from the project folder:
    .venv\\Scripts\\python.exe scripts\\heldout_q5_followup.py run
    .venv\\Scripts\\python.exe scripts\\heldout_q5_followup.py grade
"""

import json
import os
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "scripts")]

import heldout_evaluation as held  # noqa: E402
from compare_prompts import quote, tool_line  # noqa: E402
from grade_evaluation import build, cell, check_facts, load, money, overall, peso  # noqa: E402
from test_agent_tools import sign_in  # noqa: E402

OUTPUT = ROOT / "docs" / "heldout_q5_followup.md"
NUMBER, QUESTION = "5", dict(held.QUESTIONS)["5"]
RUNS = 3

# Reviewer judgments, written after reading the answers (same rules as the
# held-out evaluation: Facts is automatic; Tools and Useful are judgments).
REVIEW: dict[int, dict] = {
    1: dict(tools="PASS", useful="PASS",
            reason="17.81% of ₱32,000.00 income, with \"17.81\\%\" in a LaTeX formula, the form that failed "
                   "before; no please-verify note. The formula is LaTeX, which the chat does not render, but the result line is clear (as in the first held-out run, graded PASS)."),
    2: dict(tools="PASS", useful="PASS",
            reason="17.81%, the formula ending \"= 17.81\\%\"; no please-verify note. The formula is LaTeX, which the chat does not render, but the result line is clear (as in the first held-out run, graded PASS)."),
    3: dict(tools="PASS", useful="PASS",
            reason="17.81%, from an inline formula with peso-marked amounts (\\frac{₱5,700.00}{₱32,000.00}) "
                   "that the check matched to the tool result; no please-verify note. The formula is LaTeX, which the chat does not render, but the result line is clear (as in the first held-out run, graded PASS)."),
}


def allowed_for(transactions, budgets, day: date, expected: dict) -> dict:
    """What the automatic check accepts for Q5, exactly as the held-out grader builds it."""
    _, extra = build(transactions, budgets, day)
    allowed = {k: set(v) for k, v in extra["allowed"].items()}
    allowed["percents"] |= set(expected["allowed"])
    return allowed


def run() -> int:
    client, user = sign_in()
    try:
        today, started = date.today(), datetime.now()
        transactions, budgets = load(client, user.id)
        expected = held.expected_answers(transactions, budgets, today)[NUMBER]
        results = []
        for i in range(1, RUNS + 1):
            print(f"[run {i}] {QUESTION}", flush=True)
            result = held.ask(client, user.id, QUESTION)
            results.append(result)
            print(f"    {'failed' if result['error'] else str(len(result['tools'])) + ' tool call(s)'}, "
                  f"{result['seconds']:.1f} s", flush=True)
    finally:
        client.auth.sign_out({"scope": "local"})
    data = {"started": f"{started:%Y-%m-%d %H:%M}", "today": today.isoformat(),
            "model": os.getenv("LLM_MODEL", "").strip(), "prompt": held.PROMPT_NAME,
            "expected": expected["answer"], "results": results}
    write(data, graded=None)
    print(f"\nWrote {OUTPUT.relative_to(ROOT)}.")
    return 1 if any(r["error"] for r in results) else 0


def grade() -> int:
    text = OUTPUT.read_text(encoding="utf-8")
    data = json.loads(re.search(r"<!-- results\n(.*)\n-->", text, re.S).group(1))
    started = datetime.strptime(data["started"], "%Y-%m-%d %H:%M")
    day = date.fromisoformat(data["today"])
    client, user = sign_in()
    try:
        transactions, budgets = load(client, user.id)
    finally:
        client.auth.sign_out({"scope": "local"})
    run_utc = started.astimezone().astimezone(timezone.utc)
    if any(datetime.fromisoformat(r["updated_at"]) > run_utc or datetime.fromisoformat(r["created_at"]) > run_utc
           for r in transactions + budgets):
        raise SystemExit("Rows changed after the run started; grading would be unfair.")
    expected = held.expected_answers(transactions, budgets, day)[NUMBER]
    if expected["answer"] != data["expected"]:
        raise SystemExit("The expected answer no longer matches the one recorded before the run.")
    allowed = allowed_for(transactions, budgets, day, expected)
    graded = []
    for i, r in enumerate(data["results"], 1):
        review = REVIEW[i]
        check = check_facts(r["answer"], allowed, expected["key"])
        bad = check["unsupported"] or check["unsupported_percents"] or check["unsupported_dates"]
        facts = review.get("facts") or ("FAIL" if bad else "PASS")
        if bad and facts != "FAIL":
            raise SystemExit(f"Run {i}: unsupported values {check} but REVIEW grades Facts {facts}.")
        graded.append({"check": check, "facts": facts, "tools": review["tools"], "useful": review["useful"],
                       "reason": review["reason"], "overall": overall(facts, review["tools"], review["useful"])})
    write(data, graded)
    for i, g in enumerate(graded, 1):
        print(f"run {i}: {g['overall']} (facts={g['facts']}, unsupported={[str(x) for x in g['check']['unsupported']]})")
    return 0


def write(data: dict, graded: list[dict] | None) -> None:
    results = data["results"]
    lines = [
        "# Held-out Q5: follow-up check after the percentage fix",
        "",
        f"Held-out Q5, \"{QUESTION}\", asked {RUNS} times on {data['started']} (\"today\" = {data['today']}), "
        f"model `{data['model']}`, default prompt PROMPT_{data['prompt']}, each time as a new conversation, "
        "against the test account. Generated by `scripts/heldout_q5_followup.py`.",
        "",
        "**This is a follow-up check, not part of the held-out score.** The official result on the final agent "
        "stays 5/8 (5 PASS, 2 PARTIAL, 1 FAIL) in [`agent_evaluation_heldout_final.md`]"
        "(agent_evaluation_heldout_final.md), where Q5 failed because the amount check read the correct "
        "`17.81\\%` in a LaTeX formula as a peso amount and its note showed \"₱17.81\". The fix "
        "(`app/agent/amounts.py`, tests in `tests/test_amounts.py`) came after that run. The prompts and tools "
        "did not change.",
        "",
        "**The grader had the same blind spot, and was fixed too.** Its own number reader "
        "(`found_numbers()` in `scripts/grade_evaluation.py`, written separately from the app) also read "
        "`17.81\\%` as an amount, so the first grading of these three runs gave FAIL to correct answers that "
        "showed no note. It now reads percentages in the same forms as the app (`17.81\\%`, `17.81 percent`, "
        "the result of `\\times 100 =`, and so on), while ₱-marked amounts are always read as amounts. "
        "Re-reading all 160 saved answers in `docs/` with the fixed grader changed nothing except these three, "
        "so no official grade changes. The official final Q5 stays FAIL: its note shows \"₱17.81\", which is "
        "a peso amount by any reading. (Before the fix the grader would have failed it even without the note, "
        "because of the same `\\%` in its formula.)",
        "",
        f"Expected (from the raw rows, before the first question): {data['expected']}",
        "",
    ]
    if graded:
        passes = sum(g["overall"] == "PASS" for g in graded)
        notes = sum(bool(r["unverified"]) for r in results)
        lines += [
            "## Result",
            "",
            f"- **{passes} of {RUNS} runs PASS**, graded with the held-out rules (every amount, percentage and "
            "date checked automatically; Tools and Usefulness judged after reading).",
            f"- Please-verify notes: {notes} of {RUNS}.",
            "",
            "| Run | Tool calls | Amount check | Unsupported amounts | Facts | Tools | Useful | Overall | Reason |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for i, (r, g) in enumerate(zip(results, graded), 1):
            flagged = ("flagged " + ", ".join(peso(money(a)) for a in r["unverified"])) if r["unverified"] else "ok"
            unsupported = ", ".join(peso(money(x)) for x in g["check"]["unsupported"]) or "—"
            lines.append(f"| {i} | {'<br>'.join(tool_line(t) for t in r['tools']) or 'none'} | {flagged} | "
                         f"{unsupported} | {g['facts']} | {g['tools']} | {g['useful']} | **{g['overall']}** | "
                         f"{cell(g['reason'])} |")
        lines.append("")
    lines += ["## Answers", ""]
    for i, r in enumerate(results, 1):
        lines += [f"### Run {i}", "", f"- Tool calls: **{len(r['tools'])}**, {r['seconds']:.1f} s"]
        lines += [f"  {n}. {tool_line(c)}" for n, c in enumerate(r["tools"], 1)]
        if r["unverified"]:
            lines.append(f"- Amount check: still unsupported after the retry: {', '.join(r['unverified'])}")
        lines += ["", f"**Run failed:** `{r['error']}`" if r["error"] else quote(r["answer"]) or "> (empty)", ""]
    lines += ["<!-- results", json.dumps(data, ensure_ascii=False, default=str), "-->", ""]
    OUTPUT.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:] == ["run"]:
        sys.exit(run())
    if sys.argv[1:] == ["grade"]:
        sys.exit(grade())
    sys.exit(__doc__)
