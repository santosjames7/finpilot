"""The login and registration page, the only page shown while logged out."""

import re
from decimal import Decimal
from pathlib import Path

import streamlit as st
from supabase_auth.errors import AuthError

from services.auth import ensure_profile, log_out, sign_in, sign_up
from styles import card
from ui import budget_rows_html

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# The login page's preview: a budget card with made-up figures.
SAMPLE_BUDGETS = [
    {"category": "Food and groceries", "limit": Decimal("5000.00"), "spent": Decimal("2850.00"),
     "utilization": Decimal("57.0"), "status": "ok"},
    {"category": "Transportation", "limit": Decimal("2000.00"), "spent": Decimal("1860.00"),
     "utilization": Decimal("93.0"), "status": "near"},
    {"category": "Entertainment", "limit": Decimal("1500.00"), "spent": Decimal("1650.00"),
     "utilization": Decimal("110.0"), "status": "over"},
]
SAMPLE_DAY, SAMPLE_DAYS = 18, 30
LOGO = Path(__file__).parent / "assets" / "finpilot_logo.svg"

# Supabase's messages, reworded so the user knows what to do next.
FRIENDLY_ERRORS = [
    ("invalid login credentials", "Wrong email or password. Check both and try again."),
    ("email not confirmed",
     "Your email is not confirmed yet. Open the link in the email we sent you, then log in."),
    ("user already registered", "This email is already registered. Log in instead."),
    ("password should be at least", "Choose a password of at least 6 characters."),
    ("rate limit", "Too many attempts. Wait a minute and try again."),
    ("security purposes", "Too many attempts. Wait a minute and try again."),
]

ACTIONS = {"login": ("Log in", "Logging in…", sign_in), "register": ("Create account", "Creating your account…", sign_up)}


def friendly(error: AuthError) -> str:
    message = (error.message or "").lower()
    for fragment, text in FRIENDLY_ERRORS:
        if fragment in message:
            return text
    return f"That did not work: {error.message}"


def start(key: str) -> None:
    """Button callback: take the form's values, so the next run can show the button busy."""
    st.session_state["auth_pending"] = (key, st.session_state.get(f"{key}_email", "").strip(),
                                        st.session_state.get(f"{key}_password", ""))
    st.session_state.pop("auth_feedback", None)


def submit(client, key: str, email: str, password: str) -> None:
    """Check the form, call Supabase and either log in or leave a message to show."""
    _, _, action = ACTIONS[key]
    if not email or not password:
        feedback = ("error", "Enter both your email and your password.")
    elif not EMAIL_PATTERN.match(email):
        feedback = ("error", "That email address does not look right. Check it and try again.")
    else:
        try:
            response = action(email, password)
        except AuthError as error:
            feedback = ("error", friendly(error))
        except Exception:
            feedback = ("error", "Could not reach the login service. Check your connection and try again.")
        else:
            # With email confirmation on, Supabase does not report a duplicate
            # email as an error. It returns a placeholder user with no identities.
            if action is sign_up and response.user and response.user.identities == []:
                feedback = ("error", "This email is already registered. Log in instead.")
            elif response.session is None:
                feedback = ("info", "Account created. Check your email to confirm it, then log in.")
            else:
                try:
                    ensure_profile(client, response.user)
                except Exception:
                    log_out()
                    feedback = ("error", "You were signed in, but your profile could not be set up. "
                                         "Please try again.")
                else:
                    st.session_state["user"] = response.user
                    st.session_state["session"] = response.session
                    st.session_state["just_logged_in"] = True
                    return
    st.session_state["auth_feedback"] = (key, *feedback)


def auth_form(client, key: str) -> None:
    label, busy_label, _ = ACTIONS[key]
    pending = st.session_state.get("auth_pending")
    busy = bool(pending) and pending[0] == key
    with st.form(key, border=False):
        st.text_input("Email", key=f"{key}_email", placeholder="you@example.com")
        st.text_input("Password", type="password", key=f"{key}_password",
                      help="At least 6 characters." if key == "register" else None)
        st.form_submit_button(busy_label if busy else label, type="primary", width="stretch",
                              disabled=busy, on_click=start, args=(key,),
                              icon=":material/progress_activity:" if busy else None)

    feedback = st.session_state.get("auth_feedback")
    if feedback and feedback[0] == key:
        (st.error if feedback[1] == "error" else st.info)(feedback[2])

    if busy:
        # The button above is drawn disabled with a busy label while this runs.
        with st.spinner(busy_label):
            st.session_state.pop("auth_pending", None)
            submit(client, *pending)
        st.rerun()


def preview_card() -> None:
    with card("preview"):
        st.markdown(
            '<div class="ledger-head"><span class="card-title">Budgets this month</span>'
            '<span class="label">Sample data</span></div>'
            + budget_rows_html(SAMPLE_BUDGETS, SAMPLE_DAY / SAMPLE_DAYS)
            + f'<div class="ledger-note">The mark on each bar is today: day {SAMPLE_DAY} of {SAMPLE_DAYS}.</div>',
            unsafe_allow_html=True,
        )


def login_page(client) -> None:
    st.set_page_config(page_title="FinPilot · Log in", layout="wide")
    with st.container(horizontal_alignment="center"):
        with st.container(width=960, key="login_row"):
            st.image(str(LOGO), width=152)
            # The form is first, so it comes first on a phone; CSS puts it on the right on wider screens.
            form_column, intro_column = st.columns(2, gap="large")
            with form_column, card("auth"):
                login_tab, register_tab = st.tabs(["Log in", "Register"])
                with login_tab:
                    auth_form(client, "login")
                with register_tab:
                    auth_form(client, "register")
            with intro_column:
                st.markdown(
                    '<div class="headline">Know where every peso goes.</div>'
                    '<div class="lede">Record income and spending, set a monthly limit per category, '
                    "and see how each month is tracking.</div>",
                    unsafe_allow_html=True,
                )
                preview_card()
