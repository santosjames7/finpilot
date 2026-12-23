"""Goal planning: what it takes to buy something or to save an amount.

Deterministic arithmetic for the assistant's plan_goal tool, so the model
quotes figures instead of working them out. Two goal types:

    purchase  a price to pay (a car, a laptop, a house), optionally with a
              down payment percent and a loan (yearly rate and term)
    savings   a target amount, or a monthly saving to project forward

The user's pace comes from their records: average monthly income, expenses
and net over complete months only (the current month is never complete),
the most recent LOOKBACK_MONTHS of them. Nothing is invented: savings, rates
and terms are used only when given. Whatever is missing is listed in
"missing_details" (most useful first, at most 2) and every assumption made
is written out in "assumptions".

Money is Decimal throughout. Monthly savings needed are rounded up to the
next peso, months needed up to the next whole month.
"""

import calendar
import re
from datetime import date
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, InvalidOperation

from services.budgets import month_start, to_money
from services.savings import suggest_target
from services.transactions import list_transactions

LOOKBACK_MONTHS = 6
TOP_CATEGORIES = 3
MAX_MONTHS = 1200  # 100 years: past this a goal counts as not reachable
MAX_MISSING = 2
PROJECTION_YEARS = (1, 2, 3, 5, 10)
ZERO = Decimal("0.00")
CENT = Decimal("0.01")

# "2M", "2 million", "1.5k", "₱2,000,000", "PHP 2,000,000.00", "2,000,000 pesos".
SCALES = {"k": 1_000, "thousand": 1_000, "m": 1_000_000, "mn": 1_000_000, "million": 1_000_000,
          "b": 1_000_000_000, "billion": 1_000_000_000}
SCALED_AMOUNT = re.compile(
    r"(?<![\w.,])(\d+(?:\.\d+)?)(?:\s?(million|thousand|billion)\b|(k|K|M|Mn|mn|B)\b)"
)
_PLAIN = re.compile(r"^-?\d+(?:\.\d+)?$")


def parse_amount(value) -> Decimal:
    """An amount as the user may write it, as Decimal: 2M, 2 million, ₱2,000,000 and
    2,000,000 are all Decimal('2000000'). Raises ValueError for anything else."""
    if isinstance(value, bool):
        raise ValueError("Not an amount.")
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))
    text = str(value).strip()
    text = re.sub(r"^(?:₱|(?i:php)\.?)\s*", "", text)
    text = re.sub(r"\s*(?i:pesos?|php)$", "", text).replace(",", "").strip()
    match = SCALED_AMOUNT.fullmatch(text)
    if match:
        number, word, letter = match.groups()
        return Decimal(number) * SCALES[(word or letter).lower()]
    if _PLAIN.match(text):
        try:
            return Decimal(text)
        except InvalidOperation:
            pass
    raise ValueError(f"'{value}' is not an amount. Write it like 2000000, 2,000,000, 2M or 2 million.")


def scaled_amounts(text: str) -> list[Decimal]:
    """The amounts written with a scale word in a text: '2M or 1.5 million' -> [2000000, 1500000]."""
    return [Decimal(number) * SCALES[(word or letter).lower()]
            for number, word, letter in SCALED_AMOUNT.findall(text)]


# --- The user's pace ------------------------------------------------------------


def _add_months(month: date, count: int) -> date:
    index = month.year * 12 + month.month - 1 + count
    return date(index // 12, index % 12 + 1, 1)


def _round(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _ceil_peso(value: Decimal) -> Decimal:
    return value.to_integral_value(rounding=ROUND_CEILING).quantize(CENT)


def _ceil_months(value: Decimal) -> int:
    return int(value.to_integral_value(rounding=ROUND_CEILING))


def monthly_averages(client, user_id: str, today: date | None = None,
                     lookback: int = LOOKBACK_MONTHS) -> dict:
    """Average monthly income, expenses and net over complete months.

    A complete month is one before the current month, from the month of the
    user's first transaction on; the most recent `lookback` of them are used.
    A month in that range with no records counts as a month of zeros.

    Returns months_used (0 when there is no complete month), first_month and
    last_month, income, expenses and net (None without complete months), and
    categories: average monthly spending per expense category, largest first.
    """
    this_month = month_start(today or date.today())
    rows = list_transactions(client, user_id, before=this_month)
    if not rows:
        return {"months_used": 0, "first_month": None, "last_month": None,
                "income": None, "expenses": None, "net": None, "categories": {}}
    earliest = month_start(date.fromisoformat(str(min(r["transaction_date"] for r in rows))))
    first = max(earliest, _add_months(this_month, -lookback))
    count = (this_month.year - first.year) * 12 + this_month.month - first.month
    used = [r for r in rows if str(r["transaction_date"]) >= first.isoformat()]

    income = sum((to_money(r["amount"]) for r in used if r["type"] == "income"), ZERO)
    expenses = sum((to_money(r["amount"]) for r in used if r["type"] == "expense"), ZERO)
    by_category: dict[str, Decimal] = {}
    for row in used:
        if row["type"] == "expense":
            by_category[row["category"]] = by_category.get(row["category"], ZERO) + to_money(row["amount"])
    average_income, average_expenses = _round(income / count), _round(expenses / count)
    return {
        "months_used": count,
        "first_month": first,
        "last_month": _add_months(this_month, -1),
        "income": average_income,
        "expenses": average_expenses,
        "net": average_income - average_expenses,
        "categories": dict(sorted(((name, _round(total / count)) for name, total in by_category.items()),
                                  key=lambda item: (-item[1], item[0]))),
    }


def spending_cuts(averages: dict, top: int = TOP_CATEGORIES) -> dict:
    """Possible monthly cuts in the largest average spending categories
    (services.savings.suggest_target: 10% less, rounded down to ₱50)."""
    cuts = []
    for name, spent in list(averages["categories"].items())[:top]:
        target = suggest_target(spent)
        if target:
            cuts.append({"category": name, "average_monthly_spending": spent,
                         "suggested_monthly_target": target["target"].quantize(CENT),
                         "monthly_saving": target["saving"],
                         "how_the_target_was_set": "10% below the average monthly spending, "
                                                   "rounded down to the nearest ₱50"})
    return {"cuts": cuts, "total_monthly_saving": sum((c["monthly_saving"] for c in cuts), ZERO)}


# --- Arithmetic -------------------------------------------------------------------


def months_to_reach(remaining: Decimal, monthly: Decimal | None, start: Decimal = ZERO,
                    yearly_return: Decimal | None = None) -> int | None:
    """Whole months until saving `monthly` from `start` reaches start + remaining
    (at a yearly return compounded monthly, if given). None if never (within MAX_MONTHS)."""
    if remaining <= 0:
        return 0
    if monthly is None or monthly <= 0 and not yearly_return:
        return None
    if not yearly_return:
        months = _ceil_months(remaining / monthly)
        return months if months <= MAX_MONTHS else None
    rate, balance, target = yearly_return / 1200, start, start + remaining
    for month in range(1, MAX_MONTHS + 1):
        balance = balance * (1 + rate) + monthly
        if balance >= target:
            return month
    return None


def future_value(start: Decimal, monthly: Decimal, months: int, yearly_return: Decimal | None = None) -> Decimal:
    """What start plus `monthly` each month is worth after `months` months."""
    if not yearly_return:
        return _round(start + monthly * months)
    growth = (1 + yearly_return / 1200) ** months
    return _round(start * growth + monthly * (growth - 1) / (yearly_return / 1200))


def monthly_needed(target: Decimal, start: Decimal, months: int, yearly_return: Decimal | None = None) -> Decimal:
    """The monthly saving that reaches target in `months`, rounded up to the next peso."""
    if not yearly_return:
        return _ceil_peso(max(target - start, ZERO) / months)
    rate = yearly_return / 1200
    growth = (1 + rate) ** months
    return _ceil_peso(max(target - start * growth, ZERO) * rate / (growth - 1))


def loan_payment(principal: Decimal, yearly_rate: Decimal, months: int) -> Decimal:
    """Fixed monthly payment of an amortized loan; principal / months at 0%."""
    if principal <= 0:
        return ZERO
    if yearly_rate == 0:
        return _round(principal / months)
    rate = yearly_rate / 1200
    return _round(principal * rate / (1 - (1 + rate) ** -months))


def duration(months: int | None) -> str | None:
    if months is None:
        return None
    years, rest = divmod(months, 12)
    parts = ([f"{years} year{'s' * (years != 1)}"] if years else []) + \
            ([f"{rest} month{'s' * (rest != 1)}"] if rest or not years else [])
    return " and ".join(parts)


def _month_label(month: date) -> str:
    return f"{calendar.month_name[month.month]} {month.year}"


# --- Plans --------------------------------------------------------------------------


def _check(name: str, value, *, positive=False, at_most=None, whole=False) -> None:
    if value is None:
        return
    if value < 0 or (positive and value == 0):
        raise ValueError(f"{name} must be {'above' if positive else 'at least'} 0.")
    if at_most is not None and value > at_most:
        raise ValueError(f"{name} must be at most {at_most}.")
    if whole and value != int(value):
        raise ValueError(f"{name} must be a whole number.")


def _deadline(target_months, target_years) -> int | None:
    if target_months is not None and target_years is not None:
        raise ValueError("Give the deadline in months or in years, not both.")
    if target_years is not None:
        _check("target_years", target_years, positive=True, at_most=100)
        months = Decimal(str(target_years)) * 12
        if months != int(months):
            raise ValueError("target_years must be a whole number of months (for example 2.5 years).")
        return int(months)
    _check("target_months", target_months, positive=True, at_most=MAX_MONTHS, whole=True)
    return None if target_months is None else int(target_months)


def _pace(averages: dict) -> dict:
    if not averages["months_used"]:
        return {"months_used": 0, "note": "No complete month of records yet, so the monthly pace is unknown."}
    return {
        "months_used": averages["months_used"],
        "from_month": _month_label(averages["first_month"]),
        "to_month": _month_label(averages["last_month"]),
        "average_monthly_income": averages["income"],
        "average_monthly_expenses": averages["expenses"],
        "average_monthly_net": averages["net"],
    }


def _deadline_check(needed: Decimal, net: Decimal | None) -> dict:
    """On track or short, compared with the average monthly net."""
    if net is None:
        return {"status": "unknown_pace"}
    if net >= needed:
        return {"status": "on_track", "spare_each_month": net - needed}
    return {"status": "short", "short_by_each_month": needed - net}


def _reach(this_month: date, months: int | None) -> dict:
    """When a goal is reached, saving from this month on (this month counts as month 1)."""
    if months is None:
        return {"months_to_reach": None, "time_to_reach": None, "month_reached": None}
    return {"months_to_reach": months, "time_to_reach": duration(months),
            "month_reached": _month_label(_add_months(this_month, months - 1)) if months else "already reached"}


def plan_purchase(averages: dict, today: date, price, current_savings=None, target_months=None,
                  target_years=None, down_payment_percent=None, yearly_loan_rate=None,
                  loan_term_months=None) -> dict:
    price = parse_amount(price)
    savings = None if current_savings is None else parse_amount(current_savings)
    _check("price", price, positive=True)
    _check("current_savings", savings)
    _check("down_payment_percent", down_payment_percent, at_most=100)
    _check("yearly_loan_rate", yearly_loan_rate, at_most=100)
    _check("loan_term_months", loan_term_months, positive=True, at_most=600, whole=True)
    months = _deadline(target_months, target_years)
    this_month = month_start(today)
    net = averages["net"] if averages["months_used"] else None
    assumptions = ["All of your average monthly net goes to this goal."] if net is not None else []
    missing = []

    if savings is None:
        assumptions.append("Calculated as if nothing is saved for this yet, because current savings were not given.")
        missing.append("how much you have already saved for it")
    start = savings or ZERO
    down = None if down_payment_percent is None else _round(price * Decimal(str(down_payment_percent)) / 100)
    goal = down if down is not None else price
    to_save = max(goal - start, ZERO)

    result = {
        "goal_type": "purchase",
        "price": _round(price),
        "current_savings": savings,
        "down_payment_percent": down_payment_percent,
        "down_payment": down,
        "saving_for": "the down payment" if down is not None else "the full price",
        "amount_to_save": to_save,
        "pace": _pace(averages),
        "at_current_pace": _reach(this_month, months_to_reach(to_save, net)),
        "running_costs_note": "For a car, motorcycle, home or similar: running costs such as insurance, fuel, "
                              "maintenance, fees or upkeep come on top of the price.",
    }
    if net is not None and net <= 0 and to_save > 0:
        result["pace_note"] = "Average monthly net is zero or negative, so at the current pace this is never reached."

    if months is None:
        missing.append("when you want to buy it (in months or years)")
    else:
        needed = monthly_needed(goal, start, months)
        result["deadline_in_months"] = months
        result["monthly_saving_needed"] = needed
        result["deadline_month"] = _month_label(_add_months(this_month, months - 1))
        result.update(_deadline_check(needed, net))
        if net is not None and net > 0:
            result["saved_by_deadline_at_current_pace"] = future_value(start, net, months)

    if yearly_loan_rate is not None or loan_term_months is not None or down_payment_percent is not None:
        if down is None:
            if savings is not None:
                assumptions.append("Your current savings are used as the down payment, because no down payment percent was given.")
            else:
                assumptions.append("The whole price is borrowed, because no down payment or savings were given.")
        principal = price - (down if down is not None else start)
        result["loan_amount"] = _round(max(principal, ZERO))
        if yearly_loan_rate is None:
            missing.append("the loan's yearly interest rate")
        if loan_term_months is None:
            missing.append("the loan term (in months or years)")
        if yearly_loan_rate is not None and loan_term_months is not None:
            payment = loan_payment(principal, Decimal(str(yearly_loan_rate)), int(loan_term_months))
            total = _round(payment * int(loan_term_months))
            result["loan"] = {
                "yearly_rate_percent": yearly_loan_rate,
                "term_months": int(loan_term_months),
                "term": duration(int(loan_term_months)),
                "monthly_payment": payment,
                "total_paid": total,
                "total_interest": _round(max(total - principal, ZERO)),
            }
            if net is not None:
                result["loan"]["left_each_month_after_payment"] = net - payment
                result["loan"]["payment_fits_average_net"] = net >= payment

    if averages["months_used"]:
        result["possible_cuts"] = _cuts(averages, to_save, net)
    result["assumptions"] = assumptions
    result["missing_details"] = missing[:MAX_MISSING]
    return result


def plan_savings(averages: dict, today: date, target_amount=None, current_savings=None, target_months=None,
                 target_years=None, yearly_return_percent=None, monthly_saving=None) -> dict:
    target = None if target_amount is None else parse_amount(target_amount)
    savings = None if current_savings is None else parse_amount(current_savings)
    planned = None if monthly_saving is None else parse_amount(monthly_saving)
    _check("target_amount", target, positive=True)
    _check("current_savings", savings)
    _check("monthly_saving", planned, positive=True)
    _check("yearly_return_percent", yearly_return_percent, at_most=100)
    months = _deadline(target_months, target_years)
    if target is None and months is None:
        raise ValueError("Give a target amount, a deadline, or both.")
    rate = None if not yearly_return_percent else Decimal(str(yearly_return_percent))
    this_month = month_start(today)
    net = averages["net"] if averages["months_used"] else None
    start = savings or ZERO
    assumptions, missing = [], []
    assumptions.append(f"A yearly return of {yearly_return_percent}% is applied monthly, compounded." if rate
                       else "No interest or investment return is assumed, because no rate was given.")
    if savings is None:
        assumptions.append("Calculated as if nothing is saved yet, because current savings were not given.")
        missing.append("how much you have already saved")
    if planned is None and net is not None:
        assumptions.append("At the current pace, all of your average monthly net is saved.")

    result = {"goal_type": "savings", "target_amount": target, "current_savings": savings,
              "yearly_return_percent": yearly_return_percent, "monthly_saving_given": planned,
              "pace": _pace(averages)}
    pace = planned if planned is not None else net

    if target is not None:
        result["amount_to_save"] = max(target - start, ZERO)
        reach = _reach(this_month, months_to_reach(target - start, pace, start, rate))
        result["at_monthly_saving" if planned is not None else "at_current_pace"] = reach
        if planned is None and net is not None and net <= 0 and target > start:
            result["pace_note"] = "Average monthly net is zero or negative, so at the current pace this is never reached."

    if months is not None:
        result["deadline_in_months"] = months
        result["deadline_month"] = _month_label(_add_months(this_month, months - 1))
        if pace is not None and pace > 0:
            result["amount_by_deadline"] = future_value(start, pace, months, rate)
        if target is not None:
            needed = monthly_needed(target, start, months, rate)
            result["monthly_saving_needed"] = needed
            result.update(_deadline_check(needed, net))
            if planned is not None:
                result["monthly_saving_given_is_enough"] = planned >= needed
            if result.get("status") == "short":
                # The options, each against the average monthly net.
                at_pace = months_to_reach(target - start, net, start, rate)
                result["if_short"] = {
                    "extra_needed_each_month": result["short_by_each_month"],
                    "months_at_current_pace": at_pace,
                    "time_at_current_pace": duration(at_pace),
                    "saved_by_deadline_at_current_pace": future_value(start, net, months, rate) if net > 0 else start,
                }
    elif target is not None:
        missing.append("when you want to reach it (in months or years)")
    if months is None and pace is not None and pace > 0:
        # "How much will I have in N years?" without a deadline passed: fixed milestones.
        result["amount_after_years"] = {f"{years} year{'s' * (years != 1)}": future_value(start, pace, years * 12, rate)
                                        for years in PROJECTION_YEARS}

    if averages["months_used"] and target is not None:
        # With a monthly saving given, the cuts are added to it; otherwise to the average net.
        result["possible_cuts"] = _cuts(averages, max(target - start, ZERO), pace, start, rate,
                                        "monthly_saving" if planned is not None else "monthly_net")
    result["assumptions"] = assumptions
    result["missing_details"] = missing[:MAX_MISSING]
    return result


def _cuts(averages: dict, to_save: Decimal, net: Decimal, start: Decimal = ZERO,
          rate: Decimal | None = None, base: str = "monthly_net") -> dict:
    cuts = spending_cuts(averages)
    new_net = net + cuts["total_monthly_saving"]
    months = months_to_reach(to_save, new_net, start, rate)
    return {
        "cuts": cuts["cuts"],
        "total_monthly_saving": cuts["total_monthly_saving"],
        f"{base}_with_cuts": new_net,
        "months_to_reach_with_cuts": months,
        "time_to_reach_with_cuts": duration(months),
    }


def plan_goal(client, user_id: str, goal_type: str, today: date | None = None, **inputs) -> dict:
    """Plan a purchase or savings goal against the user's own monthly pace.

    Raises ValueError (with a message for the user) for invalid inputs.
    """
    today = today or date.today()
    averages = monthly_averages(client, user_id, today)
    if goal_type == "purchase":
        if inputs.get("price") is None:
            raise ValueError("A purchase goal needs the price.")
        return plan_purchase(averages, today, **inputs)
    if goal_type == "savings":
        return plan_savings(averages, today, **inputs)
    raise ValueError("goal_type must be purchase or savings.")
