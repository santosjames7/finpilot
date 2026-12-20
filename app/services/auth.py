"""Sign up, sign in, sign out and profile creation using Supabase Auth."""

import streamlit as st

from db.supabase_client import get_supabase_client


def sign_up(email: str, password: str):
    return get_supabase_client().auth.sign_up({"email": email, "password": password})


def sign_in(email: str, password: str):
    return get_supabase_client().auth.sign_in_with_password(
        {"email": email, "password": password}
    )


def sign_out() -> None:
    # "local" ends this session only, not the user's logins on other devices.
    get_supabase_client().auth.sign_out({"scope": "local"})


def log_out() -> None:
    """Sign out and forget the login stored in this Streamlit session."""
    try:
        sign_out()
    except Exception:
        # The local session is cleared even if the server cannot be reached.
        pass
    st.session_state.pop("user", None)
    st.session_state.pop("session", None)


def current_user(client):
    """Return the logged-in user, or None.

    A login whose Supabase session has ended or can no longer be refreshed
    is cleared.
    """
    if "user" not in st.session_state:
        return None
    try:
        active = client.auth.get_session() is not None
    except Exception:
        active = False
    if not active:
        log_out()
    return st.session_state.get("user")


def ensure_profile(client, user) -> None:
    """Create the user's profile row if it does not exist yet."""
    existing = client.table("profiles").select("id").eq("id", user.id).execute()
    if existing.data:
        return
    client.table("profiles").insert(
        {"id": user.id, "display_name": user.email.split("@")[0]}
    ).execute()
