"""Small display helpers shared by the pages."""

import calendar
from datetime import date
from decimal import ROUND_DOWN, Decimal

import streamlit as st


def peso(value: Decimal) -> str:
    return f"{'-' if value < 0 else ''}₱{abs(value):,.2f}"


def percent_used(utilization: Decimal) -> str:
    # Rounded down, so 89.96% is not shown as 90.0% without a warning.
    return f"{utilization.quantize(Decimal('0.1'), rounding=ROUND_DOWN):,}%"


def month_name(month: date) -> str:
    return f"{calendar.month_name[month.month]} {month.year}"


def month_selector(key_prefix: str) -> date:
    """Month and year dropdowns, starting on the current month."""
    today = date.today()
    month_column, year_column = st.columns(2)
    month = month_column.selectbox(
        "Month",
        range(1, 13),
        index=today.month - 1,
        format_func=lambda number: calendar.month_name[number],
        key=f"{key_prefix}_month",
    )
    years = list(range(today.year - 5, today.year + 3))
    year = year_column.selectbox(
        "Year", years, index=years.index(today.year), key=f"{key_prefix}_year"
    )
    return date(year, month, 1)


def change_html(item: dict, more_is_good: bool) -> str:
    """A change against last month, as "+12% vs last month", coloured by whether it is good."""
    percent = item["change_percent"]
    if percent is None:
        return '<span class="muted">No figure last month to compare</span>'
    if item["change"] == 0:
        return '<span class="muted">No change vs last month</span>'
    good = (item["change"] > 0) == more_is_good
    return (f'<span class="{"good" if good else "bad"}">{percent:+,.0f}%</span>'
            '<span class="muted"> vs last month</span>')


def budget_rows_html(budgets: list[dict], today_fraction: float | None) -> str:
    """Budget bars as ledger rows. today_fraction (0 to 1) draws the "today" tick.

    Each budget needs category, limit, spent, utilization (percent) and status
    ("ok", "near" or "over"), as services.budgets.get_budget_status returns them.
    """
    from html import escape

    from styles import ACCENT, BAD, WARNING

    colors = {"ok": ACCENT, "near": WARNING, "over": BAD}
    rows = []
    for budget in budgets:
        width = min(float(budget["utilization"]), 100.0)
        if budget["status"] == "over":
            note = f'<span class="bad">Over by {peso(budget["spent"] - budget["limit"])}</span>'
        elif budget["status"] == "near":
            note = f'<span class="warning">Close to the limit: {percent_used(budget["utilization"])} spent</span>'
        else:
            note = f"{percent_used(budget['utilization'])} spent"
        if today_fraction is not None:
            note += f" · {today_fraction * 100:.0f}% of the month passed"
        tick = ("" if today_fraction is None else
                f'<div class="today" style="left:calc({today_fraction * 100:.1f}% - 1px)" title="Today"></div>')
        rows.append(
            '<div class="ledger-row"><div class="ledger-head">'
            f'<span>{escape(budget["category"])}</span>'
            f'<span class="figure">{peso(budget["spent"])} <span class="muted">of {peso(budget["limit"])}</span></span>'
            f'</div><div class="bar"><div class="bar-fill" style="width:{width:.1f}%;'
            f'background:{colors[budget["status"]]}"></div>{tick}</div>'
            f'<div class="ledger-note">{note}</div></div>'
        )
    return "".join(rows)


def month_fraction(month: date, today: date | None = None) -> float | None:
    """How much of the month has passed, if it is the current month; otherwise None."""
    today = today or date.today()
    if (month.year, month.month) != (today.year, today.month):
        return None
    return today.day / calendar.monthrange(today.year, today.month)[1]
