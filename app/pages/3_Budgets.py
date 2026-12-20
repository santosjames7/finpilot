import calendar
from datetime import date
from decimal import ROUND_DOWN, Decimal

import streamlit as st

from db.supabase_client import get_supabase_client
from services.auth import current_user
from services.budgets import delete_budget, get_budget_status, set_budget
from services.transactions import EXPENSE_CATEGORIES, MAX_AMOUNT

st.set_page_config(layout="wide")


def peso(value: Decimal) -> str:
    return f"{'-' if value < 0 else ''}₱{abs(value):,.2f}"


def amount_input(value, key: str):
    return st.number_input(
        "Monthly limit (₱)",
        min_value=0.01,
        max_value=float(MAX_AMOUNT),
        value=value,
        step=0.01,
        format="%.2f",
        key=key,
    )


def month_selector() -> date:
    today = date.today()
    month_column, year_column = st.columns(2)
    month = month_column.selectbox(
        "Month",
        range(1, 13),
        index=today.month - 1,
        format_func=lambda number: calendar.month_name[number],
        key="budget_month",
    )
    years = list(range(today.year - 5, today.year + 3))
    year = year_column.selectbox(
        "Year", years, index=years.index(today.year), key="budget_year"
    )
    return date(year, month, 1)


def start_action(action: str, budget_id: str) -> None:
    # Only one edit or delete is open at a time.
    st.session_state["budget_action"] = (action, budget_id)


def close_action(message: str | None = None) -> None:
    st.session_state.pop("budget_action", None)
    if message:
        st.session_state["budget_message"] = message


def save_budget(client, user, month: date, category: str, amount) -> bool:
    """Save a budget, showing any problem. Returns True when saved."""
    try:
        set_budget(client, user.id, month, category, amount)
    except ValueError as error:
        st.error(str(error))
    except Exception as error:
        st.error(f"Could not save the budget: {error}")
    else:
        return True
    return False


def set_budget_section(client, user, month: date) -> None:
    st.subheader("Set a budget")
    st.caption("Setting a category that already has a budget replaces its limit.")
    form_number = st.session_state.setdefault("budget_form_number", 0)
    with st.form(f"set_budget_{form_number}"):
        category = st.selectbox(
            "Category", EXPENSE_CATEGORIES, key=f"budget_category_{form_number}"
        )
        amount = amount_input(None, f"budget_amount_{form_number}")
        submitted = st.form_submit_button("Save budget")

    if submitted and save_budget(client, user, month, category, amount):
        st.session_state["budget_form_number"] = form_number + 1
        st.session_state["budget_message"] = f"Budget saved for {category}."
        st.rerun()


def edit_panel(client, user, month: date, budget: dict) -> None:
    with st.form(f"edit_budget_{budget['id']}"):
        amount = amount_input(float(budget["limit"]), f"edit_amount_{budget['id']}")
        save_column, cancel_column = st.columns(2)
        save = save_column.form_submit_button("Save changes")
        cancel = cancel_column.form_submit_button("Cancel")

    if cancel:
        close_action()
        st.rerun()
    if save and save_budget(client, user, month, budget["category"], amount):
        close_action("Budget updated.")
        st.rerun()


def delete_panel(client, budget: dict) -> None:
    st.warning("Delete this budget? Your transactions are not affected.")
    confirm_column, cancel_column = st.columns(2)
    confirm = confirm_column.button("Yes, delete", key="confirm_budget_delete")
    cancel_column.button("Keep it", key="cancel_budget_delete", on_click=close_action)

    if not confirm:
        return
    try:
        delete_budget(client, budget["id"])
    except Exception as error:
        st.error(f"Could not delete the budget: {error}")
    else:
        close_action("Budget deleted.")
        st.rerun()


def budget_card(client, user, month: date, budget: dict) -> None:
    # Rounded down, so 89.96% is not shown as 90.0% without a warning.
    used = budget["utilization"].quantize(Decimal("0.1"), rounding=ROUND_DOWN)
    with st.container(border=True):
        title_column, edit_column, delete_column = st.columns([8, 1, 1])
        title_column.markdown(f"**{budget['category']}**")
        edit_column.button(
            "",
            icon=":material/edit:",
            help="Edit",
            key=f"edit_budget_open_{budget['id']}",
            on_click=start_action,
            args=("edit", budget["id"]),
        )
        delete_column.button(
            "",
            icon=":material/delete:",
            help="Delete",
            key=f"delete_budget_open_{budget['id']}",
            on_click=start_action,
            args=("delete", budget["id"]),
        )

        for column, label, value in zip(
            st.columns(4),
            ["Limit", "Spent", "Remaining", "Used"],
            [
                peso(budget["limit"]),
                peso(budget["spent"]),
                peso(budget["remaining"]),
                f"{used:,}%",
            ],
        ):
            column.caption(label)
            column.text(value)
        st.progress(min(float(budget["utilization"]) / 100, 1.0))

        if budget["status"] == "over":
            st.error(
                f"Over budget by {peso(-budget['remaining'])}.",
                icon=":material/error:",
            )
        elif budget["status"] == "near":
            st.warning("Close to the limit (90% or more used).", icon="⚠️")

        action = st.session_state.get("budget_action")
        if action == ("edit", budget["id"]):
            edit_panel(client, user, month, budget)
        elif action == ("delete", budget["id"]):
            delete_panel(client, budget)


st.title("Budgets")

user = None
if "user" in st.session_state:
    try:
        client = get_supabase_client()
    except Exception as error:
        st.error(f"Could not set up Supabase: {error}")
        st.stop()
    user = current_user(client)

if not user:
    st.info("Please log in on the Home page to see your budgets.")
    st.stop()

month = month_selector()
set_budget_section(client, user, month)

st.subheader(f"Budgets for {calendar.month_name[month.month]} {month.year}")
message = st.session_state.pop("budget_message", None)
if message:
    st.success(message)

try:
    budgets = get_budget_status(client, user.id, month)
except Exception as error:
    st.error(f"Could not load your budgets: {error}")
    st.stop()

if not budgets:
    st.info("No budgets for this month yet.")
for budget in budgets:
    budget_card(client, user, month, budget)
