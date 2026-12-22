"""Where a month's money went, as structured data for savings suggestions.

Gathers the facts (categories over or close to their budget, the biggest
spending categories) and works out a savings target for each of the biggest
categories, so the assistant quotes figures instead of calculating its own.
It writes no advice text; the assistant does that.
"""

from datetime import date
from decimal import ROUND_DOWN, Decimal

from services.budgets import get_budget_status, month_start
from services.dashboard import get_spending_by_category, get_summary

TOP_CATEGORIES = 3
# A suggested target is this share below the month's spending, rounded down
# to a round amount, and never above the category's budget limit.
REDUCTION = Decimal("0.10")
ROUND_TO = Decimal("50")


def suggest_target(spent: Decimal, limit: Decimal | None = None) -> dict | None:
    """A spending target below `spent`, and the saving it gives.

    The target is REDUCTION below the spending, rounded down to a multiple of
    ROUND_TO. If the category has a budget that is lower still, the target is
    the budget limit. Returns None when there is nothing sensible to cut
    (the rounded target would be zero or less).
    """
    cut = (spent * (1 - REDUCTION) / ROUND_TO).to_integral_value(rounding=ROUND_DOWN) * ROUND_TO
    percent = f"{REDUCTION * 100:.0f}%"
    if limit is not None and limit < cut:
        target, basis = limit, f"the budget limit, which is lower than a {percent} cut"
    else:
        target, basis = cut, f"{percent} below the month's spending, rounded down to the nearest ₱{ROUND_TO}"
    if target <= 0 or target >= spent:
        return None
    return {"target": target, "saving": spent - target, "basis": basis}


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
        suggestions: for each of those categories that can be cut, the
            month's spending, a suggested target below it (suggest_target),
            the saving (spending - target) and how the target was set
        total_saving: the savings of all suggestions added up
    """
    summary = get_summary(client, user_id, month)
    spending = get_spending_by_category(client, user_id, month)
    budgets = get_budget_status(client, user_id, month)
    status_by_category = {budget["category"]: budget["status"] for budget in budgets}
    limit_by_category = {budget["category"]: budget["limit"] for budget in budgets}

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
    suggestions = []
    for item in top_spending:
        target = suggest_target(item["spent"], limit_by_category.get(item["category"]))
        if target:
            suggestions.append({"category": item["category"], "spent": item["spent"], **target})

    return {
        "month": month_start(month),
        "income": summary["income"],
        "expenses": expenses,
        "net": summary["net"],
        "budget_count": len(budgets),
        "over_budget": sorted(over, key=lambda b: (-b["over_by"], b["category"])),
        "near_limit": sorted(near, key=lambda b: (-b["utilization"], b["category"])),
        "top_spending": top_spending,
        "suggestions": suggestions,
        "total_saving": sum((s["saving"] for s in suggestions), Decimal("0.00")),
    }
