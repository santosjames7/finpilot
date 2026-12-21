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
