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
- No sidebar: navigation is a top bar (see Navigation).
- Content at most 1200px wide, centred (plus 80px padding each side), on the
  wide pages; the Assistant keeps Streamlit's narrow layout.
- Cards: white, 1px border, 8px radius, 20px padding, no shadow.
- Cards side by side in a row have equal heights.
- Page order follows importance; the most important figure is the largest.

### Colour

| Role | Colour | Use |
|---|---|---|
| Page background | `#f5f6f7` | behind cards |
| Surface | `#ffffff` | cards, the phone menu, inputs |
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

## Navigation

- Logged in: Streamlit's top navigation (`st.navigation(position="top")`). The
  logo (FinPilot) on the left, then Dashboard, Transactions, Budgets and
  Assistant with icons; the current page is highlighted. At the right end, an
  account menu labelled with the user's email, holding "Log out".
- On a phone the bar folds into Streamlit's compact menu (the button at the top
  left): the four pages, then the email and "Log out" right under them.
- Log out (`app/log_out.py`) ends the Supabase session, clears all session data
  (the chat included) and returns to the login page.
- Logged out: no navigation at all, only the login page.

## Login page

- Two columns. Left: a short headline and a preview of a budget card, labelled
  as sample data. Right: the log in / register form.
- On a phone the form comes first.

## Dashboard

1. Title: the selected month, with the month selector and one primary
   "Add transaction" button that opens a dialog.
2. For a new account, a "Get started" card: record your income, set a monthly
   budget, record an expense. Each step ticks off (a green tick, the text
   muted, "Done") from the records themselves, not from clicks, and the card
   goes away once all three are done.
3. Stat figures without icons or mini charts. Net cash flow is the most
   prominent; income, expenses and balance follow. Each change is "vs last
   month".
4. "Ask FinPilot": a question box, three example questions (a click asks
   it), the latest question and answer with its goal card, and "Open full
   chat". It shares the conversation with the Assistant page through
   `app/chat.py`, so the same limits, plain links and number check apply. It is
   a fragment: asking redraws only this card. While it loads, the question and
   Streamlit's spinner take the previous answer's place.
5. The cash-flow chart: the largest item on the page.
6. Spending by category as a ranked list with thin bars. Each category name is
   a quiet button that opens Transactions filtered to that category's
   expenses in the selected month.
7. Budgets, with the "today" tick in the current month.
8. Recent transactions.

Each section has an empty state with one action.

The title, month picker and button share one row that wraps on narrow
screens; the picker and button stay together. On a phone the stat figures stack
and the recent transactions drop the category column.

## Transactions

- Title row: "Import CSV" (secondary) and "Add transaction" (primary).
- One card: tabs All (the default), Expenses and Income; under them the
  filters on one row (a date range and a category), then the count and total
  of what is shown beside Edit and Delete, then the table. The table comes
  first on the page, with 20 rows per page.
- The tabs replace a type filter. The count and total follow the tab and the
  filters: on All, income, expenses and net (a negative net in red); on
  Expenses or Income, one total. The category list holds only the categories
  of the tab's type; one that does not fit a new tab goes back to All.
- Changing tab keeps the dates and clears the selected row, so Edit and Delete
  never act on a row out of view. "Add transaction" starts with the tab's
  type (expense on All).
- Columns: date, description, amount, category. The amount is signed
  (expenses with a minus), so the sign shows the type; amount comes before
  category so a phone shows it without scrolling sideways.
- A category on the Dashboard opens this page on the Expenses tab, filtered
  to that category and month; the filters are then the user's to change.
- Edit and delete act on the selected row. Add and edit open a dialog; delete
  opens a confirmation that says it cannot be undone. After any change the
  selection is cleared, so it can never point at a different row.
- The Add transaction dialog (shared with the Dashboard, `app/add_form.py`)
  starts on today and on the last category saved for that type in this
  session. "Save and add another" saves, keeps the dialog open with the date,
  type and category kept and the description and amount empty, and closing the
  dialog then redraws the page. After an expense, the notice says what is left
  of that category's budget for the month, if it has one.
- CSV import opens a dialog with the preview, the skipped duplicates and the
  rows with errors before anything is saved.
- Stored text is shown in the table as typed, never as Markdown or HTML.

## Budgets

- Title row: the month picker and "Set a budget" (primary), which opens a
  dialog. Setting a category that already has a budget replaces it, and the
  dialog says so.
- One card: the month's totals, then one row per budget with spent, the
  limit, what is left, a thin bar and the "today" tick, with edit and delete
  beside it. Delete asks first.
- Status in words as well as colour: "Within the limit, ₱x left", "Close to
  the limit, ₱x left", "Over the limit by ₱x" (`ui.budget_rows_html`, shared
  with the Dashboard and the login preview).

## Assistant

- Narrow layout. Title row with "Clear chat" (secondary, disabled while the
  chat is empty).
- An empty chat shows four example questions; a click asks it.
- "Tools used (n)" is a small, collapsed line under an answer; an answer that
  used no tools has a one-line caption instead.
- A goal answer (one that used `plan_goal`) has a small goal card under it,
  built in Python from the tool's result, not from the model's text: a white
  card (1px border, 8px radius, 16px padding) titled "Goal estimate" with four
  figures two per row (one per row on a phone): monthly amount needed, average
  monthly net, on track or short by how much, and time at the current pace.
  A figure that cannot be worked out says "Not enough data yet". Status is in
  words, coloured green or red only to repeat them. The card is stored with
  the message, so it is drawn again with earlier messages.
- Answers keep the existing limits: links and images shown as plain text
  (`safe_markdown.plain_links`), 1,000 characters per message, 8 tool calls
  per question.

## Implementation notes

- Each page sets its own layout with `st.set_page_config(layout=...)`;
  `Home.py` sets none, because a layout set there as well is not applied
  reliably on reruns.
- The logo (`app/assets/finpilot_logo.svg`) is the top bar's `st.logo` when
  logged in, and a plain image on the login page, which has no navigation.
- The account menu is a navigation section named by the email; its one page,
  Log out, is `app/log_out.py`. `app/styles.py` moves it to the right end of
  the bar and sets the maximum content width (on `[data-layout="wide"]`).
- The conversation and its display are in `app/chat.py`, shared by the
  Dashboard and the Assistant page.
- Shared pieces live in `app/ui.py` (`header_row`, `month_picker`, `card_title`,
  `transaction_fields`, `budget_rows_html`) and `app/styles.py` (`card`).
- Verified in the browser at 1440px, 1024px and 375px, with data and with an
  empty account, for every page. Source Sans draws the peso sign itself (no fallback font).
