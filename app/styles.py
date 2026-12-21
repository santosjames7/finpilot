"""Shared visual styling: card containers and polished buttons and inputs.

Colours match .streamlit/config.toml. Call apply_styles() near the top of a
page, after st.set_page_config().

Two ways to get a card:
- card("name") returns a Streamlit container styled as a card, for wrapping
  widgets and charts: `with card("budgets"): ...`
- class="card" on HTML passed to st.markdown(..., unsafe_allow_html=True),
  for small static blocks.

Any user-entered text put into HTML must go through html.escape().
"""

import streamlit as st

TEAL = "#10b981"
RED = "#ef4444"
AMBER = "#f59e0b"
TEXT = "#1f2937"
MUTED = "#6b7280"
BORDER = "#e5e7eb"

_CSS = f"""
<style>
/* Cards: white, rounded, soft shadow, generous padding, no harsh border. */
.card,
[class*="st-key-card_"] {{
    background: #ffffff;
    border-radius: 16px;
    box-shadow: 0 1px 2px rgba(16, 24, 40, 0.04), 0 4px 16px rgba(16, 24, 40, 0.06);
    padding: 1.25rem 1.5rem;
}}
.card {{ height: 100%; box-sizing: border-box; }}

.card-title {{
    font-size: 1.05rem;
    font-weight: 700;
    color: {TEXT};
    margin: 0 0 0.25rem 0;
}}
.muted, .stat-label {{ color: {MUTED}; font-size: 0.85rem; }}

/* Stat cards: small label, big bold number. The grid puts as many cards on a
   row as fit and wraps the rest, so an amount is never split or cut off. */
.stat-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 1rem;
    margin-bottom: 1rem;
}}
.stat-label {{ font-weight: 600; letter-spacing: 0.01em; }}
.stat-value {{
    font-size: 1.85rem;
    font-weight: 800;
    color: {TEXT};
    line-height: 1.2;
    margin: 0.35rem 0 0.4rem 0;
    white-space: nowrap;
}}
.stat-delta {{ font-size: 0.85rem; font-weight: 600; }}
.positive {{ color: {TEAL}; }}
.negative {{ color: {RED}; }}
.warning {{ color: {AMBER}; }}

/* Buttons: rounded, no harsh border; primary is solid teal. */
.stButton > button,
.stFormSubmitButton > button {{
    border-radius: 12px;
    font-weight: 600;
    padding: 0.55rem 1.1rem;
    border: 1px solid {BORDER};
    transition: filter 0.15s ease, box-shadow 0.15s ease;
}}
.stButton > button[kind="primary"],
.stFormSubmitButton > button[kind="primaryFormSubmit"] {{
    border: none;
    box-shadow: 0 2px 8px rgba(16, 185, 129, 0.25);
}}
.stButton > button:hover,
.stFormSubmitButton > button:hover {{ filter: brightness(0.97); }}

/* Inputs: soft rounded fields. */
.stTextInput input, .stSelectbox [data-baseweb="select"] > div {{
    border-radius: 10px;
}}

/* Progress bars (budget cards). */
.progress-row {{ margin: 0.9rem 0; }}
.progress-head {{
    display: flex; justify-content: space-between; gap: 1rem;
    font-size: 0.92rem; margin-bottom: 0.35rem;
}}
.progress-track {{
    background: #eef2f0; border-radius: 999px; height: 10px; overflow: hidden;
}}
.progress-fill {{ height: 100%; border-radius: 999px; }}

/* Compact tables (recent transactions, month comparison). Streamlit gives
   markdown tables its own borders and sizing; these override them. */
.table-scroll {{ overflow-x: auto; margin-top: 0.5rem; }}
.compact-table {{
    display: table; width: 100%; border-collapse: collapse; font-size: 0.92rem;
    border: none; margin: 0;
}}
.compact-table th, .compact-table td {{ border: none; background: transparent; }}
.compact-table th {{
    text-align: left; color: {MUTED}; font-weight: 600; font-size: 0.8rem;
    padding: 0.4rem 0.6rem; border-bottom: 1px solid {BORDER};
}}
.compact-table td {{
    padding: 0.6rem 0.6rem; border-bottom: 1px solid #f1f3f2; vertical-align: middle;
}}
.compact-table .date {{ white-space: nowrap; }}
.compact-table tr:last-child td {{ border-bottom: none; }}
.compact-table .num {{ text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
.pill {{
    display: inline-block; padding: 0.1rem 0.55rem; border-radius: 999px;
    background: #eef2f0; color: {MUTED}; font-size: 0.78rem; white-space: nowrap;
}}

/* Login page title. */
.brand {{ text-align: center; margin: 1.5rem 0 1.25rem 0; }}
.brand-name {{ font-size: 2.6rem; font-weight: 800; color: {TEXT}; letter-spacing: -0.02em; }}
.brand-name span {{ color: {TEAL}; }}
.brand-tagline {{ color: {MUTED}; font-size: 0.95rem; margin-top: 0.2rem; }}
</style>
"""


def apply_styles() -> None:
    """Inject the shared CSS. Call once per page run, after set_page_config."""
    st.markdown(_CSS, unsafe_allow_html=True)


def card(name: str, **kwargs):
    """A container styled as a card. name must be unique on the page."""
    return st.container(key=f"card_{name}", **kwargs)
