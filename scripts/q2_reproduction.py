"""Ask evaluation question 2 several times and save the raw tool output.

The baseline evaluation saved Q2's tool calls and answer but not what the
tool returned. This script asks "Show me my largest transaction this month."
N times with one version of the agent, records each tool's raw return value
(by wrapping the tools get_finance_tools builds, so the tools themselves are
unchanged) and the final answer, and writes them to a JSON file.

The version is chosen by the app folder: the current one, or a git worktree
checked out at an older commit. Settings come from this project's .env,
read before the chosen version's code is imported. The test account
(FINPILOT_TEST_EMAIL / FINPILOT_TEST_PASSWORD) signs in with the anon key, so
Row Level Security applies. Nothing is written to the database.

    .venv\\Scripts\\python.exe scripts\\q2_reproduction.py APP_DIR LABEL OUT.json [--runs 10] [--today 2026-12-22]

With --summary A.json B.json, prints how often each file's answers were
right instead.
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QUESTION = "Show me my largest transaction this month."
SALARY = "29,000"
INVENTED = "30,000"


def amounts(text: str) -> list[str]:
    return re.findall(r"₱\s?([\d,]+(?:\.\d+)?)", text)


def judge(answer: str) -> str:
    """right: names the ₱29,000 salary as the largest; invented: says ₱30,000;
    expense: names an expense as the largest and leaves the salary out."""
    found = [a.split(".")[0] for a in amounts(answer)]
    if INVENTED in found:
        return "invented 30,000"
    if SALARY in found:
        return "right"
    return "wrong (salary left out)"


def run(app_dir: Path, label: str, out: Path, runs: int, today: date) -> None:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")  # before the version's code; it never overrides these
    sys.path.insert(0, str(app_dir))
    import agent.graph as graph
    from supabase import create_client

    real = graph.get_finance_tools
    calls: list[dict] = []

    def recording(client, user_id):
        tools = real(client, user_id)
        for tool in tools:
            func = tool.func

            def wrapped(*args, _func=func, _name=tool.name, **kwargs):
                result = _func(*args, **kwargs)
                calls.append({"tool": _name, "args": {k: str(v) for k, v in kwargs.items()}, "output": result})
                return result
            tool.func = wrapped
        return tools

    graph.get_finance_tools = recording
    client = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_ANON_KEY"])
    user = client.auth.sign_in_with_password(
        {"email": os.environ["FINPILOT_TEST_EMAIL"], "password": os.environ["FINPILOT_TEST_PASSWORD"]}).user
    results = []
    try:
        for number in range(1, runs + 1):
            calls.clear()
            started = time.perf_counter()
            reply = graph.ask_agent(client, user.id, QUESTION, today=today)
            results.append({
                "run": number,
                "seconds": round(time.perf_counter() - started, 1),
                "tool_calls": reply["tools"],
                "tool_outputs": json.loads(json.dumps(calls, default=str)),
                "answer": reply["answer"],
                "unverified": [str(a) for a in reply.get("unverified", [])],
                "verdict": judge(reply["answer"]),
            })
            print(f"{label} run {number}: {results[-1]['verdict']} ({results[-1]['seconds']} s)", flush=True)
    finally:
        client.auth.sign_out({"scope": "local"})
    out.write_text(json.dumps({
        "label": label, "question": QUESTION, "today": today.isoformat(),
        "started": datetime.now().isoformat(timespec="seconds"),
        "model": os.getenv("LLM_MODEL", "").strip(), "app_dir": app_dir.name, "runs": results,
    }, indent=2, ensure_ascii=False), encoding="utf-8")


def summary(paths: list[Path]) -> None:
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        verdicts = [r["verdict"] for r in data["runs"]]
        salary_in_output = sum(
            any("29000.00" in json.dumps(c["output"]) for c in r["tool_outputs"]) for r in data["runs"])
        print(data["label"], {v: verdicts.count(v) for v in sorted(set(verdicts))},
              f"tool output had 29000.00 in {salary_in_output}/{len(verdicts)}")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--summary" in sys.argv:
        summary([Path(p) for p in sys.argv[sys.argv.index("--summary") + 1:]])
        return 0
    parser = argparse.ArgumentParser()
    parser.add_argument("app_dir", type=Path)
    parser.add_argument("label")
    parser.add_argument("out", type=Path)
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--today", type=date.fromisoformat, default=date(2026, 12, 22))
    args = parser.parse_args()
    run(args.app_dir.resolve(), args.label, args.out, args.runs, args.today)
    return 0


if __name__ == "__main__":
    sys.exit(main())
