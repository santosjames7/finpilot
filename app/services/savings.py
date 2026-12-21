"""Where a month's money went, as structured data for savings suggestions.

This only gathers facts: categories over or close to their budget and the
biggest spending categories. It writes no advice; the assistant does that.
"""

from datetime import date

from services.budgets import get_budget_status, month_start
from services.dashboard import get_spending_by_category, get_summary

TOP_CATEGORIES = 3


def get_savings_opportunities(
    client, user_id: str, month: date, top: int = TOP_CATEGORIES
) -> dict:
    """Collect the figures a savings plan for a month would be based on.

    Returns:
        month, income, expenses, net: the month's totals (Decimal)
        budget_count: how many budgets are set for the month
        over_budget: budgets above 100% used, largest overspend first
        near_limit: budgets at 90% to 100% used, most used first
        top_spending: the "top" largest expense categories, each with its
            share of all expenses (percent) and its budget status, or
            "no budget" when none is set
    """
    summary = get_summary(client, user_id, month)
    spending = get_spending_by_category(client, user_id, month)
    budgets = get_budget_status(client, user_id, month)
    status_by_category = {budget["category"]: budget["status"] for budget in budgets}

    over = [
        {
            "category": b["category"],
            "limit": b["limit"],
            "spent": b["spent"],
            "over_by": -b["remaining"],
            "utilization": b["utilization"],
        }
        for b in budgets
        if b["status"] == "over"
    ]
    near = [
        {
            "category": b["category"],
            "limit": b["limit"],
            "spent": b["spent"],
            "remaining": b["remaining"],
            "utilization": b["utilization"],
        }
        for b in budgets
        if b["status"] == "near"
    ]
    expenses = summary["expenses"]
    top_spending = [
        {
            "category": name,
            "spent": spent,
            "share_of_expenses": spent * 100 / expenses,
            "budget_status": status_by_category.get(name, "no budget"),
        }
        # get_spending_by_category is already sorted, largest first.
        for name, spent in list(spending.items())[:top]
    ]

    return {
        "month": month_start(month),
        "income": summary["income"],
        "expenses": expenses,
        "net": summary["net"],
        "budget_count": len(budgets),
        "over_budget": sorted(over, key=lambda b: (-b["over_by"], b["category"])),
        "near_limit": sorted(near, key=lambda b: (-b["utilization"], b["category"])),
        "top_spending": top_spending,
    }
