"""The Add transaction form, shared by the Dashboard and the Transactions page.

- The date starts on today; "Save and add another" keeps the date and type.
- The category starts on the last one saved for that type in this session.
- After an expense, the notice says what is left of that category's budget for
  the month, if it has one.

Each page wraps add_transaction_form in its own st.dialog with
on_dismiss=lambda: forget_fields(prefix), so the page's figures are drawn again
when the dialog is closed after "Save and add another" and the next one opens
fresh.
"""

import streamlit as st

from services.budgets import get_budget_status, month_start
from services.transactions import add_transaction
from ui import budget_left_note, forget_fields, transaction_fields, transaction_notice

LAST_CATEGORY = "last_category"  # {type: category}, for this browser session


def saved_notice(client, user_id: str, kind: str, day, amount, category: str) -> str:
    notice = transaction_notice("Added", kind, amount, category)
    if kind != "expense":
        return notice
    try:
        left = budget_left_note(get_budget_status(client, user_id, month_start(day)), category, month_start(day))
    except Exception:
        left = ""  # the transaction is saved; only the budget note is missing
    return f"{notice} {left}" if left else notice


def add_transaction_form(client, user, prefix: str, kind: str = "expense", on_saved=None) -> None:
    """The fields and the two save buttons. on_saved(notice) is called after every
    save with the notice for the page; "Save" then reruns the page, while "Save and
    add another" keeps the dialog open with empty description and amount."""
    state = st.session_state
    round_number = state.get(f"{prefix}_round", 0)
    fields = f"{prefix}_{round_number}"
    following = state.get(f"{prefix}_next", {})
    saved = state.get(f"{prefix}_saved")
    if saved:
        st.success(saved)

    remembered = state.setdefault(LAST_CATEGORY, {})
    kind, day, description, amount, category = transaction_fields(
        fields, kind=following.get("kind", kind), categories=remembered, day=following.get("day"))

    with st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        another = st.button("Save and add another", key=f"{prefix}_save_another")
        save = st.button("Save", type="primary", key=f"{prefix}_save")
    if not (save or another):
        return
    if day is None or amount is None:
        st.error("Enter a date and an amount.")
        return
    try:
        add_transaction(client, user.id, day, description, amount, kind, category)
    except ValueError as error:
        st.error(str(error))
        return
    except Exception as error:
        st.error(f"Could not add the transaction: {error}")
        return

    remembered[kind] = category
    notice = saved_notice(client, user.id, kind, day, amount, category)
    count = state.get(f"{prefix}_count", 0) + 1
    if on_saved:
        on_saved(notice if count == 1 else f"Added {count} transactions. Last one: {notice.removeprefix('Added ')}")

    if another:
        for key in [k for k in state if str(k).startswith(f"{fields}_")]:
            del state[key]  # a fresh description and amount
        state[f"{prefix}_round"] = round_number + 1
        state[f"{prefix}_next"] = {"kind": kind, "day": day}
        state[f"{prefix}_saved"] = notice
        state[f"{prefix}_count"] = count
        st.rerun(scope="fragment")  # only the dialog
    forget_fields(prefix)
    st.rerun()
