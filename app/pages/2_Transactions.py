import streamlit as st

from db.supabase_client import get_supabase_client
from services.auth import current_user
from services.transactions import (
    CATEGORIES,
    MAX_AMOUNT,
    add_transaction,
    list_transactions,
)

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

st.subheader("Add a transaction")
if st.session_state.pop("transaction_added", False):
    st.success("Transaction added.")

# The type is outside the form so the category list updates as soon as it changes.
kind = st.selectbox(
    "Type", ["expense", "income"], format_func=str.capitalize, key="transaction_type"
)

# A new number after each successful add gives the form fresh, empty fields,
# while a failed add keeps what was typed.
form_number = st.session_state.setdefault("transaction_form_number", 0)

with st.form(f"add_transaction_{form_number}"):
    transaction_date = st.date_input(
        "Date", format="YYYY-MM-DD", key=f"date_{form_number}"
    )
    description = st.text_input("Description", key=f"description_{form_number}")
    amount = st.number_input(
        "Amount (₱)",
        min_value=0.01,
        max_value=float(MAX_AMOUNT),
        value=None,
        step=0.01,
        format="%.2f",
        key=f"amount_{form_number}",
    )
    category = st.selectbox(
        "Category", CATEGORIES[kind], key=f"category_{kind}_{form_number}"
    )
    submitted = st.form_submit_button("Add transaction")

if submitted:
    if transaction_date is None:
        st.error("Enter a date.")
    else:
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

st.subheader("Your transactions")
try:
    transactions = list_transactions(client, user.id)
except Exception as error:
    st.error(f"Could not load your transactions: {error}")
    st.stop()

if not transactions:
    st.info("No transactions yet.")
else:
    st.dataframe(
        [
            {
                "Date": row["transaction_date"],
                "Description": row["description"] or "",
                "Type": row["type"].capitalize(),
                "Category": row["category"],
                "Amount (₱)": float(row["amount"]),  # display only
            }
            for row in transactions
        ],
        column_config={"Amount (₱)": st.column_config.NumberColumn(format="%.2f")},
        hide_index=True,
        width="stretch",
    )
