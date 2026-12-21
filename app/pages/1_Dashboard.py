from datetime import date, timedelta
from decimal import Decimal
from html import escape

import plotly.graph_objects as go
import streamlit as st

from db.supabase_client import get_supabase_client
from services.auth import current_user
from services.budgets import get_budget_status, month_start, next_month, to_money
from services.dashboard import (
    compare_months,
    get_recent_transactions,
    get_spending_by_category,
    get_summary,
)
from services.transactions import list_transactions
from styles import AMBER, MUTED, RED, TEAL, TEXT, apply_styles, card
from ui import month_name, month_selector, percent_used, peso

st.set_page_config(layout="wide")
apply_styles()

TREND_MONTHS = 6
# Teal first, then soft colours that stay apart from the red used for expenses.
CATEGORY_COLORS = [
    "#10b981", "#3b82f6", "#f59e0b", "#8b5cf6", "#06b6d4",
    "#ec4899", "#84cc16", "#f97316", "#64748b", "#14b8a6",
]
# Charts never zoom on the mouse wheel and show no toolbar.
CHART_CONFIG = {"displayModeBar": False, "scrollZoom": False}


def html(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


def months_ending(month: date, count: int) -> list[date]:
    months = [month]
    while len(months) < count:
        months.insert(0, (months[0] - timedelta(days=1)).replace(day=1))
    return months


# --- Stat cards ---------------------------------------------------------------


def delta_html(item: dict, more_is_good: bool) -> str:
    """Arrow and percent change against the previous month."""
    percent = item["change_percent"]
    if percent is None:
        return '<span class="stat-delta muted">No figure last month to compare</span>'
    if item["change"] == 0:
        return '<span class="stat-delta muted">— No change vs last month</span>'
    up = item["change"] > 0
    good = up == more_is_good
    arrow = "▲" if up else "▼"
    return (
        f'<span class="stat-delta {"positive" if good else "negative"}">'
        f"{arrow} {abs(percent):,.1f}%</span>"
        '<span class="stat-delta muted"> vs last month</span>'
    )


def stat_card(label: str, value: Decimal, footer: str, color: str = "") -> str:
    return (
        f'<div class="card"><div class="stat-label">{escape(label)}</div>'
        f'<div class="stat-value {color}">{peso(value)}</div>{footer}</div>'
    )


def stats_section(balance: Decimal, summary: dict, comparison: dict, month: date) -> None:
    net_color = "negative" if summary["net"] < 0 else ""
    cards = [
        stat_card(
            "Total balance", balance,
            f'<span class="stat-delta muted">All income minus expenses, to end of {month.strftime("%b %Y")}</span>',
            "negative" if balance < 0 else "",
        ),
        stat_card("Income this month", summary["income"], delta_html(comparison["income"], True),
                  "positive" if summary["income"] else ""),
        stat_card("Expenses this month", summary["expenses"], delta_html(comparison["expenses"], False),
                  "negative" if summary["expenses"] else ""),
        stat_card("Net cash flow", summary["net"], delta_html(comparison["net"], True), net_color),
    ]
    html(f'<div class="stat-grid">{"".join(cards)}</div>')


# --- Charts -------------------------------------------------------------------


def category_section(spending: dict, total: Decimal) -> None:
    with card("spending"):
        html('<div class="card-title">Spending by category</div>')
        if not spending:
            html('<p class="muted">No expenses recorded for this month.</p>')
            return
        labels = list(spending)
        figure = go.Figure(
            go.Pie(
                labels=labels,
                values=[float(value) for value in spending.values()],  # float for drawing only
                hole=0.62,
                sort=False,
                domain={"y": [0.28, 1]},  # bottom part is kept for the legend
                marker={"colors": CATEGORY_COLORS[: len(labels)], "line": {"color": "#ffffff", "width": 2}},
                textinfo="none",
                hovertemplate="%{label}<br>₱%{value:,.2f} (%{percent})<extra></extra>",
            )
        )
        figure.update_layout(
            height=360,
            margin={"t": 10, "b": 10, "l": 10, "r": 10},
            paper_bgcolor="rgba(0,0,0,0)",
            font={"color": TEXT},
            # Below the donut, so the donut keeps its size in a narrow card.
            legend={"orientation": "h", "y": 0.24, "yanchor": "top", "x": 0.5, "xanchor": "center",
                    "font": {"size": 12}},
            annotations=[{
                "x": 0.5, "y": 0.64, "xref": "paper", "yref": "paper",
                "text": f"<span style='color:{MUTED};font-size:12px'>Total spent</span><br><b>{peso(total)}</b>",
                "showarrow": False, "font": {"size": 17, "color": TEXT},
            }],
        )
        st.plotly_chart(figure, width="stretch", config=CHART_CONFIG)


def trend_section(trend: list[tuple[date, dict]]) -> None:
    with card("trend"):
        html(f'<div class="card-title">Cash flow, last {len(trend)} months</div>')
        if all(s["income"] == 0 and s["expenses"] == 0 for _, s in trend):
            html('<p class="muted">No transactions in these months.</p>')
            return
        labels = [m.strftime("%b<br>%Y") for m, _ in trend]
        figure = go.Figure()
        for name, key, color in [("Income", "income", TEAL), ("Expenses", "expenses", RED)]:
            figure.add_bar(
                name=name, x=labels, y=[float(s[key]) for _, s in trend], marker_color=color,
                marker_cornerradius=6,
                hovertemplate=f"{name}: ₱%{{y:,.2f}}<extra></extra>",
            )
        figure.add_scatter(
            name="Net", x=labels, y=[float(s["net"]) for _, s in trend],
            mode="lines+markers", line={"color": TEXT, "width": 2},
            hovertemplate="Net: ₱%{y:,.2f}<extra></extra>",
        )
        figure.update_layout(
            height=360,
            barmode="group",
            bargap=0.35,
            margin={"t": 10, "b": 10, "l": 10, "r": 10},
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font={"color": TEXT},
            hovermode="x unified",
            legend={"orientation": "h", "y": 1.02, "yanchor": "bottom", "x": 0},
            xaxis={"fixedrange": True, "tickangle": 0},
            yaxis={"fixedrange": True, "tickprefix": "₱", "tickformat": ",.0f", "gridcolor": "#eef2f0"},
        )
        st.plotly_chart(figure, width="stretch", config=CHART_CONFIG)


# --- Budgets, transactions, comparison ------------------------------------------


def budget_section(budgets: list[dict]) -> None:
    with card("budgets"):
        html('<div class="card-title">Budget progress</div>')
        if not budgets:
            html('<p class="muted">No budgets set for this month. Add them on the Budgets page.</p>')
            return
        # Same thresholds as before: "over" above 100%, "near" from 90%.
        styles = {
            "over": (RED, '<span class="negative">🔴 Over budget</span> · '),
            "near": (AMBER, '<span class="warning">⚠️ Close to limit</span> · '),
            "ok": (TEAL, ""),
        }
        rows = []
        for budget in budgets:
            color, marker = styles[budget["status"]]
            width = min(float(budget["utilization"]), 100.0)
            rows.append(
                '<div class="progress-row"><div class="progress-head">'
                f'<span><b>{escape(budget["category"])}</b></span>'
                f'<span>{marker}{peso(budget["spent"])} of {peso(budget["limit"])} '
                f'<span class="muted">({percent_used(budget["utilization"])})</span></span></div>'
                f'<div class="progress-track"><div class="progress-fill" '
                f'style="width:{width:.1f}%;background:{color}"></div></div></div>'
            )
        html("".join(rows))


def recent_section(transactions: list[dict]) -> None:
    with card("recent"):
        html('<div class="card-title">Recent transactions</div>'
             '<div class="muted">The latest 5 across all months.</div>')
        if not transactions:
            html('<p class="muted">No transactions yet.</p>')
            return
        rows = []
        for row in transactions:
            amount = to_money(row["amount"])
            income = row["type"] == "income"
            rows.append(
                "<tr>"
                f'<td class="muted date">{escape(str(row["transaction_date"]))}</td>'
                f'<td>{escape(row["description"] or "")}</td>'
                f'<td><span class="pill">{escape(row["category"])}</span></td>'
                f'<td class="muted">{escape(row["type"].capitalize())}</td>'
                f'<td class="num {"positive" if income else "negative"}">'
                f'{"+" if income else "−"}{peso(amount)}</td>'
                "</tr>"
            )
        html(
            '<div class="table-scroll"><table class="compact-table"><thead><tr><th>Date</th>'
            '<th>Description</th><th>Category</th><th>Type</th><th class="num">Amount</th>'
            f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
        )


def comparison_section(comparison: dict) -> None:
    with card("comparison"):
        html('<div class="card-title">Compared with the previous month</div>')
        previous = escape(month_name(comparison["month_a"]))
        selected = escape(month_name(comparison["month_b"]))
        rows = []
        for label, key in [("Income", "income"), ("Expenses", "expenses"), ("Net cash flow", "net")]:
            item = comparison[key]
            percent = item["change_percent"]
            rows.append(
                f"<tr><td><b>{label}</b></td>"
                f'<td class="num">{peso(item["a"])}</td>'
                f'<td class="num">{peso(item["b"])}</td>'
                f'<td class="num">{"+" if item["change"] > 0 else ""}{peso(item["change"])}</td>'
                f'<td class="num">{"n/a" if percent is None else f"{percent:+,.1f}%"}</td></tr>'
            )
        html(
            f'<div class="table-scroll"><table class="compact-table"><thead><tr><th></th>'
            f'<th class="num">{previous}</th><th class="num">{selected}</th>'
            f'<th class="num">Change</th><th class="num">Change %</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>'
        )


# --- Page -----------------------------------------------------------------------

user = None
if "user" in st.session_state:
    try:
        client = get_supabase_client()
    except Exception as error:
        st.error(f"Could not set up Supabase: {error}")
        st.stop()
    user = current_user(client)

if not user:
    st.title("Dashboard")
    st.info("Please log in on the Home page to see your dashboard.")
    st.stop()

title_column, selector_column = st.columns([1, 1], vertical_alignment="bottom")
title_column.title("Dashboard")
with selector_column:
    month = month_selector("dashboard")
previous_month = (month - timedelta(days=1)).replace(day=1)

# Load everything before drawing, so a failure never leaves a half-filled page.
try:
    summary = get_summary(client, user.id, month)
    spending = get_spending_by_category(client, user.id, month)
    budgets = get_budget_status(client, user.id, month)
    recent = get_recent_transactions(client, user.id)
    comparison = compare_months(client, user.id, previous_month, month)
    trend = [(m, get_summary(client, user.id, m)) for m in months_ending(month, TREND_MONTHS)]
    # Total balance: every recorded transaction up to the end of the month.
    rows = list_transactions(client, user.id, before=next_month(month_start(month)))
    balance = sum(
        (to_money(r["amount"]) * (1 if r["type"] == "income" else -1) for r in rows),
        Decimal("0.00"),
    )
except Exception as error:
    st.error(f"Could not load your dashboard: {error}")
    st.stop()

stats_section(balance, summary, comparison, month)

left, right = st.columns(2)
with left:
    category_section(spending, summary["expenses"])
with right:
    trend_section(trend)

budget_section(budgets)
recent_section(recent)
comparison_section(comparison)
