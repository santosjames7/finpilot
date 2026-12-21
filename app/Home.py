import streamlit as st
from dotenv import load_dotenv
from supabase_auth.errors import AuthError

from db.supabase_client import ENV_FILE, get_supabase_client
from services.auth import (
    current_user,
    ensure_profile,
    log_out,
    sign_in,
    sign_up,
)
from styles import apply_styles, card

load_dotenv(ENV_FILE)
st.set_page_config(page_title="FinPilot", layout="centered")
apply_styles()


def complete_login(client, response) -> None:
    try:
        ensure_profile(client, response.user)
    except Exception as error:
        log_out()
        st.error(f"Signed in, but your profile could not be set up: {error}")
        return
    st.session_state["user"] = response.user
    st.session_state["session"] = response.session
    st.rerun()


def auth_form(client, key: str, label: str, action) -> None:
    with st.form(key, border=False):
        email = st.text_input("Email", key=f"{key}_email").strip()
        password = st.text_input("Password", type="password", key=f"{key}_password")
        submitted = st.form_submit_button(label, type="primary", width="stretch")

    if not submitted:
        return
    if not email or not password:
        st.error("Enter both an email and a password.")
        return

    try:
        response = action(email, password)
    except AuthError as error:
        st.error(f"{label} failed: {error.message}")
        return
    except Exception as error:
        st.error(f"{label} failed: could not reach Supabase ({error}).")
        return

    # With email confirmation on, Supabase does not report a duplicate email as
    # an error. It returns a placeholder user that has no identities.
    if action is sign_up and response.user and response.user.identities == []:
        st.error("Register failed: this email is already registered.")
    elif response.session is None:
        st.info("Check your email to confirm your account, then log in.")
    else:
        complete_login(client, response)


st.markdown(
    '<div class="brand"><div class="brand-name">Fin<span>Pilot</span></div>'
    '<div class="brand-tagline">Your personal finance assistant and budget tracker</div></div>',
    unsafe_allow_html=True,
)

try:
    client = get_supabase_client()
except Exception as error:
    st.error(f"Could not set up Supabase: {error}")
    st.stop()

user = current_user(client)

# One narrow card in the middle of the page, not full width.
_, middle, _ = st.columns([1, 3, 1])
with middle, card("auth"):
    if user:
        st.text(f"Logged in as {user.email}")
        if st.button("Log out", width="stretch"):
            log_out()
            st.rerun()
    else:
        login_tab, register_tab = st.tabs(["Login", "Register"])
        with login_tab:
            auth_form(client, "login", "Login", sign_in)
        with register_tab:
            auth_form(client, "register", "Register", sign_up)
