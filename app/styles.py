"""Shared styling: the few rules Streamlit's theme cannot express.

The design rules are in docs/design.md and the theme in .streamlit/config.toml;
colours here must match both. Call apply_styles() once per run (Home.py does).

- card("name") returns a container styled as a card: `with card("budgets"): ...`
- HTML passed to st.markdown(..., unsafe_allow_html=True) may use the classes
  below. Any user-entered text put into HTML must go through html.escape().
"""

import streamlit as st

ACCENT = "#0f766e"
TEXT = "#1f2328"
MUTED = "#5b6470"
BORDER = "#dfe2e6"
TRACK = "#eceef0"
EXPENSE = "#848d98"  # neutral grey for expense data (3.4:1 on white)
GOOD = "#2e7d4f"
WARNING = "#a15c07"
BAD = "#b42318"

_CSS = f"""
<style>
/* Every figure uses equal-width digits, so columns of amounts line up. */
.stApp {{ font-variant-numeric: tabular-nums; }}

/* Wide pages: content at most 1200px (plus 80px padding each side), centred.
   The Assistant keeps Streamlit's narrow layout. */
[data-layout="wide"] [data-testid="stMainBlockContainer"] {{ max-width: 1360px; margin: 0 auto; }}
/* 36px between the 60px top bar and the page title (Streamlit leaves 68px). */
[data-testid="stMainBlockContainer"] {{ padding-top: 96px; }}

/* Top bar: the account menu (the email, with Log out) at the right end. */
[data-testid="stTopNav"] {{ flex: 1; }}
[data-testid="stTopNav"] > div:has([data-testid="stTopNavSection"]) {{ margin-left: auto; }}

/* Cards: white, thin border, 20px padding, no shadow. */
[class*="st-key-card_"] {{
    background: #ffffff;
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 20px;
}}
@media (max-width: 640px) {{ [class*="st-key-card_"] {{ padding: 16px; }} }}
.card-title {{ font-weight: 600; font-size: 1rem; color: {TEXT}; margin: 0 0 4px 0; }}
.muted {{ color: {MUTED}; font-size: 0.875rem; }}
.empty {{ margin: 12px 0; max-width: 560px; }}
.accent {{ color: {ACCENT}; }}
.good {{ color: {GOOD}; }}
.warning {{ color: {WARNING}; }}
.bad {{ color: {BAD}; }}

/* Stat figures. Net cash flow is the largest; one row on wide screens. */
.stat-grid {{
    display: grid;
    grid-template-columns: 1.6fr repeat(3, 1fr);
    gap: 16px;
    margin-bottom: 16px;
}}
.stat {{ background: #ffffff; border: 1px solid {BORDER}; border-radius: 8px; padding: 20px; }}
.stat-label {{ color: {MUTED}; font-size: 0.875rem; font-weight: 600; }}
.stat-value {{ font-size: 1.5rem; font-weight: 600; color: {TEXT}; line-height: 1.25;
               margin: 8px 0 4px 0; white-space: nowrap; }}
.stat-main .stat-value {{ font-size: 2.25rem; }}
.stat-note {{ font-size: 0.875rem; color: {MUTED}; }}
@media (max-width: 1180px) {{
    .stat-grid {{ grid-template-columns: repeat(3, 1fr); }}
    .stat-main {{ grid-column: 1 / -1; }}
}}
@media (max-width: 640px) {{
    .stat-grid {{ grid-template-columns: 1fr; }}
}}

/* Goal card under a goal answer: four figures, two per row (one on a phone). */
.goal-card {{ background: #ffffff; border: 1px solid {BORDER}; border-radius: 8px; padding: 16px;
              margin: 12px 0 8px 0; }}
.goal-grid {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px 16px; margin-top: 8px; }}
.goal-label {{ color: {MUTED}; font-size: 0.8125rem; font-weight: 600; }}
.goal-value {{ font-size: 1rem; font-weight: 600; color: {TEXT}; margin-top: 4px; }}
.goal-value.good {{ color: {GOOD}; }}
.goal-value.bad {{ color: {BAD}; }}
@media (max-width: 640px) {{ .goal-grid {{ grid-template-columns: 1fr; }} }}

/* Dashboard spending rows: the category is a quiet button that opens its transactions. */
[class*="st-key-category_row_"] {{ padding: 4px 0 12px 0; border-bottom: 1px solid {TRACK}; }}
[class*="st-key-category_row_"]:last-child {{ border-bottom: none; }}
[class*="st-key-category_row_"] .figure {{ font-size: 0.9375rem; text-align: right; white-space: nowrap; }}
[class*="st-key-category_row_"] .bar {{ margin-top: 0; }}

/* Getting started: one row per step; a finished step is muted with a green tick. */
[class*="st-key-step_"] {{ border-top: 1px solid {TRACK}; padding-top: 8px; min-height: 48px; }}
[class*="st-key-step_done_"] [data-testid="stMarkdownContainer"] p {{ color: {MUTED}; }}
[class*="st-key-step_done_"] span[role="img"] {{ color: {GOOD}; }}

/* Ask FinPilot: examples under the question box. */
.st-key-ask_examples {{ flex-wrap: wrap; }}

/* Ledger rows: a name and figures, with a thin bar below (categories, budgets). */
.ledger-row {{ padding: 12px 0; border-bottom: 1px solid {TRACK}; }}
.ledger-row:last-child {{ border-bottom: none; }}
.ledger-head {{ display: flex; justify-content: space-between; gap: 16px; font-size: 0.9375rem; }}
.ledger-head .figure {{ text-align: right; white-space: nowrap; }}
.bar {{ position: relative; height: 6px; background: {TRACK}; border-radius: 4px; margin-top: 8px; }}
.bar-fill {{ height: 100%; border-radius: 4px; }}
.today {{ position: absolute; top: -4px; width: 2px; height: 14px; background: {TEXT};
          border-radius: 1px; }}
.ledger-note {{ font-size: 0.8125rem; color: {MUTED}; margin-top: 4px; }}

/* Recent transactions: a plain ledger table. */
.ledger-table {{ display: table; width: 100%; border-collapse: collapse; font-size: 0.9375rem;
                 border: none; margin: 8px 0 0 0; }}
.ledger-table th, .ledger-table td {{ border: none; background: transparent; padding: 8px; }}
.ledger-table th {{ text-align: left; color: {MUTED}; font-weight: 600; font-size: 0.8125rem;
                    border-bottom: 1px solid {BORDER}; }}
.ledger-table td {{ border-bottom: 1px solid {TRACK}; }}
.ledger-table tr:last-child td {{ border-bottom: none; }}
.ledger-table .num {{ text-align: right; white-space: nowrap; }}
.ledger-table .date {{ white-space: nowrap; color: {MUTED}; }}
.table-scroll {{ overflow-x: auto; }}
@media (max-width: 640px) {{ .ledger-table .category {{ display: none; }} }}

.label {{ display: inline-block; padding: 0 8px; border: 1px solid {BORDER}; border-radius: 4px;
          font-size: 0.75rem; color: {MUTED}; line-height: 20px; white-space: nowrap; }}

/* Transactions: the count and totals of the tab shown, beside Edit and Delete;
   a hint and room above the table for its hover toolbar. */
.totals {{ display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 20px; font-size: 0.9375rem; }}
.totals .figure {{ font-weight: 600; white-space: nowrap; }}
.table-hint {{ margin: -4px 0 12px 0; }}

/* Budgets page: one row per budget, figures and bar beside the edit and delete buttons. */
[class*="st-key-budget_row_"] {{ border-top: 1px solid {TRACK}; }}

/* Assistant: "Tools used" is a quiet, small line under an answer. */
[class*="st-key-tools_"] [data-testid="stExpander"] details {{ border: none; }}
[class*="st-key-tools_"] [data-testid="stExpander"] summary {{
    padding: 4px 0; font-size: 0.8125rem; color: {MUTED};
}}
[class*="st-key-tools_"] [data-testid="stExpander"] summary:hover {{ color: {TEXT}; }}

/* Login: form first on a phone, on the right on wider screens. */
@media (min-width: 640px) {{
    .st-key-login_row [data-testid="stHorizontalBlock"] {{ flex-direction: row-reverse; }}
}}
.headline {{ font-size: 2rem; font-weight: 600; line-height: 1.2; color: {TEXT}; margin: 0 0 12px 0; }}
.lede {{ color: {MUTED}; font-size: 1rem; margin: 0 0 24px 0; }}
</style>
"""


def apply_styles() -> None:
    """Inject the shared CSS. Call once per page run, after set_page_config."""
    st.markdown(_CSS, unsafe_allow_html=True)


def card(name: str, **kwargs):
    """A container styled as a card. name must be unique on the page."""
    return st.container(key=f"card_{name}", **kwargs)
