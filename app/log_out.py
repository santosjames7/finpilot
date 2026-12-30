"""The account menu's "Log out" page (Home.py): end the Supabase session,
forget everything this browser session held (the chat included), and go back
to the login page."""

import streamlit as st

from services.auth import log_out

log_out()  # signs out of Supabase, also if the server cannot be reached
st.session_state.clear()
st.rerun()
