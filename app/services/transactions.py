"""Add and list a user's transactions through the authenticated Supabase client."""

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
    if type not in CATEGORIES:
        raise ValueError("Type must be income or expense.")
    if category not in CATEGORIES[type]:
        raise ValueError(f"'{category}' is not an {type} category.")
    if amount is None:
        raise ValueError("Enter an amount.")
    value = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if not 0 < value <= MAX_AMOUNT:
        raise ValueError(f"Amount must be between 0.01 and {MAX_AMOUNT:,}.")

    client.table("transactions").insert(
        {
            "user_id": user_id,
            "transaction_date": transaction_date.isoformat(),
            "description": (description or "").strip() or None,
            "amount": str(value),  # sent as text so it is never a float
            "type": type,
            "category": category,
            "source": source,
        }
    ).execute()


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
