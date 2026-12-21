"""Manage a user's transactions through the authenticated Supabase client."""

import csv
import io
import re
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

CSV_COLUMNS = ["date", "description", "amount", "type", "category"]
IMPORT_BATCH_SIZE = 500
# Plain digits, or with correctly placed thousands commas; at most 2 decimals.
AMOUNT_PATTERN = re.compile(r"([0-9]+|[0-9]{1,3}(,[0-9]{3})+)(\.[0-9]{1,2})?")
DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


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


def list_transactions(
    client,
    user_id: str,
    *,
    type: str | None = None,
    category: str | None = None,
    start: date | None = None,
    end: date | None = None,
    before: date | None = None,
) -> list[dict]:
    """Return the user's transactions, most recent first.

    All filters are optional and applied in the database query:
    type and category must match exactly; dates run from "start" up to and
    including "end", and up to but not including "before".
    """
    rows: list[dict] = []
    while True:
        # Supabase caps how many rows one request returns, so read in pages.
        query = client.table("transactions").select("*").eq("user_id", user_id)
        if type:
            query = query.eq("type", type)
        if category:
            query = query.eq("category", category)
        if start:
            query = query.gte("transaction_date", start.isoformat())
        if end:
            query = query.lte("transaction_date", end.isoformat())
        if before:
            query = query.lt("transaction_date", before.isoformat())
        batch = (
            query.order("transaction_date", desc=True)
            .order("created_at", desc=True)
            .order("id")
            .range(len(rows), len(rows) + PAGE_SIZE - 1)
            .execute()
            .data
        )
        if not batch:
            return rows
        rows.extend(batch)


def _parse_csv_row(values: dict) -> dict:
    """Validate one CSV row. Raises ValueError listing everything wrong with it."""
    problems = []

    text = values["date"]
    transaction_date = None
    try:
        if not DATE_PATTERN.fullmatch(text):
            raise ValueError
        transaction_date = date.fromisoformat(text).isoformat()
    except ValueError:
        problems.append("date must be a real date written as YYYY-MM-DD")

    amount = None
    if AMOUNT_PATTERN.fullmatch(values["amount"]):
        number = Decimal(values["amount"].replace(",", ""))
        if 0 < number <= MAX_AMOUNT:
            amount = str(number.quantize(Decimal("0.01")))
    if amount is None:
        problems.append("amount must be a number above 0 with at most 2 decimals")

    kind = values["type"].lower()
    category = None
    if kind not in CATEGORIES:
        problems.append("type must be income or expense")
    else:
        wanted = values["category"].lower()
        category = next((c for c in CATEGORIES[kind] if c.lower() == wanted), None)
        if category is None:
            problems.append(f"'{values['category']}' is not an {kind} category")

    if "\x00" in values["description"]:
        problems.append("description contains an invalid character")

    if problems:
        raise ValueError("; ".join(problems))
    return {
        "transaction_date": transaction_date,
        "description": _clean_description(values["description"]),
        "amount": amount,
        "type": kind,
        "category": category,
    }


def parse_transaction_csv(file) -> tuple[list[dict], list[dict]]:
    """Read an uploaded CSV file and validate each row.

    The first line must name these columns (any order, capitals ignored,
    other columns are ignored):

        date         YYYY-MM-DD, for example 2026-12-01
        description  any text; may be empty
        amount       above 0, at most 2 decimals; 1,234.50 is allowed if quoted
        type         income or expense
        category     one of that type's categories in CATEGORIES

    Returns (valid_rows, error_rows). Each error row has "line", "reason" and
    the original values. Raises ValueError if the file as a whole is unusable.
    """
    file.seek(0)
    try:
        text = file.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("The file is not UTF-8. Save it as 'CSV UTF-8'.") from None

    reader = csv.reader(io.StringIO(text, newline=""))
    valid: list[dict] = []
    errors: list[dict] = []
    try:
        header = [name.strip().lower() for name in next(reader, [])]
        missing = [name for name in CSV_COLUMNS if name not in header]
        if missing:
            raise ValueError(f"Missing column(s): {', '.join(missing)}.")
        if any(header.count(name) > 1 for name in CSV_COLUMNS):
            raise ValueError("A column name appears more than once.")

        for cells in reader:
            if not any(cell.strip() for cell in cells):
                continue  # blank line
            row = dict(zip(header, (cell.strip() for cell in cells)))
            values = {name: row.get(name, "") for name in CSV_COLUMNS}
            try:
                if len(cells) != len(header):
                    raise ValueError(
                        "wrong number of values (put text containing commas in quotes)"
                    )
                valid.append(_parse_csv_row(values))
            except ValueError as error:
                errors.append(
                    {"line": reader.line_num, "reason": str(error), **values}
                )
    except csv.Error as error:
        raise ValueError(f"Could not read the CSV: {error}.") from None

    return valid, errors


def _duplicate_key(row: dict) -> tuple:
    amount = Decimal(str(row["amount"])).quantize(Decimal("0.01"))
    return row["transaction_date"], row["description"] or "", amount


def split_duplicates(
    client, user_id: str, rows: list[dict]
) -> tuple[list[dict], list[dict]]:
    """Split rows into (new, already saved).

    A row is a duplicate if a saved transaction has exactly the same date,
    description and amount. Rows are only compared with what is already saved,
    so two identical rows within one file are both treated as new.
    """
    saved = {_duplicate_key(row) for row in list_transactions(client, user_id)}
    new = [row for row in rows if _duplicate_key(row) not in saved]
    duplicates = [row for row in rows if _duplicate_key(row) in saved]
    return new, duplicates


def import_transactions(client, user_id: str, rows: list[dict]) -> dict:
    """Insert parsed CSV rows, skipping duplicates.

    Returns {"imported": count, "skipped": count}.
    """
    new, duplicates = split_duplicates(client, user_id, rows)
    records = [{**row, "user_id": user_id, "source": "csv"} for row in new]
    for start in range(0, len(records), IMPORT_BATCH_SIZE):
        batch = records[start : start + IMPORT_BATCH_SIZE]
        client.table("transactions").insert(batch).execute()
    return {"imported": len(records), "skipped": len(duplicates)}
