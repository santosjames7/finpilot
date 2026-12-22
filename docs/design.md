# Design

The visual direction and rules for FinPilot. The theme is in
`.streamlit/config.toml`; the few rules Streamlit's theme cannot express are in
`app/styles.py`. Prefer a theme or layout option over new CSS.

## Direction

- **Product:** helps people track spending in pesos and stay within monthly
  budgets.
- **Character:** calm, exact, encouraging.
- **World:** a bank passbook and a tidy paper ledger: white pages, thin rules,
  right-aligned figures, little colour.
- **Moment:** one large, carefully drawn cash-flow chart on the Dashboard.
- **Signature:** a small "today" tick on the current month's budget bars. It marks
  how much of the month has passed, so the bar shows at a glance whether spending
  is ahead of or behind the calendar.

## Rules

### Space and layout

- 4px grid: every margin, padding and gap is a multiple of 4px.
- Sidebar about 256px wide.
- Cards: white, 1px border, 8px radius, 20px padding, no shadow.
- Cards side by side in a row have equal heights.
- Page order follows importance; the most important figure is the largest.

### Colour

| Role | Colour | Use |
|---|---|---|
| Page background | `#f5f6f7` | behind cards |
| Surface | `#ffffff` | cards, sidebar, inputs |
| Secondary surface | `#eceef0` | input fields, bar tracks |
| Border | `#dfe2e6` | 1px rules and card borders |
| Text | `#1f2328` | body text and figures (15.8:1 on white) |
| Muted text | `#5b6470` | labels and notes (6.0:1 on white) |
| Accent | `#0f766e` deep teal | primary buttons, the selected item, key data (5.5:1 on white) |
| Status: good | `#2e7d4f` (5.1:1) | under budget, a change for the better |
| Status: warning | `#a15c07` (5.2:1) | close to a budget limit |
| Status: bad | `#b42318` (6.6:1) | over budget, negative net, a change for the worse |

- One accent only. Green, amber and red are used only for status, never to
  decorate.
- Chart data: income in the accent, expenses in neutral grey `#848d98` (3.4:1 on white), net
  cash flow as a dark line.
- No gradients, glows or coloured shadows.
- All text has a contrast of at least 4.5:1 against its background. Status
  colours as text go only on white or the page background (on the secondary
  surface green and amber fall just below 4.5:1).

### Type

- One font: Streamlit's sans-serif (Source Sans 3), which has the peso sign
  (₱).
- Weights 400 to 600 only. Sentence case for titles, labels and buttons.
- Figures use tabular (equal-width) digits and are right-aligned in tables.
- One peso format everywhere: `₱1,234.56`, and `-₱1,234.56` for negatives,
  always with two decimals (`ui.peso`). Chart axes may drop the decimals.

### Icons

- Material icons only (`:material/name:`), one size. No emoji.
- No icons in card titles; icons belong to navigation and buttons.

### Words

- Plain and short. No greetings, exclamation marks or hype.
- A change says what it compares to: "+12% vs last month".
- Empty states say what is missing and offer one clear action.

### Motion

- Hover changes colour subtly. No looping or decorative animation.
  Streamlit's own spinner while something loads is the only exception.

## Login page

- Two columns. Left: a short headline and a preview of a budget card, labelled
  as sample data. Right: the log in / register form.
- On a phone the form comes first.

## Dashboard

1. Title: the selected month, with the month selector and one primary
   "Add transaction" button that opens a dialog.
2. Stat figures without icons or mini charts. Net cash flow is the most
   prominent; income, expenses and balance follow. Each change is "vs last
   month".
3. The cash-flow chart: the largest item on the page.
4. Spending by category as a ranked list with thin bars.
5. Budgets, with the "today" tick in the current month.
6. Recent transactions.

Each section has an empty state with one action.

The title, month picker and button share one row that wraps on narrow
screens; the picker and button stay together. On a phone the stat figures stack
and the recent transactions drop the category column.

## Implementation notes

- Each page sets its own layout with `st.set_page_config(layout=...)`;
  `Home.py` sets none, because a layout set there as well is not applied
  reliably on reruns.
- The logo (`app/assets/finpilot_logo.svg`) is the sidebar's `st.logo` when
  logged in, and a plain image on the login page: an `st.logo` would keep a
  sidebar open there.
- Verified in the browser at 1440px, 1024px and 375px, with data and with an
  empty account. Source Sans draws the peso sign itself (no fallback font).
