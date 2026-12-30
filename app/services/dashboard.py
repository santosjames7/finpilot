"""Monthly figures for the dashboard and, later, the AI assistant's tools.

Every function takes any date inside the month it is about. Money values are
Decimal; nothing here depends on Streamlit.
"""

from datetime import date
from decimal import Decimal

from services.budgets import month_start, next_month, to_money
from services.transactions import list_transactions

ZERO = Decimal("0.00")


def _month_rows(client, user_id: str, month: date) -> list[dict]:
    first_day = month_start(month)
    return list_transactions(
        client, user_id, start=first_day, before=next_month(first_day)
    )


def _summarize(rows: list[dict]) -> dict:
    income = sum((to_money(r["amount"]) for r in rows if r["type"] == "income"), ZERO)
    expenses = sum(
        (to_money(r["amount"]) for r in rows if r["type"] == "expense"), ZERO
    )
    return {"income": income, "expenses": expenses, "net": income - expenses}


def _by_category(rows: list[dict]) -> dict[str, Decimal]:
    totals: dict[str, Decimal] = {}
    for row in rows:
        if row["type"] == "expense":
            category = row["category"]
            totals[category] = totals.get(category, ZERO) + to_money(row["amount"])
    # Largest first; equal amounts in alphabetical order.
    return dict(sorted(totals.items(), key=lambda item: (-item[1], item[0])))


def _change(before: Decimal, after: Decimal) -> dict:
    change = after - before
    # A percentage has no meaning against zero, and a negative starting value
    # (negative net cash flow) is measured by its size.
    percent = change * 100 / abs(before) if before else None
    return {"a": before, "b": after, "change": change, "change_percent": percent}


def get_summary(client, user_id: str, month: date) -> dict:
    """Total income, total expenses and net cash flow for a month."""
    return _summarize(_month_rows(client, user_id, month))


def get_spending_by_category(client, user_id: str, month: date) -> dict[str, Decimal]:
    """Expense total per category for a month, largest first.

    Categories without any expense that month are left out.
    """
    return _by_category(_month_rows(client, user_id, month))


def compare_months(client, user_id: str, month_a: date, month_b: date) -> dict:
    """Compare two months, measuring the change from month_a to month_b.

    "income", "expenses", "net" and each entry of "categories" hold "a", "b",
    "change" (b - a) and "change_percent" (None when a is zero).
    """
    rows_a = _month_rows(client, user_id, month_a)
    rows_b = _month_rows(client, user_id, month_b)
    summary_a, summary_b = _summarize(rows_a), _summarize(rows_b)
    categories_a, categories_b = _by_category(rows_a), _by_category(rows_b)

    result = {
        "month_a": month_start(month_a),
        "month_b": month_start(month_b),
        **{
            key: _change(summary_a[key], summary_b[key])
            for key in ("income", "expenses", "net")
        },
    }
    result["categories"] = {
        name: _change(categories_a.get(name, ZERO), categories_b.get(name, ZERO))
        for name in sorted(categories_a.keys() | categories_b.keys())
    }
    return result


def get_recent_transactions(client, user_id: str, limit: int = 5) -> list[dict]:
    """The user's latest transactions by date, across all months."""
    return (
        client.table("transactions")
        .select("*")
        .eq("user_id", user_id)
        .order("transaction_date", desc=True)
        .order("created_at", desc=True)
        .order("id")
        .limit(limit)
        .execute()
        .data
    )


def get_setup_progress(client, user_id: str) -> dict[str, bool]:
    """Which first steps the account has done: any income, any budget, any expense."""

    def any_row(table: str, **equal) -> bool:
        query = client.table(table).select("id").eq("user_id", user_id)
        for field, value in equal.items():
            query = query.eq(field, value)
        return bool(query.limit(1).execute().data)

    return {
        "income": any_row("transactions", type="income"),
        "budget": any_row("budgets"),
        "expense": any_row("transactions", type="expense"),
    }
