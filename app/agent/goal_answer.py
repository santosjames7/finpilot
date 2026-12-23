"""Goal answers built in Python from a plan_goal result, without the model.

plan_goal returns its figures as text with 2 decimals ("33334.00"). From
that result this module builds:

    goal_card()     the figures for the small goal card under an answer:
                    monthly amount needed, average monthly net, on track or
                    short, and time at the current pace
    goal_summary()  a short plain answer, used instead of the model's text
                    when the number check still finds an unsupported amount
                    after its retry, so a wrong amount is never shown

Every amount comes from the tool result; nothing here calculates a new one.
"""

import json
from decimal import Decimal, InvalidOperation

NO_DATA = "Not enough data yet"
NOT_REACHED = "Not reached at the current pace"
DISCLAIMER = "These are estimates from your own records, not professional financial advice."


def _amount(value) -> Decimal | None:
    try:
        return None if value is None else Decimal(str(value))
    except InvalidOperation:
        return None


def peso(value) -> str:
    amount = _amount(value)
    return "" if amount is None else f"{'-' if amount < 0 else ''}₱{abs(amount):,.2f}"


def parse_result(content) -> dict | None:
    """A plan_goal ToolMessage's content as a dict, or None for an error or unreadable result."""
    if isinstance(content, dict):
        result = content
    else:
        try:
            result = json.loads(str(content))
        except (ValueError, TypeError):
            return None
    if not isinstance(result, dict) or "error" in result or result.get("goal_type") not in ("purchase", "savings"):
        return None
    return result


def _pace(result: dict) -> dict:
    """The time to reach the goal: at the monthly saving given if there is one, else at the current pace."""
    return result.get("at_monthly_saving") or result.get("at_current_pace") or {}


def _has_pace(result: dict) -> bool:
    return bool(result.get("pace", {}).get("months_used"))


def goal_card(result: dict) -> dict:
    """The goal card's four figures, as {label: [text, status]}; status is
    "good", "bad" or "" (no colour), and the words always say it too."""
    pace = result.get("pace", {})
    has_pace = _has_pace(result)
    needed = result.get("monthly_saving_needed")
    loan = result.get("loan") or {}
    if needed is not None:
        monthly = (peso(needed), "")
    elif loan.get("monthly_payment") is not None:
        monthly = (f"{peso(loan['monthly_payment'])} loan payment", "")
    else:
        monthly = ("No deadline given", "")

    net = (peso(pace["average_monthly_net"]), "bad" if _amount(pace["average_monthly_net"]) < 0 else "") \
        if has_pace else (NO_DATA, "")

    status = result.get("status")
    if not has_pace:
        standing = (NO_DATA, "")
    elif status == "on_track":
        standing = (f"On track, {peso(result['spare_each_month'])} to spare each month", "good")
    elif status == "short":
        standing = (f"Short by {peso(result['short_by_each_month'])} each month", "bad")
    elif "payment_fits_average_net" in loan:
        left = loan["left_each_month_after_payment"]
        standing = ((f"Payment fits, {peso(left)} left each month", "good") if loan["payment_fits_average_net"]
                    else (f"Payment does not fit, short by {peso(-_amount(left))} each month", "bad"))
    else:
        standing = ("No deadline to compare", "")

    reach = _pace(result)
    if reach.get("months_to_reach") is not None:
        time = (reach["time_to_reach"] if reach["months_to_reach"] else "Already reached", "")
    elif not has_pace and "at_monthly_saving" not in result:
        time = (NO_DATA, "")
    elif "at_current_pace" in result or "at_monthly_saving" in result:
        time = (NOT_REACHED, "bad")
    else:
        time = ("Not asked", "")  # a savings projection without a target amount
    label = "Time at the monthly saving given" if "at_monthly_saving" in result else "Time at the current pace"
    return {name: list(value) for name, value in (("Monthly amount needed", monthly),
                                                   ("Average monthly net", net),
                                                   ("On track or short", standing), (label, time))}


def goal_summary(results: list[dict]) -> str:
    """A short answer from plan_goal results alone, for when the model's answer
    could not be checked."""
    lines = ["I could not check every amount in my first answer, so here are the figures "
             "straight from the goal calculation:", ""]
    for result in results:
        if result["goal_type"] == "purchase":
            lines.append(f"**Buying for {peso(result['price'])}**, saving for {result['saving_for']}:")
        elif result.get("target_amount") is not None:
            lines.append(f"**Saving {peso(result['target_amount'])}:**")
        else:
            lines.append("**Savings projection:**")
        pace = result.get("pace", {})
        if _has_pace(result):
            lines.append(f"- Average monthly net: {peso(pace['average_monthly_net'])}, from "
                         f"{pace['months_used']} complete month(s) ({pace['from_month']} to {pace['to_month']})")
        else:
            lines.append("- Average monthly net: not enough data yet (no complete month of records)")
        if result.get("amount_to_save") is not None:
            lines.append(f"- Amount to save: {peso(result['amount_to_save'])}")
        if result.get("monthly_saving_needed") is not None:
            lines.append(f"- Monthly saving needed by {result['deadline_month']}: "
                         f"{peso(result['monthly_saving_needed'])}")
        standing = goal_card(result)["On track or short"][0]
        if standing not in (NO_DATA, "No deadline to compare"):
            lines.append(f"- {standing}")
        reach = _pace(result)
        if reach.get("months_to_reach") is not None:
            where = "at the monthly saving given" if "at_monthly_saving" in result else "at the current pace"
            lines.append(f"- Time {where}: {reach['time_to_reach']} ({reach['month_reached']})"
                         if reach["months_to_reach"] else "- Already reached")
        if result.get("amount_by_deadline") is not None:
            lines.append(f"- Amount by {result['deadline_month']}: {peso(result['amount_by_deadline'])}")
        loan = result.get("loan")
        if loan:
            lines.append(f"- Loan of {peso(result['loan_amount'])} at {loan['yearly_rate_percent']}% for "
                         f"{loan['term']}: {peso(loan['monthly_payment'])} a month")
            if loan.get("left_each_month_after_payment") is not None:
                lines.append(f"- Left each month after the payment: {peso(loan['left_each_month_after_payment'])}")
        for assumption in result.get("assumptions", []):
            lines.append(f"- Assumption: {assumption}")
        lines.append("")
    missing = [d for r in results for d in r.get("missing_details", [])]
    if missing:
        unique = list(dict.fromkeys(missing))[:2]
        lines += [f"To make this more precise, tell me {' and '.join(unique)}.", ""]
    lines.append(DISCLAIMER)
    return "\n".join(lines)
