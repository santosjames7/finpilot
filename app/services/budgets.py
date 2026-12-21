"""Monthly category budgets and how much of each has been spent.

All figures are calculated here with Decimal, never with floats.
"""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from services.transactions import EXPENSE_CATEGORIES, MAX_AMOUNT, list_transactions

NEAR_LIMIT_PERCENT = 90
CENT = Decimal("0.01")


def month_start(month: date) -> date:
    """The first day of the month, which is how budgets store a month."""
    return month.replace(day=1)


def next_month(month: date) -> date:
    if month.month == 12:
        return date(month.year + 1, 1, 1)
    return date(month.year, month.month + 1, 1)


def to_money(value) -> Decimal:
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def set_budget(client, user_id: str, month: date, category: str, amount) -> None:
    """Create the budget for this month and category, or replace its amount."""
    if category not in EXPENSE_CATEGORIES:
        raise ValueError(f"'{category}' is not an expense category.")
    if amount is None:
        raise ValueError("Enter an amount.")
    value = to_money(amount)
    if not 0 < value <= MAX_AMOUNT:
        raise ValueError(f"Amount must be between 0.01 and {MAX_AMOUNT:,}.")

    client.table("budgets").upsert(
        {
            "user_id": user_id,
            "month": month_start(month).isoformat(),
            "category": category,
            "amount": str(value),  # sent as text so it is never a float
        },
        on_conflict="user_id,month,category",
    ).execute()


def list_budgets(client, user_id: str, month: date) -> list[dict]:
    """Return the user's budgets for a month, ordered by category."""
    # At most one row per expense category, so no paging is needed.
    return (
        client.table("budgets")
        .select("*")
        .eq("user_id", user_id)
        .eq("month", month_start(month).isoformat())
        .order("category")
        .execute()
        .data
    )


def delete_budget(client, budget_id: str) -> None:
    """Delete a budget. Raises LookupError if no row was deleted."""
    response = client.table("budgets").delete().eq("id", budget_id).execute()
    if not response.data:
        raise LookupError("That budget was not found.")


def get_budget_status(client, user_id: str, month: date) -> list[dict]:
    """Compare each budget of a month with the expenses in its category.

    Each item has id, category, limit, spent, remaining (negative when over),
    utilization (percent) and status: "over" (above 100%), "near" (90% to
    100%) or "ok".
    """
    budgets = list_budgets(client, user_id, month)
    if not budgets:
        return []

    first_day = month_start(month)
    spent_by_category: dict[str, Decimal] = {}
    for row in list_transactions(
        client,
        user_id,
        type="expense",
        start=first_day,
        before=next_month(first_day),
    ):
        category = row["category"]
        spent_by_category[category] = spent_by_category.get(
            category, Decimal("0.00")
        ) + to_money(row["amount"])

    results = []
    for budget in budgets:
        limit = to_money(budget["amount"])
        spent = spent_by_category.get(budget["category"], Decimal("0.00"))
        utilization = spent * 100 / limit
        if utilization > 100:
            status = "over"
        elif utilization >= NEAR_LIMIT_PERCENT:
            status = "near"
        else:
            status = "ok"
        results.append(
            {
                "id": budget["id"],
                "category": budget["category"],
                "limit": limit,
                "spent": spent,
                "remaining": limit - spent,
                "utilization": utilization,
                "status": status,
            }
        )
    return results
