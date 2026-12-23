"""The FinPilot agent's finance tools.

Security: get_finance_tools() binds the signed-in user's id and Supabase
client to the tools by closure. Neither appears in a tool's input schema, so
the model can never choose whose data a tool reads. Build the tools fresh for
each request, after the user has been authenticated, with that user's client
(never the service role key), so Row Level Security also applies.

All figures come from the deterministic functions in app/services/. Money is
returned as text with 2 decimals (for example "1234.50") so it stays exact.
"""

from datetime import date
from decimal import ROUND_DOWN, Decimal
from typing import Literal

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from services.budgets import get_budget_status, to_money
from services.dashboard import compare_months, get_spending_by_category
from services.goals import plan_goal
from services.savings import get_savings_opportunities
from services.transactions import CATEGORIES, list_transactions

MAX_LISTED_TRANSACTIONS = 50
MONTH_PATTERN = r"^[0-9]{4}-(0[1-9]|1[0-2])$"

TransactionType = Literal["income", "expense"]
SortOrder = Literal["newest", "largest"]
Category = Literal[tuple(CATEGORIES["expense"] + CATEGORIES["income"])]


def _month_field(description: str):
    return Field(description=description, pattern=MONTH_PATTERN, examples=["2026-12"])


class TransactionsInput(BaseModel):
    start_date: date | None = Field(
        None, description="First date to include, YYYY-MM-DD. Omit for no lower limit."
    )
    end_date: date | None = Field(
        None, description="Last date to include, YYYY-MM-DD. Omit for no upper limit."
    )
    category: Category | None = Field(None, description="Only this category.")
    type: TransactionType | None = Field(None, description="Only income or only expenses.")
    sort: SortOrder = Field(
        "newest",
        description="Row order: newest first (default), or largest amount first. "
        "Use largest to find the biggest transactions.",
    )


class MonthInput(BaseModel):
    month: str = _month_field("The month, as YYYY-MM.")


AMOUNT_HELP = " As the user wrote it: 1000000, 1,000,000, 1M and 1 million are all accepted."


def _amount_field(description: str):
    return Field(None, description=description + AMOUNT_HELP)


class GoalInput(BaseModel):
    goal_type: Literal["purchase", "savings"] = Field(
        description="purchase: buying something with a price (a car, a laptop, a house). "
        "savings: reaching a savings amount, or projecting a monthly saving forward."
    )
    price: float | str | None = _amount_field("purchase only: the price of what the user wants to buy.")
    target_amount: float | str | None = _amount_field(
        "savings only: the amount the user wants to have, as the user wrote it; never an amount you "
        "calculated. For \"how much will I have in N years\", leave it out and pass the deadline.")
    current_savings: float | str | None = _amount_field(
        "What the user has already saved for this. Always pass it when the user said it, also in an "
        "earlier message; never guess.")
    target_months: int | None = Field(None, description="Deadline in months. Use this or target_years, not both.")
    target_years: float | None = Field(None, description="Deadline in years, for example 5 or 2.5.")
    monthly_saving: float | str | None = _amount_field(
        "savings only: a monthly saving the user proposes (\"if I save 10,000 a month\"). "
        "Omit to use their average monthly net.")
    yearly_return_percent: float | None = Field(
        None, description="savings only: an expected yearly return in percent, only if the user gives one.")
    down_payment_percent: float | None = Field(
        None, description="purchase only: down payment as a percent of the price, only if the user gives one.")
    yearly_loan_rate: float | None = Field(
        None, description="purchase only: the loan's yearly interest rate in percent, only if the user gives one. "
        "\"0%\", \"zero interest\", \"no interest\" and \"interest-free\" mean a rate of 0: pass 0, which is a "
        "given rate, not a missing one.")
    loan_term_months: int | None = Field(
        None, description="purchase only: the loan term in months (5 years = 60), only if the user gives one.")


def _figures(value):
    """Decimals as text with 2 decimals, everything else as it is."""
    if isinstance(value, Decimal):
        return _money(value)
    if isinstance(value, dict):
        return {key: _figures(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_figures(item) for item in value]
    return value


class CompareInput(BaseModel):
    month_a: str = _month_field("The earlier or baseline month, as YYYY-MM.")
    month_b: str = _month_field("The month to compare against it, as YYYY-MM.")


def _money(value: Decimal) -> str:
    return f"{value:.2f}"


def _percent(value: Decimal | None) -> float | None:
    # Rounded down, matching the app, so 89.96% never reads as 90.0%.
    if value is None:
        return None
    return float(value.quantize(Decimal("0.1"), rounding=ROUND_DOWN))


def _to_month(text: str) -> date:
    return date.fromisoformat(f"{text}-01")


def _month_label(month: date) -> str:
    return month.strftime("%Y-%m")


def get_finance_tools(client, user_id: str) -> list[BaseTool]:
    """Return the six finance tools, bound to this user and their client."""

    def get_transactions(
        start_date: date | None = None,
        end_date: date | None = None,
        category: str | None = None,
        type: str | None = None,
        sort: str = "newest",
    ) -> dict:
        if start_date and end_date and start_date > end_date:
            return {"error": "start_date is after end_date."}
        if category and type and category not in CATEGORIES[type]:
            return {"error": f"'{category}' is not an {type} category."}
        rows = list_transactions(
            client, user_id, type=type, category=category, start=start_date, end=end_date
        )
        if sort == "largest":
            # Sorted here, over every match and before the row cap, so the
            # model never has to compare amounts itself. Stable: ties stay newest first.
            rows = sorted(rows, key=lambda r: to_money(r["amount"]), reverse=True)
        income = sum((to_money(r["amount"]) for r in rows if r["type"] == "income"), Decimal("0"))
        expenses = sum((to_money(r["amount"]) for r in rows if r["type"] == "expense"), Decimal("0"))
        return {
            "filters": {
                "start_date": start_date.isoformat() if start_date else None,
                "end_date": end_date.isoformat() if end_date else None,
                "category": category,
                "type": type,
                "sort": sort,
            },
            "transaction_count": len(rows),
            "total_income": _money(income),
            "total_expenses": _money(expenses),
            # Income minus expenses of all matches; only meaningful when both
            # types are included, so null with a type filter.
            "net_cash_flow": None if type else _money(income - expenses),
            "transactions": [
                {
                    "date": r["transaction_date"],
                    "description": r["description"],
                    "amount": _money(to_money(r["amount"])),
                    "type": r["type"],
                    "category": r["category"],
                }
                for r in rows[:MAX_LISTED_TRANSACTIONS]
            ],
            "truncated": len(rows) > MAX_LISTED_TRANSACTIONS,
        }

    def analyze_spending(month: str) -> dict:
        spending = get_spending_by_category(client, user_id, _to_month(month))
        total = sum(spending.values(), Decimal("0"))
        return {
            "month": month,
            "total_expenses": _money(total),
            "categories": [
                {
                    "category": name,
                    "spent": _money(spent),
                    "share_of_expenses_percent": _percent(spent * 100 / total),
                }
                for name, spent in spending.items()
            ],
        }

    def get_budget_status_tool(month: str) -> dict:
        budgets = get_budget_status(client, user_id, _to_month(month))
        return {
            "month": month,
            "budget_count": len(budgets),
            "budgets": [
                {
                    "category": b["category"],
                    "limit": _money(b["limit"]),
                    "spent": _money(b["spent"]),
                    "remaining": _money(b["remaining"]),
                    "utilization_percent": _percent(b["utilization"]),
                    "status": b["status"],
                }
                for b in budgets
            ],
        }

    def compare_monthly_spending(month_a: str, month_b: str) -> dict:
        result = compare_months(client, user_id, _to_month(month_a), _to_month(month_b))

        def change(item: dict) -> dict:
            return {
                "month_a": _money(item["a"]),
                "month_b": _money(item["b"]),
                "change": _money(item["change"]),
                "change_percent": _percent(item["change_percent"]),
            }

        return {
            "month_a": _month_label(result["month_a"]),
            "month_b": _month_label(result["month_b"]),
            "income": change(result["income"]),
            "expenses": change(result["expenses"]),
            "net_cash_flow": change(result["net"]),
            "expense_categories": {
                name: change(item) for name, item in result["categories"].items()
            },
        }

    def generate_savings_plan(month: str) -> dict:
        data = get_savings_opportunities(client, user_id, _to_month(month))
        return {
            "month": month,
            "month_name": data["month"].strftime("%B %Y"),
            "total_income": _money(data["income"]),
            "total_expenses": _money(data["expenses"]),
            "net_cash_flow": _money(data["net"]),
            "budget_count": data["budget_count"],
            "over_budget": [
                {
                    "category": b["category"],
                    "limit": _money(b["limit"]),
                    "spent": _money(b["spent"]),
                    "over_by": _money(b["over_by"]),
                    "utilization_percent": _percent(b["utilization"]),
                }
                for b in data["over_budget"]
            ],
            "near_limit": [
                {
                    "category": b["category"],
                    "limit": _money(b["limit"]),
                    "spent": _money(b["spent"]),
                    "remaining": _money(b["remaining"]),
                    "utilization_percent": _percent(b["utilization"]),
                }
                for b in data["near_limit"]
            ],
            "top_spending": [
                {
                    "category": c["category"],
                    "spent": _money(c["spent"]),
                    "share_of_expenses_percent": _percent(c["share_of_expenses"]),
                    "budget_status": c["budget_status"],
                }
                for c in data["top_spending"]
            ],
            # Calculated here, so the model quotes them instead of doing sums.
            "suggestions": [
                {
                    "category": s["category"],
                    "month": month,
                    "current_spending": _money(s["spent"]),
                    "suggested_target": _money(s["target"]),
                    "saving": _money(s["saving"]),
                    "how_the_target_was_set": s["basis"],
                }
                for s in data["suggestions"]
            ],
            "total_saving": _money(data["total_saving"]),
        }

    def plan_goal_tool(goal_type: str, **inputs) -> dict:
        given = {key: value for key, value in inputs.items() if value is not None}
        if goal_type == "purchase":
            given = {k: v for k, v in given.items() if k not in ("target_amount", "monthly_saving", "yearly_return_percent")}
        else:
            given = {k: v for k, v in given.items()
                     if k not in ("price", "down_payment_percent", "yearly_loan_rate", "loan_term_months")}
        try:
            return _figures(plan_goal(client, user_id, goal_type, **given))
        except ValueError as error:
            return {"error": str(error)}

    def make(func, name: str, schema: type[BaseModel], description: str) -> BaseTool:
        return StructuredTool.from_function(
            func=func,
            name=name,
            description=description,
            args_schema=schema,
            # Bad input from the model comes back to it as a message to fix,
            # instead of crashing the run.
            handle_validation_error=True,
        )

    return [
        make(
            get_transactions,
            "get_transactions",
            TransactionsInput,
            "List the user's transactions, newest first or largest amount first, with "
            "optional date range, category and type filters. Without a type filter the rows include both "
            "income and expenses. Returns the count, the income and expense totals "
            "and the net cash flow (income minus expenses; null with a type filter) "
            f"of all matches, and at most {MAX_LISTED_TRANSACTIONS} rows.",
        ),
        make(
            analyze_spending,
            "analyze_spending",
            MonthInput,
            "Total expenses for a month and the amount spent per expense category, "
            "largest first, with each category's share of the total.",
        ),
        make(
            get_budget_status_tool,
            "get_budget_status",
            MonthInput,
            "Each budget set for a month: limit, spent, remaining (negative when "
            "over), utilization percent and status: ok, near (90-100% used) or "
            "over (above 100%).",
        ),
        make(
            compare_monthly_spending,
            "compare_monthly_spending",
            CompareInput,
            "Compare income, expenses, net cash flow and spending per expense "
            "category between two months. Changes are month_b minus month_a; "
            "change_percent is null when month_a is zero.",
        ),
        make(
            generate_savings_plan,
            "generate_savings_plan",
            MonthInput,
            "Savings figures for a month: totals, budgets over and near their limit, "
            "the top 3 spending categories with their budget status, and for each "
            "of those a ready-calculated suggestion: current spending, a suggested "
            "target below it, the saving (spending minus target) and how the target "
            "was set, plus the total saving. Quote these figures; do not recalculate.",
        ),
        make(
            plan_goal_tool,
            "plan_goal",
            GoalInput,
            "Plan a goal against the user's own pace: their average monthly income, expenses and net "
            "over complete months (how many months and which). purchase: the amount to save (full price "
            "or down payment), months needed and the month it is reached, the monthly saving needed for a "
            "deadline (rounded up to the peso) and whether they are on track or short by how much, and with "
            "a loan rate and term the loan amount, monthly payment, total interest and what is left each "
            "month after it. savings: the monthly saving needed for a deadline, on track or short, and if "
            "short the extra needed, the time at the current pace and the amount saved by the deadline; "
            "reverse questions: with target_amount and monthly_saving, months_to_reach and month_reached; with "
            "monthly_saving (or the average net) and a deadline, amount_by_deadline; without a deadline, "
            "amount_after_years for 1, 2, 3, 5 and 10 years; pass all three to answer both in one call. "
            "Both list possible cuts in the top spending categories, the assumptions made, and "
            "missing_details to ask about. Quote these figures; do not recalculate.",
        ),
    ]
