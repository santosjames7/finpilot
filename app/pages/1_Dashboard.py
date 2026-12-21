from datetime import timedelta

import altair as alt
import streamlit as st

from db.supabase_client import get_supabase_client
from services.auth import current_user
from services.budgets import get_budget_status
from services.dashboard import (
    compare_months,
    get_recent_transactions,
    get_spending_by_category,
    get_summary,
)
from ui import month_name, month_selector, percent_used, peso

st.set_page_config(layout="wide")


def summary_section(summary: dict) -> None:
    # Cards are as wide as their amount and wrap onto a new line, so large
    # amounts are never cut off (equal columns would truncate them).
    with st.container(horizontal=True):
        for label, key in [
            ("Total income", "income"),
            ("Total expenses", "expenses"),
            ("Net cash flow", "net"),
        ]:
            st.metric(label, peso(summary[key]), border=True, width="content")


def category_section(spending: dict) -> None:
    st.subheader("Spending by category")
    if not spending:
        st.info("No expenses recorded for this month.")
        return
    # Altair rather than st.bar_chart: that one zooms when the mouse wheel is
    # over it, which gets in the way of scrolling the page.
    data = [
        {"category": name, "spent": float(value)}  # float for drawing only
        for name, value in spending.items()
    ]
    chart = (
        alt.Chart(alt.Data(values=data))
        .mark_bar()
        .encode(
            x=alt.X("spent:Q", title="Spent (₱)"),
            y=alt.Y("category:N", title=None, sort="-x"),
            tooltip=[
                alt.Tooltip("category:N", title="Category"),
                alt.Tooltip("spent:Q", title="Spent (₱)", format=",.2f"),
            ],
        )
    )
    st.altair_chart(chart, width="stretch")


def budget_section(budgets: list[dict]) -> None:
    st.subheader("Budget progress")
    if not budgets:
        st.info("No budgets set for this month. Add them on the Budgets page.")
        return
    markers = {"over": "🔴 Over budget · ", "near": "⚠️ Close to limit · ", "ok": ""}
    for budget in budgets:
        st.progress(
            min(float(budget["utilization"]) / 100, 1.0),
            text=(
                f"**{budget['category']}**: {markers[budget['status']]}"
                f"{peso(budget['spent'])} of {peso(budget['limit'])} "
                f"({percent_used(budget['utilization'])})"
            ),
        )


def recent_section(transactions: list[dict]) -> None:
    st.subheader("Recent transactions")
    if not transactions:
        st.info("No transactions yet.")
        return
    st.caption("The latest 5 across all months.")
    st.dataframe(
        [
            {
                "Date": row["transaction_date"],
                "Description": row["description"] or "",
                "Type": row["type"].capitalize(),
                "Category": row["category"],
                "Amount (₱)": f"{float(row['amount']):,.2f}",
            }
            for row in transactions
        ],
        hide_index=True,
        width="stretch",
    )


def comparison_section(comparison: dict) -> None:
    st.subheader("Compared with the previous month")
    previous = month_name(comparison["month_a"])
    selected = month_name(comparison["month_b"])

    rows = []
    for label, key in [
        ("Income", "income"),
        ("Expenses", "expenses"),
        ("Net cash flow", "net"),
    ]:
        item = comparison[key]
        percent = item["change_percent"]
        rows.append(
            {
                "": label,
                previous: peso(item["a"]),
                selected: peso(item["b"]),
                "Change": ("+" if item["change"] > 0 else "") + peso(item["change"]),
                "Change %": "n/a" if percent is None else f"{percent:+,.1f}%",
            }
        )
    st.dataframe(rows, hide_index=True, width="stretch")


st.title("Dashboard")

user = None
if "user" in st.session_state:
    try:
        client = get_supabase_client()
    except Exception as error:
        st.error(f"Could not set up Supabase: {error}")
        st.stop()
    user = current_user(client)

if not user:
    st.info("Please log in on the Home page to see your dashboard.")
    st.stop()

month = month_selector("dashboard")
previous_month = (month - timedelta(days=1)).replace(day=1)

# Load everything before drawing, so a failure never leaves a half-filled page.
try:
    summary = get_summary(client, user.id, month)
    spending = get_spending_by_category(client, user.id, month)
    budgets = get_budget_status(client, user.id, month)
    recent = get_recent_transactions(client, user.id)
    comparison = compare_months(client, user.id, previous_month, month)
except Exception as error:
    st.error(f"Could not load your dashboard: {error}")
    st.stop()

summary_section(summary)
category_section(spending)
budget_section(budgets)
recent_section(recent)
comparison_section(comparison)
