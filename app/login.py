"""The landing page, the only page shown while logged out (docs/design.md).

A short introduction with an image and three steps. "Log in", "Sign up" and
"Create account" open the login and registration forms in one dialog. The
dialog stays open (it is opened again on each run) until the user logs in or
closes it, so its error messages and busy state are shown in it.
"""

import re
from pathlib import Path

import streamlit as st
from supabase_auth.errors import AuthError

from services.auth import ensure_profile, log_out, sign_in, sign_up

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

ASSETS = Path(__file__).parent / "assets"
LOGO = ASSETS / "finpilot_logo.svg"
HERO = ASSETS / "finpilot_hero.png"
HERO_ALT = ("Stacks of peso coins with a phone on top showing a completed check mark and a short "
            "list, a picture of money that is tracked and in order.")
DIALOG = "auth_dialog"  # the open tab of the account dialog: "Log in" or "Sign up"
TABS = {"Log in": "login", "Sign up": "register"}
STEPS = [
    ("Add or import transactions",
     "Record income and spending one by one, or import a CSV from your bank. Duplicates are skipped."),
    ("Set monthly budgets",
     "Give each spending category a monthly limit and see how each one is tracking as the month goes."),
    ("Ask the assistant",
     "Ask about your spending, budgets or a savings goal. It answers from your own records and "
     "can read them, never change them."),
]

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
                    st.session_state.pop(DIALOG, None)  # the dialog closes with the login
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
                              disabled=busy, on_click=start, args=(key,), key=f"{key}_submit",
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


def open_dialog(tab: str) -> None:
    st.session_state[DIALOG] = tab


def close_dialog() -> None:
    for key in (DIALOG, "auth_feedback", "auth_pending"):
        st.session_state.pop(key, None)


@st.dialog("Your FinPilot account", on_dismiss=close_dialog)
def account_dialog(client) -> None:
    tabs = st.tabs(list(TABS), default=st.session_state.get(DIALOG, "Log in"))
    for tab, key in zip(tabs, TABS.values()):
        with tab:
            auth_form(client, key)


def landing_page(client) -> None:
    st.set_page_config(page_title="FinPilot", layout="wide")
    # Top row: the name on the left, Log in (quiet) and Sign up (primary) on the right.
    with st.container(horizontal=True, vertical_alignment="center", key="landing_top"):
        st.image(str(LOGO), width=152)
        st.space("stretch")
        st.button("Log in", type="tertiary", key="top_log_in", on_click=open_dialog, args=("Log in",))
        st.button("Sign up", type="primary", key="top_sign_up", on_click=open_dialog, args=("Sign up",))

    # The text first, so a phone shows it before the image.
    text, picture = st.columns(2, gap="large", vertical_alignment="center")
    with text:
        st.markdown(
            '<h1 class="headline">Know where your money goes, and what to do next</h1>'
            '<p class="lede">Track spending in pesos, set monthly budgets and ask an assistant that '
            "uses your own numbers</p>",
            unsafe_allow_html=True,
        )
        with st.container(horizontal=True, gap="small", key="landing_actions"):
            st.button("Create account", type="primary", key="hero_create", on_click=open_dialog,
                      args=("Sign up",))
            # A link to the steps below: it scrolls, it does not reload the page.
            st.markdown('<a class="secondary-link" href="#how-it-works">See how it works</a>',
                        unsafe_allow_html=True)
    with picture:
        st.image(str(HERO), alt=HERO_ALT, width="stretch")

    steps = "".join(
        f'<li class="step"><div class="step-number">{number}</div><div class="step-title">{title}</div>'
        f'<div class="muted">{note}</div></li>'
        for number, (title, note) in enumerate(STEPS, start=1)
    )
    st.markdown(f'<section id="how-it-works" class="how"><div class="how-title" role="heading" aria-level="2">How it works</div>'
                f'<ol class="steps">{steps}</ol></section>', unsafe_allow_html=True)

    if DIALOG in st.session_state:
        account_dialog(client)
