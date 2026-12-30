"""Transactions: the table first, with filters, add, edit, delete and CSV import.

Layout rules: docs/design.md.
"""

from datetime import date

import streamlit as st

from add_form import add_transaction_form
from db.supabase_client import get_supabase_client
from services.auth import current_user
from services.budgets import to_money
from services.transactions import (
    CATEGORIES,
    CSV_COLUMNS,
    delete_transaction,
    import_transactions,
    list_transactions,
    parse_transaction_csv,
    split_duplicates,
    update_transaction,
)
from styles import card
from ui import (
    TRANSACTIONS_FILTER,
    card_title,
    forget_fields,
    header_row,
    html,
    peso,
    totals_html,
    transaction_fields,
    transaction_notice,
)

ROWS_PER_PAGE = 20
ROW_HEIGHT = 36

# The tabs replace a type filter: (label, type shown, type a new transaction starts with).
TABS = {"All": (None, "expense"), "Expenses": ("expense", "expense"), "Income": ("income", "income")}
TAB_KEY = "transactions_tab"

st.set_page_config(layout="wide")


def notify(message: str) -> None:
    """Show a message above the table after the next rerun."""
    st.session_state["transactions_notice"] = message


def table_key() -> str:
    return f"transactions_table_{st.session_state.get('table_version', 0)}"


def clear_selection() -> None:
    # A new key gives a fresh table, so no row stays ticked on screen either.
    st.session_state["table_version"] = st.session_state.get("table_version", 0) + 1


def current_tab() -> str:
    tab = st.session_state.get(TAB_KEY, "All")
    return tab if tab in TABS else "All"


def tab_categories(tab: str) -> list[str]:
    kind = TABS[tab][0]
    return [name for k in ([kind] if kind else list(CATEGORIES)) for name in CATEGORIES[k]]


# --- Dialogs --------------------------------------------------------------------


def after_add(notice: str) -> None:
    clear_selection()  # rows move when one is added, so a kept selection could point at another
    notify(notice)


@st.dialog("Add transaction", on_dismiss=lambda: forget_fields("new"))
def add_dialog(client, user) -> None:
    # Starts with the type of the tab shown (expense on All).
    add_transaction_form(client, user, "new", TABS[current_tab()][1], on_saved=after_add)


@st.dialog("Edit transaction")
def edit_dialog(client, row: dict) -> None:
    prefix = f"edit_{row['id']}"
    kind, transaction_date, description, amount, category = transaction_fields(prefix, row)
    if not st.button("Save changes", type="primary", width="stretch"):
        return
    if transaction_date is None or amount is None:
        st.error("Enter a date and an amount.")
        return
    try:
        update_transaction(client, row["id"], transaction_date=transaction_date, description=description,
                           amount=amount, type=kind, category=category)
    except ValueError as error:
        st.error(str(error))
    except Exception as error:
        st.error(f"Could not save the changes: {error}")
    else:
        forget_fields(prefix)
        clear_selection()
        notify(transaction_notice("Updated to", kind, amount, category))
        st.rerun()


@st.dialog("Delete transaction?")
def delete_dialog(client, row: dict) -> None:
    # st.text shows the description exactly as typed, not as Markdown.
    st.text(f"{row['description'] or row['category']} · {row['transaction_date']} · {signed_amount(row)}")
    st.caption("This cannot be undone.")
    with st.container(horizontal=True, horizontal_alignment="right"):
        cancel = st.button("Keep it")
        confirm = st.button("Delete", type="primary", icon=":material/delete:")
    if cancel:
        st.rerun()
    if not confirm:
        return
    try:
        delete_transaction(client, row["id"])
    except Exception as error:
        st.error(f"Could not delete the transaction: {error}")
    else:
        clear_selection()
        notify(f"Deleted the {peso(to_money(row['amount']))} {row['type']} of {row['transaction_date']}.")
        st.rerun()


def preview_table(rows: list[dict]) -> None:
    st.dataframe(
        [
            {
                "Date": row["transaction_date"],
                "Description": row["description"] or "",
                "Type": row["type"].capitalize(),
                "Category": row["category"],
                "Amount": peso(to_money(row["amount"])),
            }
            for row in rows
        ],
        hide_index=True,
        width="stretch",
        column_config={"Amount": st.column_config.TextColumn(alignment="right")},
    )


@st.dialog("Import from CSV", width="large")
def import_dialog(client, user) -> None:
    st.caption(
        f"Columns: {', '.join(CSV_COLUMNS)}. Dates as YYYY-MM-DD, type as income or expense, "
        "and a category from that type's list. Rows already saved are skipped."
    )
    file = st.file_uploader("CSV file", type="csv", key="csv_file")
    if file is None:
        return

    try:
        valid, errors = parse_transaction_csv(file)
        new, duplicates = split_duplicates(client, user.id, valid)
    except ValueError as error:
        st.error(str(error))
        return
    except Exception as error:
        st.error(f"Could not check the file: {error}")
        return

    if new:
        st.write(f"**Will be imported ({len(new)})**")
        preview_table(new)
    if duplicates:
        st.write(f"**Already saved, will be skipped ({len(duplicates)})**")
        preview_table(duplicates)
    if errors:
        st.write(f"**Rows with errors, will not be imported ({len(errors)})**")
        # The reasons are plain text so that long ones wrap instead of being cut off.
        with st.container(height="content" if len(errors) <= 8 else 250):
            for row in errors:
                st.text(f"Line {row['line']}: {row['reason']}")
        st.dataframe(
            [{"Line": row["line"], **{name.capitalize(): row[name] for name in CSV_COLUMNS}} for row in errors],
            hide_index=True,
            width="stretch",
        )
    if not new:
        st.info("There is nothing new to import.")

    if not st.button(f"Import {len(new)} transaction(s)", type="primary", disabled=not new,
                     key="confirm_import"):
        return
    try:
        result = import_transactions(client, user.id, valid)
    except Exception as error:
        st.error(
            f"The import stopped: {error}. Some rows may have been saved; "
            "importing the same file again skips those."
        )
    else:
        st.session_state.pop("csv_file", None)
        clear_selection()
        notify(f"Imported {result['imported']}. Skipped as duplicates: {result['skipped']}. "
               f"Rows with errors: {len(errors)}.")
        st.rerun()


# --- Table ----------------------------------------------------------------------


def signed_amount(row: dict) -> str:
    amount = to_money(row["amount"])
    return peso(amount if row["type"] == "income" else -amount)


def apply_handoff() -> None:
    """Set the filters the Dashboard asked for (a category and a month), once."""
    wanted = st.session_state.pop(TRANSACTIONS_FILTER, None)
    if not wanted:
        return
    category = wanted["category"]
    st.session_state[TAB_KEY] = "Expenses"
    st.session_state["filter_dates"] = (wanted["start"], wanted["end"])
    st.session_state["filter_category"] = category if category in CATEGORIES["expense"] else "All"


def filter_controls(transactions: list[dict], tab: str) -> list[dict]:
    """The filters on one row; returns the tab's transactions that match them."""
    kind = TABS[tab][0]
    # Dates stay when the tab changes; a category that does not fit the tab goes back to All.
    if st.session_state.get("filter_category", "All") not in ["All"] + tab_categories(tab):
        st.session_state["filter_category"] = "All"
    with st.container(horizontal=True, vertical_alignment="bottom", gap="small", key="filters"):
        dates = st.date_input("Dates", value=(), format="YYYY-MM-DD", width=244, key="filter_dates")
        category = st.selectbox("Category", ["All"] + tab_categories(tab), width=200, key="filter_category")

    # A range still being picked has only its first date.
    start = dates[0] if len(dates) > 0 else None
    end = dates[1] if len(dates) > 1 else None

    # Back to the first page, with no row selected, whenever the tab or a filter
    # changes: Edit and Delete can never act on a row that is no longer shown.
    chosen = (start, end, tab, category)
    if st.session_state.get("filter_chosen") != chosen:
        st.session_state["filter_chosen"] = chosen
        st.session_state["page_number"] = 1
        clear_selection()

    return [
        row
        for row in transactions
        if (start is None or row["transaction_date"] >= start.isoformat())
        and (end is None or row["transaction_date"] <= end.isoformat())
        and (kind is None or row["type"] == kind)
        and (category == "All" or row["category"] == category)
    ]


def transaction_table(client, rows: list[dict], tab: str) -> None:
    pages = (len(rows) - 1) // ROWS_PER_PAGE + 1
    if st.session_state.get("page_number", 1) > pages:  # after a delete or a filter
        st.session_state["page_number"] = pages
    page = st.session_state.get("page_number", 1)
    shown = rows[(page - 1) * ROWS_PER_PAGE: page * ROWS_PER_PAGE]

    # Edit and delete act on the selected row.
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="table_actions"):
        html(totals_html(rows, TABS[tab][0]))
        st.space("stretch")
        selection = st.session_state.get(table_key())
        picked = selection["selection"]["rows"] if selection else []
        row = shown[picked[0]] if picked and picked[0] < len(shown) else None
        if st.button("Edit", icon=":material/edit:", disabled=row is None, key="edit_selected"):
            edit_dialog(client, row)
        if st.button("Delete", icon=":material/delete:", disabled=row is None, key="delete_selected"):
            delete_dialog(client, row)

    html('<div class="muted table-hint">Select a row to edit or delete it.</div>')
    # The table shows stored text exactly as typed: cells are never Markdown or HTML.
    st.dataframe(
        [
            {
                "Date": row["transaction_date"],
                "Description": row["description"] or "",
                # The sign shows the type: income positive, expenses with a minus.
                # Amount comes before Category so a phone shows it without scrolling.
                "Amount": signed_amount(row),
                "Category": row["category"],
            }
            for row in shown
        ],
        hide_index=True,
        width="stretch",
        row_height=ROW_HEIGHT,
        height=(len(shown) + 1) * ROW_HEIGHT + 3,  # the whole page of rows, with no inner scrolling
        on_select="rerun",
        selection_mode="single-row",
        key=table_key(),
        column_config={
            "Date": st.column_config.TextColumn(width="small"),
            "Description": st.column_config.TextColumn(width=120),
            "Amount": st.column_config.TextColumn(alignment="right"),
        },
    )

    if pages > 1:
        with st.container(horizontal=True, horizontal_alignment="right", vertical_alignment="center"):
            st.number_input(f"Page (of {pages})", min_value=1, max_value=pages, width=140,
                            key="page_number", on_change=clear_selection)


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
    st.title("Transactions")
    st.info("Please log in to see your transactions.")
    st.stop()

title_slot, actions = header_row("transactions_header")
with actions:
    if st.button("Import CSV", icon=":material/upload_file:"):
        import_dialog(client, user)
    if st.button("Add transaction", type="primary", icon=":material/add:"):
        add_dialog(client, user)
title_slot.title("Transactions", anchor=False)

notice = st.session_state.pop("transactions_notice", None)
if notice:
    st.success(notice)

try:
    transactions = list_transactions(client, user.id)
except Exception as error:
    st.error(f"Could not load your transactions: {error}")
    st.stop()

apply_handoff()  # before the tabs and filters are drawn
with card("transactions"):
    if not transactions:
        card_title("No transactions yet")
        html('<div class="muted empty">Add your income and spending one by one, or import a CSV '
             "from your bank with Import CSV above.</div>")
        if st.button("Add transaction", icon=":material/add:", key="empty_add"):
            add_dialog(client, user)
        st.stop()

    # Only the open tab runs (on_change="rerun"), so each tab draws the same filters and table.
    tabs = dict(zip(TABS, st.tabs(list(TABS), key=TAB_KEY, on_change="rerun")))
    tab = current_tab()
    with tabs[tab]:
        matching = filter_controls(transactions, tab)
        if matching:
            transaction_table(client, matching, tab)
        else:
            html('<div class="muted empty">No transactions match these filters.</div>')
            if st.button("Clear filters", icon=":material/filter_alt_off:", key="clear_filters"):
                for key in ("filter_dates", "filter_category"):
                    st.session_state.pop(key, None)
                st.rerun()
