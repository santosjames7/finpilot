"""Check that every peso amount in an answer is backed by data.

An amount in an answer is supported if the same value (ignoring sign,
thousands separators and trailing zeros) appears in a tool result from this
turn, in the user's question, or in an earlier message of the conversation
that was not itself flagged. Zero is always supported, so "you spent ₱0"
for a month without data is allowed.

What counts as a peso amount in an answer:
- anything marked as pesos: ₱29,000, ₱29000, ₱ 29,000.00, PHP 29,000,
  29000 pesos (a minus sign is ignored);
- a number written like money: with thousands separators (29,000) or with
  exactly two decimals (29000.00), unless it is a percentage.
- an amount with a scale word: 2M, 1.5 million, 500k (read as 2,000,000,
  1,500,000 and 500,000), so "2M", "2 million", "₱2,000,000" and
  "2,000,000" are the same amount, in answers and in the data.
Plain numbers such as counts, years and percentages are not checked.
"""

import json
import re
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation

from services.goals import SCALED_AMOUNT, SCALES

_NUMBER = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_MARKED = re.compile(
    rf"(?:₱|\b(?i:php)\.?)\s?[-−]?({_NUMBER})"   # ₱29,000  PHP 29000
    rf"|({_NUMBER})\s?(?i:pesos?|php)\b"          # 29,000 pesos
)
_MONEY_LIKE = re.compile(
    r"(?<![\d.,])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d{2})(?![\d%]|\.\d|\s?%)"
)
_ANY_NUMBER = re.compile(_NUMBER)
ZERO = Decimal("0.00")


def normalize(text: str) -> Decimal | None:
    """'₱29,000', '29000' and '-29,000.00' all become Decimal('29000.00')."""
    try:
        return abs(Decimal(text.replace(",", ""))).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def expand_scaled(text: str) -> str:
    """Write scaled amounts out in full: '₱2M' -> '₱2,000,000.00'."""
    def full(match: re.Match) -> str:
        number, word, letter = match.groups()
        return f"{Decimal(number) * SCALES[(word or letter).lower()]:,.2f}"

    return SCALED_AMOUNT.sub(full, text)


def amounts_in_answer(text: str) -> set[Decimal]:
    """The peso amounts an answer states."""
    text = expand_scaled(text)
    found = {a or b for a, b in _MARKED.findall(text)} | set(_MONEY_LIKE.findall(text))
    return {value for value in map(normalize, found) if value is not None}


def amounts_in_data(text: str) -> set[Decimal]:
    """Every number in a tool result (JSON or text) or a message."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        data = text
    found: set[Decimal] = set()

    def walk(value) -> None:
        if isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, bool) or value is None:
            return
        elif isinstance(value, (int, float)):
            found.add(normalize(str(value)))
        else:
            found.update(normalize(n) for n in _ANY_NUMBER.findall(expand_scaled(str(value))))

    walk(data)
    found.discard(None)
    return found


def unsupported_amounts(answer: str, sources: Iterable[str], known: Iterable[Decimal] = ()) -> list[Decimal]:
    """Amounts in the answer found in none of the sources, smallest first.

    sources are texts (tool results, the question); known are amounts that
    are already supported (from earlier in the conversation).
    """
    allowed = {ZERO, *known}
    for source in sources:
        allowed |= amounts_in_data(source)
    return sorted(amount for amount in amounts_in_answer(answer) if amount not in allowed)


def peso(amount: Decimal) -> str:
    return f"₱{amount:,.2f}"
