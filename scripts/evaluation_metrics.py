"""Metrics for the agent evaluation runs, from the saved answers and grades.

Read-only. Grades the four saved runs of the 24 questions with
scripts/grade_evaluation.py (same rules, same reviewer judgments) against the
test account's raw rows, reads the failure scenario grades from
scripts/failure_scenarios.py, and writes docs/evaluation_metrics.md:

    Tool-selection accuracy  questions whose Tools grade is PASS
    Task completion rate     questions whose Usefulness grade is PASS
    Numerical correctness    questions whose Facts grade is PASS, and the share
                             of the peso amounts stated in answers that the
                             data supports
    Average response time    seconds per question, as recorded by the run
    Graceful failure rate    failure scenarios graded PASS (final agent only), at
                             the first run and after any rerun

Run from the project folder:
    .venv\\Scripts\\python.exe scripts\\evaluation_metrics.py
"""

import statistics
import sys
from datetime import timezone, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts")]

import failure_scenarios  # noqa: E402
from grade_evaluation import (  # noqa: E402
    AFTER_RESULTS, F_RESULTS, FINAL_RESULTS, RESULTS, REVIEW, REVIEW_AFTER, REVIEW_F, REVIEW_FINAL,
    build, found_numbers, grade, load, read_run,
)
from test_agent_tools import sign_in  # noqa: E402

OUTPUT = ROOT / "docs" / "evaluation_metrics.md"
RUNS = [
    ("Baseline", "PROMPT_B, Dec 22", RESULTS, REVIEW, "agent_evaluation.md"),
    ("After fixes", "PROMPT_D, Dec 22", AFTER_RESULTS, REVIEW_AFTER, "agent_evaluation_after.md"),
    ("PROMPT_F", "Dec 23", F_RESULTS, REVIEW_F, "agent_evaluation_f.md"),
    ("Final", "PROMPT_F, Dec 30, traced", FINAL_RESULTS, REVIEW_FINAL, "agent_evaluation_final.md"),
]
EDGE_CASES = (8, 18, 19, 20)  # the "no data" questions inside the 24


def share(count: int, total: int) -> str:
    return f"{count}/{total} ({count / total:.0%})"


def metrics(graded: list[dict]) -> dict:
    n = len(graded)
    amounts = sum(len(found_numbers(r["answer"])[0]) for r in graded)
    unsupported = sum(len(r["check"]["unsupported"]) for r in graded)
    seconds = [r["seconds"] for r in graded]
    return {
        "n": n,
        "overall": sum(r["overall"] == "PASS" for r in graded),
        "tools": sum(r["tools_grade"] == "PASS" for r in graded),
        "tools_partial": sum(r["tools_grade"] == "PARTIAL" for r in graded),
        "useful": sum(r["useful"] == "PASS" for r in graded),
        "useful_partial": sum(r["useful"] == "PARTIAL" for r in graded),
        "facts": sum(r["facts"] == "PASS" for r in graded),
        "amounts": amounts, "unsupported": unsupported,
        "mean": statistics.mean(seconds), "median": statistics.median(seconds), "max": max(seconds),
        "calls": sum(len(r["tools"]) for r in graded) / n,
        "edge": sum(r["overall"] == "PASS" for r in graded if r["number"] in EDGE_CASES),
        "fails": [r for r in graded if r["overall"] == "FAIL"],
    }


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    client, user = sign_in()
    try:
        transactions, budgets = load(client, user.id)
    finally:
        client.auth.sign_out({"scope": "local"})
    # Expected answers come from today's rows, so no row may have changed since the oldest run.
    _, _, oldest = read_run(RESULTS, REVIEW)
    oldest_utc = oldest.astimezone().astimezone(timezone.utc)
    changed = [r for r in transactions + budgets
               if max(datetime.fromisoformat(r["created_at"]), datetime.fromisoformat(r["updated_at"])) > oldest_utc]
    if changed:
        raise SystemExit(f"{len(changed)} row(s) changed after the baseline run; its grades would not hold.")

    results = []
    for name, detail, path, review, report in RUNS:
        answers, info, started = read_run(path, review)
        expected, extra = build(transactions, budgets, started.date())
        results.append((name, detail, report, info, metrics(grade(answers, review, expected, extra))))

    scenario_grades = failure_scenarios.grade()
    first, scenarios = scenario_grades["before"], scenario_grades["after"]
    count = lambda grades, g: sum(s["graceful"] == g for s in grades)  # noqa: E731
    graceful, graceful_partial, graceful_fail = (count(scenarios, g) for g in ("PASS", "PARTIAL", "FAIL"))
    first_pass, first_partial, first_fail = (count(first, g) for g in ("PASS", "PARTIAL", "FAIL"))
    rerun_names = ", ".join(s["name"] for s in scenarios if s["key"] in scenario_grades["reruns"])
    judged = [s for s in scenarios if s["tools"] != "n/a"]
    scenario_tools = sum(s["tools"] == "PASS" for s in judged)
    scenario_time = statistics.mean(s["seconds"] for s in scenarios)

    head = "| Metric | " + " | ".join(f"{name} ({detail})" for name, detail, *_ in results) + " |"
    row = lambda label, fn: f"| {label} | " + " | ".join(fn(m) for *_, m in results) + " |"  # noqa: E731
    final = results[-1][-1]
    lines = [
        "# Evaluation metrics",
        "",
        "Five metrics for the agent on the same 24 questions, for every graded run that has saved answers, and "
        "for six failure scenarios run on the final agent. All runs used the test account's data, which has not "
        "changed since the baseline run, and the same grading rules and reviewer judgments as the per-run "
        "reports. Generated by `scripts/evaluation_metrics.py`.",
        "",
        "## Results",
        "",
        head,
        "|---" * (len(results) + 1) + "|",
        row("Overall PASS (all three grades)", lambda m: share(m["overall"], m["n"])),
        row("**Tool-selection accuracy** (Tools PASS)",
            lambda m: share(m["tools"], m["n"]) + (f", {m['tools_partial']} PARTIAL" if m["tools_partial"] else "")),
        row("**Task completion rate** (Usefulness PASS)",
            lambda m: share(m["useful"], m["n"]) + (f", {m['useful_partial']} PARTIAL" if m["useful_partial"] else "")),
        row("**Numerical correctness**: answers with every figure right (Facts PASS)",
            lambda m: share(m["facts"], m["n"])),
        row("**Numerical correctness**: peso amounts the data supports",
            lambda m: share(m["amounts"] - m["unsupported"], m["amounts"])),
        row("**Average response time** per question (median, slowest)",
            lambda m: f"{m['mean']:.1f} s ({m['median']:.1f} s, {m['max']:.1f} s)"),
        row("Tool calls per question", lambda m: f"{m['calls']:.2f}"),
        row("Edge-case questions passed (Q8, Q18–Q20)", lambda m: share(m["edge"], len(EDGE_CASES))),
        f"| **Graceful failure rate** (6 failure scenarios) | not run | not run | not run | "
        f"{share(first_pass, len(first))}, {first_partial} PARTIAL, {first_fail} FAIL"
        + (f"; **{share(graceful, len(scenarios))}** after the fix ({rerun_names} rerun)"
           if scenario_grades["reruns"] else "") + " |",
        "",
        "Grades per question: " + ", ".join(f"[{name}]({report})" for name, _, report, *_ in results)
        + "; failure scenarios: [failure_scenarios.md](failure_scenarios.md). The failure scenarios also had "
        f"tool use judged: {share(scenario_tools, len(judged))} right (the LLM-down scenario has no tool use to "
        f"judge), at {scenario_time:.1f} s on average.",
        "",
        "## FAILs",
        "",
    ]
    for name, detail, report, info, m in results:
        lines.append(f"- {name}: " + ("none." if not m["fails"] else "; ".join(
            f"Q{r['number']} ({r['question']}): {r['reason']}" for r in m["fails"])))
    lines += ["- Failure scenarios: " + "; ".join(
        f"{s['name']} at the first run ({s['reason']})" for s in first if s["graceful"] == "FAIL")
        + ("; fixed in the rerun." if graceful_fail == 0 and first_fail else ".") if first_fail else
        "- Failure scenarios: none.",
              ""]
    base = results[0][-1]
    lines += [
        "## What the numbers mean",
        "",
        f"- **Tool-selection accuracy** went from {share(base['tools'], base['n'])} to "
        f"{share(final['tools'], final['n'])}. The baseline's two misses (Q21, Q22) answered overview questions "
        "from expense-only tools, so income and net cash flow were missing; since PROMPT_D the model takes them "
        "from `compare_monthly_spending`. It measures whether a suitable tool was called with correct "
        "arguments, not whether the fewest calls were made (Q14 still uses two calls where one would do).",
        f"- **Task completion** went from {share(base['useful'], base['n'])} to "
        f"{share(final['useful'], final['n'])}. The final run's two misses are Q23 (\"what to fix\" gets general "
        "advice with no targets, in every run since PROMPT_D) and Q20, which limited \"What did I spend on "
        "Housing?\" to December. The same agent searched all dates for Q20 on Dec 23, so Q20 is run-to-run "
        "variation, not a regression: the two PROMPT_F runs (23/24 and 22/24) bracket the agent's pass rate on "
        "these questions.",
        f"- **Numerical correctness** went from {share(base['facts'], base['n'])} answers fully right and "
        f"{share(base['amounts'] - base['unsupported'], base['amounts'])} amounts supported to "
        f"{share(final['facts'], final['n'])} and {share(final['amounts'] - final['unsupported'], final['amounts'])}. "
        "The baseline's wrong figures were an invented ₱30,000 (Q2), a saving of ₱700 that was really ₱200 "
        "(Q16), and a correct amount put in the wrong month (Q15). In the last three runs no unsupported amount "
        "reached an answer: savings and sorting are calculated in Python, and every peso amount is checked "
        "against the turn's tool results. The amount check cannot tell whether a real amount belongs to the "
        "right period or transaction; the reviewer grades that.",
        f"- **Average response time** stayed near 5 s ({base['mean']:.1f} s baseline, {final['mean']:.1f} s "
        "final), so the amount check and its occasional retry did not slow answers noticeably. Long multi-part "
        "answers are the slowest (about 11 s for Q23). Times include network delay to the LLM and Supabase and "
        "vary between runs.",
        f"- **Graceful failure rate** was {share(first_pass, len(first))} at the first run, with "
        f"{first_partial} PARTIAL and {first_fail} FAIL, and is {share(graceful, len(scenarios))} after the fix. "
        "Nothing crashed and no invented figure was shown in any scenario. The FAIL was the LLM-down message, "
        "which showed the exception's own text (\"Connection error.\") and no next step; `chat.ask()` now shows "
        "a fixed message and logs only the error's type, and the rerun passed. The remaining PARTIAL is a "
        "false \"please verify\" on a correct sum after a tool error. It was not measured for the baseline: "
        "these scenarios did not exist "
        "then, and measuring it would mean running the old code again. The closest baseline data, the four "
        f"edge-case questions inside the 24, passed {share(base['edge'], len(EDGE_CASES))}.",
        "- **Limits.** One run per question and scenario; the 24 questions were used to find and fix faults, so "
        "they flatter every run after the baseline (the held-out estimate is 5/8 with PROMPT_D, in "
        "[evaluation.md](evaluation.md)); and all runs use one test account with two months of data.",
        "",
    ]
    OUTPUT.write_text("\n".join(lines), encoding="utf-8")
    for name, detail, *_, m in results:
        print(f"{name:<12} overall={m['overall']}/{m['n']} tools={m['tools']} useful={m['useful']} "
              f"facts={m['facts']} amounts={m['amounts'] - m['unsupported']}/{m['amounts']} "
              f"mean={m['mean']:.2f}s median={m['median']:.2f}s max={m['max']:.1f}s calls={m['calls']:.2f} "
              f"edge={m['edge']}/4")
    print(f"graceful first={first_pass}/{len(first)} ({first_partial} partial, {first_fail} fail) "
          f"after={graceful}/{len(scenarios)} partial={graceful_partial} scenario tools={scenario_tools}/"
          f"{len(judged)} scenario mean={scenario_time:.1f}s")
    print(f"\nWrote {OUTPUT.relative_to(ROOT)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
