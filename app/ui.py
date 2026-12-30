"""Small display helpers shared by the pages."""

import calendar
from datetime import date
from decimal import ROUND_DOWN, Decimal

import streamlit as st

# The Dashboard sets this to {category, start, end} to open Transactions filtered.
TRANSACTIONS_FILTER = "transactions_filter"


def peso(value: Decimal) -> str:
    return f"{'-' if value < 0 else ''}₱{abs(value):,.2f}"


def percent_used(utilization: Decimal) -> str:
    # Rounded down, so 89.96% is not shown as 90.0% without a warning.
    return f"{utilization.quantize(Decimal('0.1'), rounding=ROUND_DOWN):,}%"


def month_name(month: date) -> str:
    return f"{calendar.month_name[month.month]} {month.year}"


def month_options() -> list[date]:
    """The months to choose from: five years back to two years ahead."""
    today = date.today()
    return [date(year, number, 1) for year in range(today.year - 5, today.year + 3) for number in range(1, 13)]


def month_picker(key: str) -> date:
    """One month dropdown, starting on the current month."""
    options = month_options()
    return st.selectbox("Month", options, index=options.index(date.today().replace(day=1)),
                        format_func=month_name, label_visibility="collapsed", width=176, key=key)


def html(markup: str) -> None:
    """Show trusted markup. Escape any user-entered text first (html.escape)."""
    st.markdown(markup, unsafe_allow_html=True)


def card_title(title: str, note: str = "") -> None:
    html(f'<div class="card-title">{title}</div>' + (f'<div class="muted">{note}</div>' if note else ""))


def header_row(key: str):
    """The page's title row: (title slot, actions). Actions sit on the right and
    move under the title on narrow screens. Fill the title slot with st.title."""
    with st.container(horizontal=True, vertical_alignment="center", gap="medium", key=key):
        title_slot = st.empty()
        st.space("stretch")
        actions = st.container(horizontal=True, vertical_alignment="center", gap="small", width="content")
    return title_slot, actions


def transaction_fields(prefix: str, row: dict | None = None, kind: str = "expense",
                       categories: dict | None = None, day: date | None = None):
    """The fields of a transaction, filled from row when editing one.

    A new transaction starts on day (today if None), and on the category given
    for its type in categories ({type: category}), if any.
    Returns (kind, date, description, amount, category). Keys start with prefix.
    """
    from services.transactions import CATEGORIES, MAX_AMOUNT

    kind = st.segmented_control("Type", ["expense", "income"], default=row["type"] if row else kind,
                                required=True, format_func=str.capitalize, key=f"{prefix}_kind")
    transaction_date = st.date_input(
        "Date", value=date.fromisoformat(row["transaction_date"]) if row else (day or "today"),
        min_value=date(1900, 1, 1), max_value=date(2100, 12, 31), format="YYYY-MM-DD", key=f"{prefix}_date")
    description = st.text_input("Description", value=(row["description"] or "") if row else "",
                                placeholder="Optional", key=f"{prefix}_description")
    amount = st.number_input("Amount (₱)", min_value=0.01, max_value=float(MAX_AMOUNT),
                             value=float(row["amount"]) if row else None, step=0.01, format="%.2f",
                             key=f"{prefix}_amount")
    options = CATEGORIES[kind]
    wanted = row["category"] if row else (categories or {}).get(kind)
    index = options.index(wanted) if wanted in options else 0
    category = st.selectbox("Category", options, index=index, key=f"{prefix}_category_{kind}")
    return kind, transaction_date, description, amount, category


def forget_fields(prefix: str) -> None:
    """Empty a dialog's fields, so it opens fresh next time."""
    for key in [k for k in st.session_state if str(k).startswith(f"{prefix}_")]:
        del st.session_state[key]


def transaction_notice(verb: str, kind: str, amount, category: str) -> str:
    from services.budgets import to_money

    return f"{verb} {peso(to_money(amount))} {'income' if kind == 'income' else 'expense'} in {category}."


# Spending colours: each category keeps its colour every month (docs/design.md).
# Muted, and never the status red, amber or green.
CATEGORY_COLORS = {
    "Entertainment": "#0f766e",
    "Food and groceries": "#3b6ea5",
    "Shopping": "#7a5ea8",
    "Transportation": "#b0722e",
    "Health": "#b5577d",
    "Housing": "#4a5878",
    "Utilities": "#2f7f95",
    "Education": "#8e5c4a",
    "Debt payments": "#5b5f97",
    "Savings": "#50789e",
    "Other": "#766b5e",
}
OTHERS = "All others"
OTHERS_COLOR = "#9aa3ad"
TOP_CATEGORIES = 5  # shown on their own when there are more than TOP_CATEGORIES + 1
MIN_LABEL_SHARE = 8  # percent: smaller slices show their share on hover and in the list


def pie_slices(spending: dict) -> list[dict]:
    """The spending pie's slices, largest first: the top 5 and "All others" when
    there are more than 6 categories, otherwise every category.

    Each slice has label, amount, share (percent of the total, float), color and
    category (None for "All others").
    """
    ranked = sorted(spending.items(), key=lambda item: (-item[1], item[0]))
    if len(ranked) > TOP_CATEGORIES + 1:
        rest = sum((amount for _, amount in ranked[TOP_CATEGORIES:]), Decimal("0.00"))
        ranked = ranked[:TOP_CATEGORIES] + [(OTHERS, rest)]
    total = sum((amount for _, amount in ranked), Decimal("0.00"))
    return [
        {"label": label, "amount": amount, "share": float(amount * 100 / total) if total else 0.0,
         "category": None if label == OTHERS else label,
         "color": OTHERS_COLOR if label == OTHERS else CATEGORY_COLORS.get(label, OTHERS_COLOR)}
        for label, amount in ranked
    ]


def contrast(first: str, second: str) -> float:
    """WCAG contrast ratio of two #rrggbb colours."""
    def luminance(color: str) -> float:
        channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    high, low = sorted([luminance(first), luminance(second)], reverse=True)
    return (high + 0.05) / (low + 0.05)


def slice_label(color: str) -> tuple[str, str]:
    """Where a slice's percentage goes and in what colour: inside in white or dark
    text if either has 4.5:1 contrast, otherwise outside the slice in the text colour."""
    from styles import TEXT

    if contrast(color, "#ffffff") >= 4.5:
        return "inside", "#ffffff"
    if contrast(color, TEXT) >= 4.5:
        return "inside", TEXT
    return "outside", TEXT


def spending_pie(slices: list[dict]):
    """Largest first, clockwise from the top, thin white gaps; percentages on slices of 8% or more."""
    import plotly.graph_objects as go

    from styles import BORDER, TEXT

    shown = [f"{s['share']:.0f}%" if s["share"] >= MIN_LABEL_SHARE else "" for s in slices]
    places = [slice_label(s["color"]) for s in slices]
    figure = go.Figure(go.Pie(
        labels=[s["label"] for s in slices],
        values=[float(s["amount"]) for s in slices],  # float for drawing only
        sort=False, direction="clockwise", rotation=0,
        marker={"colors": [s["color"] for s in slices], "line": {"color": "#ffffff", "width": 2}},
        text=shown, textinfo="text",
        textposition=[place for place, _ in places],
        textfont={"color": [color for _, color in places], "size": 13},
        customdata=[[peso(s["amount"]), f"{s['share']:.1f}%"] for s in slices],
        hovertemplate="%{label}<br>%{customdata[0]} · %{customdata[1]}<extra></extra>",
    ))
    figure.update_layout(
        height=240, showlegend=False,
        margin={"t": 16, "b": 16, "l": 16, "r": 16},
        paper_bgcolor="rgba(0,0,0,0)",
        font={"color": TEXT, "family": "Source Sans 3, sans-serif", "size": 13},
        hoverlabel={"bgcolor": "#ffffff", "bordercolor": BORDER, "font": {"color": TEXT}},
    )
    figure.update_traces(automargin=True)
    return figure


def totals_html(rows: list[dict], kind: str | None) -> str:
    """The count and total of the rows shown: one total for one type (kind), or
    income, expenses and net for all types (kind None)."""
    from services.budgets import to_money

    count = f"{len(rows):,} transaction{'' if len(rows) == 1 else 's'}"
    income = sum((to_money(r["amount"]) for r in rows if r["type"] == "income"), Decimal("0.00"))
    expenses = sum((to_money(r["amount"]) for r in rows if r["type"] == "expense"), Decimal("0.00"))
    if kind == "income":
        parts = [("Total", peso(income), "")]
    elif kind == "expense":
        parts = [("Total", peso(expenses), "")]
    else:
        net = income - expenses
        parts = [("Income", peso(income), ""), ("Expenses", peso(expenses), ""),
                 ("Net", peso(net), "bad" if net < 0 else "")]
    figures = "".join(f'<span class="total"><span class="muted">{label}</span> '
                      f'<span class="figure {status}">{value}</span></span>' for label, value, status in parts)
    return f'<div class="totals"><span class="muted">{count}</span>{figures}</div>'


def budget_left_note(budgets: list[dict], category: str, month: date) -> str:
    """What is left of category's budget in month, or "" if it has none.

    budgets as services.budgets.get_budget_status returns them.
    """
    for budget in budgets:
        if budget["category"] == category:
            left = budget["limit"] - budget["spent"]
            if left < 0:
                return f"Over the {category} budget for {month_name(month)} by {peso(-left)}."
            return f"{peso(left)} left of the {peso(budget['limit'])} {category} budget for {month_name(month)}."
    return ""


def change_html(item: dict, more_is_good: bool) -> str:
    """A change against last month, as "+12% vs last month", coloured by whether it is good."""
    percent = item["change_percent"]
    if percent is None:
        return '<span class="muted">No figure last month to compare</span>'
    if item["change"] == 0:
        return '<span class="muted">No change vs last month</span>'
    good = (item["change"] > 0) == more_is_good
    return (f'<span class="{"good" if good else "bad"}">{percent:+,.0f}%</span>'
            '<span class="muted"> vs last month</span>')


def budget_rows_html(budgets: list[dict], today_fraction: float | None) -> str:
    """Budget bars as ledger rows. today_fraction (0 to 1) draws the "today" tick.

    Each budget needs category, limit, spent, utilization (percent) and status
    ("ok", "near" or "over"), as services.budgets.get_budget_status returns them.
    """
    from html import escape

    from styles import ACCENT, BAD, WARNING

    colors = {"ok": ACCENT, "near": WARNING, "over": BAD}
    rows = []
    for budget in budgets:
        width = min(float(budget["utilization"]), 100.0)
        left = budget["limit"] - budget["spent"]
        used = f"{percent_used(budget['utilization'])} spent"
        # The status in words as well as colour.
        if budget["status"] == "over":
            note = f'<span class="bad">Over the limit by {peso(-left)}</span> · {used}'
        elif budget["status"] == "near":
            note = f'<span class="warning">Close to the limit, {peso(left)} left</span> · {used}'
        else:
            note = f"Within the limit, {peso(left)} left · {used}"
        if today_fraction is not None:
            note += f" · {today_fraction * 100:.0f}% of the month passed"
        tick = ("" if today_fraction is None else
                f'<div class="today" style="left:calc({today_fraction * 100:.1f}% - 1px)" title="Today"></div>')
        rows.append(
            '<div class="ledger-row"><div class="ledger-head">'
            f'<span>{escape(budget["category"])}</span>'
            f'<span class="figure">{peso(budget["spent"])} <span class="muted">of {peso(budget["limit"])}</span></span>'
            f'</div><div class="bar"><div class="bar-fill" style="width:{width:.1f}%;'
            f'background:{colors[budget["status"]]}"></div>{tick}</div>'
            f'<div class="ledger-note">{note}</div></div>'
        )
    return "".join(rows)


def month_fraction(month: date, today: date | None = None) -> float | None:
    """How much of the month has passed, if it is the current month; otherwise None."""
    today = today or date.today()
    if (month.year, month.month) != (today.year, today.month):
        return None
    return today.day / calendar.monthrange(today.year, today.month)[1]


def goal_card_html(card: dict) -> str:
    """The goal card under a goal answer: {label: [text, status]} from ask_agent's
    "goal_card". The status ("good", "bad" or "") only colours what the words say."""
    from html import escape

    cells = "".join(
        f'<div><div class="goal-label">{escape(label)}</div>'
        f'<div class="goal-value {status if status in ("good", "bad") else ""}">{escape(text)}</div></div>'
        for label, (text, status) in card.items()
    )
    return ('<div class="goal-card"><div class="card-title">Goal estimate</div>'
            f'<div class="goal-grid">{cells}</div>'
            '<div class="ledger-note">Estimates from your own records, not professional financial advice.</div></div>')
