from datetime import date

import streamlit as st

from db.supabase_client import get_supabase_client
from services.auth import current_user
from services.transactions import (
    CATEGORIES,
    CSV_COLUMNS,
    MAX_AMOUNT,
    add_transaction,
    delete_transaction,
    import_transactions,
    list_transactions,
    parse_transaction_csv,
    split_duplicates,
    update_transaction,
)

ROWS_PER_PAGE = 20
COLUMN_WIDTHS = [2.6, 3, 1.8, 2.4, 2.1, 1, 1]

st.set_page_config(layout="wide")


def amount_input(label: str, value, key: str):
    return st.number_input(
        label,
        min_value=0.01,
        max_value=float(MAX_AMOUNT),
        value=value,
        step=0.01,
        format="%.2f",
        key=key,
    )


def add_section(client, user) -> None:
    st.subheader("Add a transaction")
    if st.session_state.pop("transaction_added", False):
        st.success("Transaction added.")

    # The type is outside the form so the category list updates as soon as it changes.
    kind = st.selectbox(
        "Type",
        ["expense", "income"],
        format_func=str.capitalize,
        key="transaction_type",
    )

    # A new number after each successful add gives the form fresh, empty fields,
    # while a failed add keeps what was typed.
    form_number = st.session_state.setdefault("transaction_form_number", 0)

    with st.form(f"add_transaction_{form_number}"):
        transaction_date = st.date_input(
            "Date", format="YYYY-MM-DD", key=f"date_{form_number}"
        )
        description = st.text_input("Description", key=f"description_{form_number}")
        amount = amount_input("Amount (₱)", None, f"amount_{form_number}")
        category = st.selectbox(
            "Category", CATEGORIES[kind], key=f"category_{kind}_{form_number}"
        )
        submitted = st.form_submit_button("Add transaction")

    if not submitted:
        return
    if transaction_date is None:
        st.error("Enter a date.")
        return
    try:
        add_transaction(
            client, user.id, transaction_date, description, amount, kind, category
        )
    except ValueError as error:
        st.error(str(error))
    except Exception as error:
        st.error(f"Could not add the transaction: {error}")
    else:
        st.session_state["transaction_added"] = True
        st.session_state["transaction_form_number"] = form_number + 1
        st.rerun()


def preview_table(rows: list[dict]) -> None:
    st.dataframe(
        [
            {
                "Date": row["transaction_date"],
                "Description": row["description"] or "",
                "Type": row["type"].capitalize(),
                "Category": row["category"],
                "Amount (₱)": f"{float(row['amount']):,.2f}",
            }
            for row in rows
        ],
        hide_index=True,
        width="stretch",
    )


def import_section(client, user) -> None:
    st.subheader("Import from CSV")
    st.caption(
        f"Columns: {', '.join(CSV_COLUMNS)}. Dates as YYYY-MM-DD, type as income "
        "or expense, and a category from that type's list."
    )

    summary = st.session_state.pop("import_summary", None)
    if summary:
        st.success(
            f"Imported {summary['imported']}. "
            f"Skipped as duplicates: {summary['skipped']}. "
            f"Rows with errors: {summary['errors']}."
        )

    # A new key after each import empties the uploader.
    upload_number = st.session_state.setdefault("upload_number", 0)
    file = st.file_uploader("CSV file", type="csv", key=f"csv_{upload_number}")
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
            [
                {
                    "Line": row["line"],
                    **{name.capitalize(): row[name] for name in CSV_COLUMNS},
                }
                for row in errors
            ],
            hide_index=True,
            width="stretch",
        )
    if not new:
        st.info("There is nothing new to import.")

    if not st.button("Confirm import", key="confirm_import", disabled=not new):
        return
    try:
        result = import_transactions(client, user.id, valid)
    except Exception as error:
        st.error(
            f"The import stopped: {error}. Some rows may have been saved; "
            "importing the same file again skips those."
        )
    else:
        st.session_state["import_summary"] = {**result, "errors": len(errors)}
        st.session_state["upload_number"] = upload_number + 1
        st.rerun()


def filter_controls(transactions: list[dict]) -> list[dict]:
    """Show the filters and return the transactions that match them."""
    from_column, to_column, type_column, category_column = st.columns(4)
    start = from_column.date_input(
        "From", value=None, format="YYYY-MM-DD", key="filter_from"
    )
    end = to_column.date_input("To", value=None, format="YYYY-MM-DD", key="filter_to")
    kind = type_column.selectbox(
        "Show type",
        ["all", "income", "expense"],
        format_func=str.capitalize,
        key="filter_type",
    )
    kinds = list(CATEGORIES) if kind == "all" else [kind]
    category = category_column.selectbox(
        "Show category",
        ["All"] + [name for k in kinds for name in CATEGORIES[k]],
        key="filter_category",
    )

    if start and end and start > end:
        st.warning("The 'From' date is after the 'To' date.")

    # Go back to the first page whenever the filters change.
    chosen = (start, end, kind, category)
    if st.session_state.get("filter_chosen") != chosen:
        st.session_state["filter_chosen"] = chosen
        st.session_state["page_number"] = 1

    return [
        row
        for row in transactions
        if (start is None or row["transaction_date"] >= start.isoformat())
        and (end is None or row["transaction_date"] <= end.isoformat())
        and (kind == "all" or row["type"] == kind)
        and (category == "All" or row["category"] == category)
    ]


def start_action(action: str, transaction_id: str) -> None:
    # Only one edit or delete is open at a time.
    st.session_state["row_action"] = (action, transaction_id)


def close_action(message: str | None = None) -> None:
    st.session_state.pop("row_action", None)
    if message:
        st.session_state["row_message"] = message


def edit_panel(client, row: dict) -> None:
    key = f"edit_{row['id']}"
    with st.container(border=True):
        st.write("Edit transaction")
        types = ["expense", "income"]
        kind = st.selectbox(
            "Type",
            types,
            index=types.index(row["type"]),
            format_func=str.capitalize,
            key=f"{key}_type",
        )
        with st.form(f"{key}_form"):
            transaction_date = st.date_input(
                "Date",
                value=date.fromisoformat(row["transaction_date"]),
                min_value=date(1900, 1, 1),
                max_value=date(2100, 12, 31),
                format="YYYY-MM-DD",
                key=f"{key}_date",
            )
            description = st.text_input(
                "Description",
                value=row["description"] or "",
                key=f"{key}_description",
            )
            amount = amount_input("Amount (₱)", float(row["amount"]), f"{key}_amount")
            options = CATEGORIES[kind]
            category = st.selectbox(
                "Category",
                options,
                index=(
                    options.index(row["category"])
                    if row["category"] in options
                    else 0
                ),
                key=f"{key}_category_{kind}",
            )
            save_column, cancel_column = st.columns(2)
            save = save_column.form_submit_button("Save changes")
            cancel = cancel_column.form_submit_button("Cancel")

    if cancel:
        close_action()
        st.rerun()
    if not save:
        return
    if transaction_date is None:
        st.error("Enter a date.")
        return
    try:
        update_transaction(
            client,
            row["id"],
            transaction_date=transaction_date,
            description=description,
            amount=amount,
            type=kind,
            category=category,
        )
    except ValueError as error:
        st.error(str(error))
    except Exception as error:
        st.error(f"Could not save the changes: {error}")
    else:
        close_action("Transaction updated.")
        st.rerun()


def delete_panel(client, row: dict) -> None:
    with st.container(border=True):
        st.warning("Delete this transaction? This cannot be undone.")
        confirm_column, cancel_column = st.columns(2)
        confirm = confirm_column.button("Yes, delete", key="confirm_delete")
        cancel_column.button("Keep it", key="cancel_delete", on_click=close_action)

    if not confirm:
        return
    try:
        delete_transaction(client, row["id"])
    except Exception as error:
        st.error(f"Could not delete the transaction: {error}")
    else:
        close_action("Transaction deleted.")
        st.rerun()


def transaction_table(client, rows: list[dict]) -> None:
    pages = (len(rows) - 1) // ROWS_PER_PAGE + 1
    page = 1
    if pages > 1:
        if st.session_state.get("page_number", 1) > pages:
            st.session_state["page_number"] = pages
        page = st.number_input(
            f"Page (of {pages})", min_value=1, max_value=pages, key="page_number"
        )
    st.caption(f"{len(rows)} transaction(s)")

    header = st.columns(COLUMN_WIDTHS)
    for column, title in zip(
        header, ["Date", "Description", "Type", "Category", "Amount (₱)"]
    ):
        column.markdown(f"**{title}**")

    action = st.session_state.get("row_action")
    for row in rows[(page - 1) * ROWS_PER_PAGE : page * ROWS_PER_PAGE]:
        columns = st.columns(COLUMN_WIDTHS)
        # st.text shows user-entered text exactly as typed, not as Markdown.
        columns[0].text(row["transaction_date"])
        columns[1].text(row["description"] or "")
        columns[2].text(row["type"].capitalize())
        columns[3].text(row["category"])
        columns[4].text(f"{float(row['amount']):,.2f}")
        columns[5].button(
            "",
            icon=":material/edit:",
            help="Edit",
            key=f"open_edit_{row['id']}",
            on_click=start_action,
            args=("edit", row["id"]),
        )
        columns[6].button(
            "",
            icon=":material/delete:",
            help="Delete",
            key=f"open_delete_{row['id']}",
            on_click=start_action,
            args=("delete", row["id"]),
        )
        if action == ("edit", row["id"]):
            edit_panel(client, row)
        elif action == ("delete", row["id"]):
            delete_panel(client, row)


st.title("Transactions")

user = None
if "user" in st.session_state:
    try:
        client = get_supabase_client()
    except Exception as error:
        st.error(f"Could not set up Supabase: {error}")
        st.stop()
    user = current_user(client)

if not user:
    st.info("Please log in on the Home page to see your transactions.")
    st.stop()

add_section(client, user)
import_section(client, user)

st.subheader("Your transactions")
message = st.session_state.pop("row_message", None)
if message:
    st.success(message)

try:
    transactions = list_transactions(client, user.id)
except Exception as error:
    st.error(f"Could not load your transactions: {error}")
    st.stop()

if not transactions:
    st.info("No transactions yet.")
    st.stop()

matching = filter_controls(transactions)
if matching:
    transaction_table(client, matching)
else:
    st.info("No transactions match these filters.")
