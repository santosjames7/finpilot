"""Dashboard: the selected month at a glance. Layout rules: docs/design.md."""

import calendar
from datetime import date, timedelta
from decimal import Decimal
from html import escape

import plotly.graph_objects as go
import streamlit as st

from add_form import add_transaction_form
from chat import MAX_MESSAGE_CHARS, ask, conversation, latest_exchange, show_message
from db.supabase_client import get_supabase_client
from services.auth import current_user
from services.budgets import get_budget_status, month_start, next_month, to_money
from services.dashboard import (
    compare_months,
    get_recent_transactions,
    get_setup_progress,
    get_spending_by_category,
    get_summary,
)
from services.transactions import list_transactions
from styles import ACCENT, BORDER, EXPENSE, MUTED, TEXT, card
from ui import (
    TRANSACTIONS_FILTER,
    budget_rows_html,
    card_title,
    change_html,
    forget_fields,
    header_row,
    html,
    month_fraction,
    month_name,
    month_picker,
    peso,
)

st.set_page_config(layout="wide")

TREND_MONTHS = 6
# Charts never zoom on the mouse wheel and show no toolbar.
CHART_CONFIG = {"displayModeBar": False, "scrollZoom": False}


def months_ending(month: date, count: int) -> list[date]:
    months = [month]
    while len(months) < count:
        months.insert(0, (months[0] - timedelta(days=1)).replace(day=1))
    return months


# --- Add transaction ------------------------------------------------------------


def after_add(notice: str) -> None:
    st.session_state["dashboard_notice"] = notice


# Closing it after "Save and add another" draws the figures again, with the new rows.
@st.dialog("Add transaction", on_dismiss=lambda: forget_fields("add"))
def add_dialog(client, user, kind: str = "expense") -> None:
    add_transaction_form(client, user, "add", kind, on_saved=after_add)


# --- Ask FinPilot ---------------------------------------------------------------

# A click asks the question.
ASK_EXAMPLES = [
    "How do I save for a ₱1M car?",
    "How do I save ₱2M in 5 years?",
    "Where can I cut back this month?",
]


def ask_example(question: str) -> None:
    st.session_state["dashboard_question"] = question


@st.fragment
def ask_section(client, user) -> None:
    """A question and the latest answer, sharing the Assistant's conversation
    (app/chat.py). A fragment: asking redraws only this card, not the page."""
    with card("ask"):
        card_title("Ask FinPilot", "Questions about your spending, budgets and goals, answered from your records.")
        typed = st.chat_input("Ask about your money", max_chars=MAX_MESSAGE_CHARS, key="dashboard_ask")
        example = st.session_state.pop("dashboard_question", None)
        with st.container(horizontal=True, gap="small", key="ask_examples"):
            for number, text in enumerate(ASK_EXAMPLES):
                st.button(text, key=f"ask_example_{number}", on_click=ask_example, args=(text,))
        question = (typed or example or "").strip()
        # One place for the exchange: the question and a loading state replace the
        # previous answer at once, and the new answer replaces them.
        area = st.empty()
        answered = True
        if question:
            with area.container():
                show_message({"role": "user", "content": question})
                with st.container():  # takes the old answer's place, so it is gone while loading
                    answered = ask(client, user.id, question)
        if answered:
            with area.container():
                for number, message in enumerate(latest_exchange(conversation())):
                    show_message(message, f"dashboard_{number}")
        st.page_link("pages/4_Assistant.py", label="Open full chat", icon=":material/forum:")


# --- Getting started ------------------------------------------------------------

SETUP_STEPS = [
    ("income", "Record your income", "Add income"),
    ("budget", "Set a monthly budget", "Set a budget"),
    ("expense", "Record an expense", "Add an expense"),
]


def setup_section(client, user, progress: dict[str, bool]) -> None:
    """A short checklist for a new account. Each step ticks off from the records
    themselves, and the list goes away once all are done."""
    if all(progress.values()):
        return
    with card("setup"):
        done = sum(progress.values())
        card_title("Get started", f"{done} of {len(SETUP_STEPS)} done. Each step ticks off once it is "
                                  "in your records.")
        for key, text, action in SETUP_STEPS:
            finished = progress[key]
            state = "done" if finished else "todo"
            with st.container(horizontal=True, vertical_alignment="center", gap="small", key=f"step_{state}_{key}"):
                icon = ":material/check_circle:" if finished else ":material/radio_button_unchecked:"
                st.markdown(f"{icon} {text}")
                st.space("stretch")
                if finished:
                    html('<span class="muted">Done</span>')
                elif key == "budget":
                    st.page_link("pages/3_Budgets.py", label=action, icon=":material/savings:")
                elif st.button(action, icon=":material/add:", key=f"setup_{key}"):
                    add_dialog(client, user, key)


# --- Sections -------------------------------------------------------------------


def stat(label: str, value: Decimal, note: str, main: bool = False) -> str:
    color = "bad" if value < 0 else ("accent" if main and value > 0 else "")
    return (f'<div class="stat{" stat-main" if main else ""}"><div class="stat-label">{label}</div>'
            f'<div class="stat-value {color}">{peso(value)}</div><div class="stat-note">{note}</div></div>')


def stats_section(balance: Decimal, summary: dict, comparison: dict, month: date) -> None:
    html('<div class="stat-grid">'
         + stat("Net cash flow", summary["net"], change_html(comparison["net"], True), main=True)
         + stat("Income", summary["income"], change_html(comparison["income"], True))
         + stat("Expenses", summary["expenses"], change_html(comparison["expenses"], False))
         + stat("Balance", balance, f"All income minus expenses to the end of {month.strftime('%b %Y')}")
         + "</div>")


def trend_section(client, user, trend: list[tuple[date, dict]], month: date) -> None:
    with card("trend"):
        card_title(f"Cash flow, last {len(trend)} months",
                   "Income and expenses per month. The line is net cash flow.")
        if all(s["income"] == 0 and s["expenses"] == 0 for _, s in trend):
            html(f'<div class="muted empty">No income or expenses recorded from {trend[0][0].strftime("%b %Y")} '
                 f'to {month.strftime("%b %Y")}. Add a transaction to start the chart.</div>')
            if st.button("Add transaction", icon=":material/add:", key="empty_trend_add"):
                add_dialog(client, user)
            return
        labels = [m.strftime("%b<br>%Y") for m, _ in trend]  # two lines, so they never tilt
        # The selected month is drawn solid, the months before it lighter.
        opacity = [1.0 if m == month else 0.45 for m, _ in trend]
        # Some room above the tallest bar and below a negative net.
        top = max(max(float(s["income"]), float(s["expenses"]), float(s["net"])) for _, s in trend)
        bottom = min(0.0, min(float(s["net"]) for _, s in trend))
        figure = go.Figure()
        for name, key, color in [("Income", "income", ACCENT), ("Expenses", "expenses", EXPENSE)]:
            figure.add_bar(
                name=name, x=labels, y=[float(s[key]) for _, s in trend],  # float for drawing only
                marker={"color": color, "opacity": opacity, "cornerradius": 2},
                customdata=[peso(s[key]) for _, s in trend],
                hovertemplate=f"{name}: %{{customdata}}<extra></extra>",
            )
        figure.add_scatter(
            name="Net cash flow", x=labels, y=[float(s["net"]) for _, s in trend],
            mode="lines+markers", line={"color": TEXT, "width": 2}, marker={"size": 7, "color": TEXT},
            customdata=[peso(s["net"]) for _, s in trend],
            hovertemplate="Net cash flow: %{customdata}<extra></extra>",
        )
        figure.update_layout(
            height=440,
            barmode="group", bargap=0.38, bargroupgap=0.08,
            margin={"t": 8, "b": 8, "l": 8, "r": 8},
            paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
            font={"color": TEXT, "family": "Source Sans 3, sans-serif", "size": 13},
            hovermode="x unified",
            hoverlabel={"bgcolor": "#ffffff", "bordercolor": BORDER, "font": {"color": TEXT}},
            legend={"orientation": "h", "y": 1.0, "yanchor": "bottom", "x": 0, "font": {"color": MUTED},
                    "entrywidthmode": "pixels", "entrywidth": 120},
            xaxis={"fixedrange": True, "showline": True, "linecolor": BORDER, "ticks": "", "tickangle": 0,
                   "tickfont": {"color": MUTED}},
            yaxis={"fixedrange": True, "range": [bottom * 1.12, top * 1.08], "tickprefix": "₱", "tickformat": ",.0f", "gridcolor": "#eceef0",
                   "zeroline": True, "zerolinecolor": BORDER, "tickfont": {"color": MUTED}},
        )
        st.plotly_chart(figure, width="stretch", config=CHART_CONFIG)


def category_section(client, user, spending: dict, total: Decimal, month: date) -> None:
    with card("spending", height="stretch"):
        card_title("Spending by category",
                   f"Largest first, as a share of {peso(total)} spent. Select one to see its transactions."
                   if spending else "")
        if not spending:
            html(f'<div class="muted empty">No expenses recorded in {month_name(month)}.</div>')
            if st.button("Add an expense", icon=":material/add:", key="empty_spending_add"):
                add_dialog(client, user, "expense")
            return
        for number, (category, amount) in enumerate(
                sorted(spending.items(), key=lambda item: item[1], reverse=True)):
            share = float(amount * 100 / total) if total else 0.0
            with st.container(key=f"category_row_{number}", gap=None):
                with st.container(horizontal=True, vertical_alignment="center", gap="medium"):
                    clicked = st.button(category, type="tertiary", key=f"category_{number}",
                                        help=f"See the {category} transactions of {month_name(month)}")
                    st.space("stretch")
                    html(f'<span class="figure">{peso(amount)} <span class="muted">{share:.0f}%</span></span>')
                html(f'<div class="bar"><div class="bar-fill" style="width:{share:.1f}%;background:{EXPENSE}">'
                     "</div></div>")
            if clicked:
                open_category(category, month)


def open_category(category: str, month: date) -> None:
    """Transactions, filtered to one category's expenses in the month."""
    first = month_start(month)
    st.session_state[TRANSACTIONS_FILTER] = {
        "category": category, "start": first, "end": next_month(first) - timedelta(days=1)}
    st.switch_page("pages/2_Transactions.py")


def budget_section(budgets: list[dict], month: date) -> None:
    with card("budgets", height="stretch"):
        card_title("Budgets", f"Spending against each limit in {month_name(month)}.")
        if not budgets:
            html(f'<div class="muted empty">No budgets for {month_name(month)}. A monthly limit per category '
                 "shows how your spending is tracking.</div>")
            st.page_link("pages/3_Budgets.py", label="Set a budget", icon=":material/savings:")
            return
        fraction = month_fraction(month)
        note = ""
        if fraction is not None:
            today = date.today()
            days = calendar.monthrange(today.year, today.month)[1]
            note = f'<div class="ledger-note">The mark on each bar is today: day {today.day} of {days}.</div>'
        html(budget_rows_html(budgets, fraction) + note)


def recent_section(transactions: list[dict]) -> None:
    with card("recent"):
        card_title("Recent transactions", "The latest 5 across all months.")
        if not transactions:
            html('<div class="muted empty">No transactions yet. Add them one by one or import a CSV '
                 "from your bank.</div>")
            st.page_link("pages/2_Transactions.py", label="Go to transactions", icon=":material/receipt_long:")
            return
        rows = []
        for row in transactions:
            amount = to_money(row["amount"])
            income = row["type"] == "income"
            rows.append(
                "<tr>"
                f'<td class="date">{escape(str(row["transaction_date"]))}</td>'
                f'<td>{escape(row["description"] or "")}</td>'
                f'<td class="muted category">{escape(row["category"])}</td>'
                f'<td class="num{" accent" if income else ""}">{peso(amount if income else -amount)}</td>'
                "</tr>"
            )
        html('<div class="table-scroll"><table class="ledger-table"><thead><tr><th>Date</th>'
             '<th>Description</th><th class="category">Category</th><th class="num">Amount</th></tr></thead>'
             f'<tbody>{"".join(rows)}</tbody></table></div>')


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
    st.info("Please log in to see your dashboard.")
    st.stop()

# Title, month and the one primary action on one row, which wraps on narrow screens.
title_slot, actions = header_row("dashboard_header")
with actions:
    month = month_picker("dashboard_month")
    if st.button("Add transaction", type="primary", icon=":material/add:"):
        add_dialog(client, user)
title_slot.title(month_name(month), anchor=False)

notice = st.session_state.pop("dashboard_notice", None)
if notice:
    st.success(notice)

previous_month = (month - timedelta(days=1)).replace(day=1)

# Load everything before drawing, so a failure never leaves a half-filled page.
try:
    summary = get_summary(client, user.id, month)
    spending = get_spending_by_category(client, user.id, month)
    budgets = get_budget_status(client, user.id, month)
    recent = get_recent_transactions(client, user.id)
    comparison = compare_months(client, user.id, previous_month, month)
    trend = [(m, get_summary(client, user.id, m)) for m in months_ending(month, TREND_MONTHS)]
    # Balance: every recorded transaction up to the end of the month.
    progress = get_setup_progress(client, user.id)
    rows = list_transactions(client, user.id, before=next_month(month_start(month)))
    balance = sum(
        (to_money(r["amount"]) * (1 if r["type"] == "income" else -1) for r in rows),
        Decimal("0.00"),
    )
except Exception as error:
    st.error(f"Could not load your dashboard: {error}")
    st.stop()

setup_section(client, user, progress)
stats_section(balance, summary, comparison, month)
ask_section(client, user)
trend_section(client, user, trend, month)

left, right = st.columns(2, gap="medium")
with left:
    category_section(client, user, spending, summary["expenses"], month)
with right:
    budget_section(budgets, month)

recent_section(recent)
