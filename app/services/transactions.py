"""Manage a user's transactions through the authenticated Supabase client."""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

EXPENSE_CATEGORIES = [
    "Housing",
    "Food and groceries",
    "Transportation",
    "Utilities",
    "Shopping",
    "Health",
    "Entertainment",
    "Education",
    "Debt payments",
    "Savings",
    "Other",
]
INCOME_CATEGORIES = ["Salary", "Business", "Freelance", "Allowance", "Other income"]
CATEGORIES = {"expense": EXPENSE_CATEGORIES, "income": INCOME_CATEGORIES}

# Largest value the numeric(12,2) column can hold.
MAX_AMOUNT = Decimal("9999999999.99")

PAGE_SIZE = 1000

EDITABLE_FIELDS = {"transaction_date", "description", "amount", "type", "category"}


def _check_category(type: str, category: str) -> None:
    if type not in CATEGORIES:
        raise ValueError("Type must be income or expense.")
    if category not in CATEGORIES[type]:
        raise ValueError(f"'{category}' is not an {type} category.")


def _clean_amount(amount) -> str:
    if amount is None:
        raise ValueError("Enter an amount.")
    value = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if not 0 < value <= MAX_AMOUNT:
        raise ValueError(f"Amount must be between 0.01 and {MAX_AMOUNT:,}.")
    return str(value)  # sent as text so it is never a float


def _clean_description(description: str | None) -> str | None:
    return (description or "").strip() or None


def add_transaction(
    client,
    user_id: str,
    transaction_date: date,
    description: str | None,
    amount,
    type: str,
    category: str,
    source: str = "manual",
) -> None:
    """Insert one transaction. Raises ValueError for invalid input."""
    _check_category(type, category)

    row = {
        "user_id": user_id,
        "transaction_date": transaction_date.isoformat(),
        "description": _clean_description(description),
        "amount": _clean_amount(amount),
        "type": type,
        "category": category,
        "source": source,
    }
    client.table("transactions").insert(row).execute()


def update_transaction(client, transaction_id: str, **fields) -> None:
    """Change some fields of a transaction.

    Raises ValueError for invalid input and LookupError if no row was changed
    (it no longer exists, or Row Level Security hides it from this user).
    """
    unknown = set(fields) - EDITABLE_FIELDS
    if unknown or not fields:
        raise ValueError(f"Cannot update: {', '.join(sorted(unknown)) or 'nothing'}.")
    if "type" in fields or "category" in fields:
        # Checked as a pair, so a category can never end up under the wrong type.
        if not {"type", "category"} <= set(fields):
            raise ValueError("Change type and category together.")
        _check_category(fields["type"], fields["category"])
    if "amount" in fields:
        fields["amount"] = _clean_amount(fields["amount"])
    if "description" in fields:
        fields["description"] = _clean_description(fields["description"])
    if "transaction_date" in fields:
        fields["transaction_date"] = fields["transaction_date"].isoformat()

    response = (
        client.table("transactions").update(fields).eq("id", transaction_id).execute()
    )
    if not response.data:
        raise LookupError("That transaction was not found.")


def delete_transaction(client, transaction_id: str) -> None:
    """Delete a transaction. Raises LookupError if no row was deleted."""
    response = (
        client.table("transactions").delete().eq("id", transaction_id).execute()
    )
    if not response.data:
        raise LookupError("That transaction was not found.")


def list_transactions(client, user_id: str) -> list[dict]:
    """Return all of the user's transactions, most recent first."""
    rows: list[dict] = []
    while True:
        # Supabase caps how many rows one request returns, so read in pages.
        batch = (
            client.table("transactions")
            .select("*")
            .eq("user_id", user_id)
            .order("transaction_date", desc=True)
            .order("created_at", desc=True)
            .order("id")
            .range(len(rows), len(rows) + PAGE_SIZE - 1)
            .execute()
            .data
        )
        if not batch:
            return rows
        rows.extend(batch)
