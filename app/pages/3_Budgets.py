"""Budgets: a monthly limit per expense category, and how spending tracks against it.

Layout rules: docs/design.md.
"""

import calendar
from datetime import date
from decimal import Decimal

import streamlit as st

from db.supabase_client import get_supabase_client
from services.auth import current_user
from services.budgets import delete_budget, get_budget_status, set_budget, to_money
from services.transactions import EXPENSE_CATEGORIES, MAX_AMOUNT
from styles import card
from ui import (
    budget_rows_html,
    card_title,
    forget_fields,
    header_row,
    html,
    month_fraction,
    month_name,
    month_picker,
    peso,
)

st.set_page_config(layout="wide")


def notify(message: str) -> None:
    """Show a message above the budgets after the next rerun."""
    st.session_state["budget_message"] = message


def limit_input(value, key: str):
    return st.number_input("Monthly limit (₱)", min_value=0.01, max_value=float(MAX_AMOUNT), value=value,
                           step=0.01, format="%.2f", key=key)


def save(client, user, month: date, category: str, amount) -> bool:
    """Save a budget, showing any problem. Returns True when saved."""
    if amount is None:
        st.error("Enter a monthly limit.")
        return False
    try:
        set_budget(client, user.id, month, category, amount)
    except ValueError as error:
        st.error(str(error))
    except Exception as error:
        st.error(f"Could not save the budget: {error}")
    else:
        return True
    return False


# --- Dialogs --------------------------------------------------------------------


@st.dialog("Set a budget")
def set_dialog(client, user, month: date, existing: dict) -> None:
    st.caption(f"A monthly limit for one expense category in {month_name(month)}.")
    category = st.selectbox("Category", EXPENSE_CATEGORIES, key="set_budget_category")
    if category in existing:
        st.caption(f"{category} already has a limit of {peso(existing[category])}; saving replaces it.")
    amount = limit_input(None, "set_budget_amount")
    if st.button("Save budget", type="primary", width="stretch") and save(client, user, month, category, amount):
        forget_fields("set_budget")
        notify(f"Budget saved: {peso(to_money(amount))} for {category} in {month_name(month)}.")
        st.rerun()


@st.dialog("Edit budget")
def edit_dialog(client, user, month: date, budget: dict) -> None:
    st.caption(f"{budget['category']}, {month_name(month)}. Spent so far: {peso(budget['spent'])}.")
    prefix = f"edit_budget_{budget['id']}"
    amount = limit_input(float(budget["limit"]), f"{prefix}_amount")
    if st.button("Save changes", type="primary", width="stretch") and save(
            client, user, month, budget["category"], amount):
        forget_fields(prefix)
        notify(f"Budget updated: {peso(to_money(amount))} for {budget['category']}.")
        st.rerun()


@st.dialog("Delete budget?")
def delete_dialog(client, month: date, budget: dict) -> None:
    st.write(f"The {peso(budget['limit'])} limit for {budget['category']} in {month_name(month)}.")
    st.caption("Your transactions are not affected.")
    with st.container(horizontal=True, horizontal_alignment="right"):
        cancel = st.button("Keep it")
        confirm = st.button("Delete", type="primary", icon=":material/delete:")
    if cancel:
        st.rerun()
    if not confirm:
        return
    try:
        delete_budget(client, budget["id"])
    except Exception as error:
        st.error(f"Could not delete the budget: {error}")
    else:
        notify(f"Budget deleted: {budget['category']}.")
        st.rerun()


# --- Rows -----------------------------------------------------------------------


def budget_row(client, user, month: date, budget: dict, fraction: float | None) -> None:
    # The figures, bar and status on the left; edit and delete on the right.
    with st.container(horizontal=True, vertical_alignment="center", gap="small", wrap=False,
                      key=f"budget_row_{budget['id']}"):
        with st.container(width="stretch"):
            html(budget_rows_html([budget], fraction))
        if st.button("", icon=":material/edit:", help=f"Edit {budget['category']}", type="tertiary",
                     key=f"edit_{budget['id']}"):
            edit_dialog(client, user, month, budget)
        if st.button("", icon=":material/delete:", help=f"Delete {budget['category']}", type="tertiary",
                     key=f"delete_{budget['id']}"):
            delete_dialog(client, month, budget)


def totals_note(budgets: list[dict]) -> str:
    limit = sum((b["limit"] for b in budgets), Decimal("0.00"))
    spent = sum((b["spent"] for b in budgets), Decimal("0.00"))
    over = sum(1 for b in budgets if b["status"] == "over")
    note = f"{peso(spent)} spent of {peso(limit)} across {len(budgets)} budget(s)."
    if over:
        note += f" {over} over the limit."
    return note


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
    st.title("Budgets")
    st.info("Please log in to see your budgets.")
    st.stop()

title_slot, actions = header_row("budgets_header")
with actions:
    month = month_picker("budget_month")
    set_clicked = st.button("Set a budget", type="primary", icon=":material/add:")
title_slot.title("Budgets", anchor=False)

message = st.session_state.pop("budget_message", None)
if message:
    st.success(message)

try:
    budgets = get_budget_status(client, user.id, month)
except Exception as error:
    st.error(f"Could not load your budgets: {error}")
    st.stop()

existing = {b["category"]: b["limit"] for b in budgets}
if set_clicked:
    set_dialog(client, user, month, existing)

with card("budget_list"):
    if not budgets:
        card_title(f"No budgets for {month_name(month)}")
        html('<div class="muted empty">A monthly limit per expense category shows how your spending '
             "is tracking, with a mark for how much of the month has passed.</div>")
        if st.button("Set a budget", icon=":material/add:", key="empty_set"):
            set_dialog(client, user, month, existing)
        st.stop()

    card_title(month_name(month), totals_note(budgets))
    fraction = month_fraction(month)
    for budget in budgets:
        budget_row(client, user, month, budget, fraction)
    if fraction is not None:
        today = date.today()
        days = calendar.monthrange(today.year, today.month)[1]
        html(f'<div class="ledger-note">The mark on each bar is today: day {today.day} of {days}.</div>')
