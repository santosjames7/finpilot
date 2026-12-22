"""FinPilot's entry file (Streamlit Cloud runs this one).

It decides which pages exist for this browser session. Logged out, the only
page is the login page, with no sidebar, so a page's address opens the login
page instead of the page. Logged in, the sidebar lists the four pages and the
account, with a Log out button.
"""

from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

from db.supabase_client import ENV_FILE, get_supabase_client
from login import login_page
from safe_markdown import plain_links
from services.auth import current_user, log_out
from styles import apply_styles

load_dotenv(ENV_FILE)
# Each page sets its own layout; setting one here as well is unreliable on reruns.
st.set_page_config(page_title="FinPilot", page_icon=":material/flight_takeoff:")
apply_styles()

LOGO = Path(__file__).parent / "assets" / "finpilot_logo.svg"
PAGES = [
    st.Page("pages/1_Dashboard.py", title="Dashboard", icon=":material/dashboard:", url_path="dashboard", default=True),
    st.Page("pages/2_Transactions.py", title="Transactions", icon=":material/receipt_long:",
            url_path="transactions"),
    st.Page("pages/3_Budgets.py", title="Budgets", icon=":material/savings:", url_path="budgets"),
    st.Page("pages/4_Assistant.py", title="Assistant", icon=":material/smart_toy:", url_path="assistant"),
]


def end_session() -> None:
    """Sign out of Supabase and forget everything this session held, the chat included."""
    log_out()
    st.session_state.clear()


try:
    client = get_supabase_client()
except Exception as error:
    st.error(f"Could not set up Supabase: {error}")
    st.stop()

had_login = "user" in st.session_state
user = current_user(client)
if had_login and not user:
    # The Supabase session ended on its own: drop the rest of this session too.
    st.session_state.clear()

if not user:
    def login() -> None:
        login_page(client)

    # The pages' addresses open the login page too (hidden, so no menu), instead
    # of Streamlit's "Page not found" message. No page code runs while logged out.
    aliases = [st.Page(login, title="Log in", url_path=path, visibility="hidden")
               for path in ("dashboard", "transactions", "budgets", "assistant")]
    st.navigation([st.Page(login, title="Log in", icon=":material/login:", default=True), *aliases],
                  position="hidden").run()
    st.stop()

st.logo(str(LOGO), size="large")  # only when logged in: a logo keeps a sidebar
page = st.navigation(PAGES)
# Straight to the Dashboard after logging in, whatever address was opened.
# Always switch, also when it is already the page shown: the browser still
# holds the login page as its current page until then.
if st.session_state.pop("just_logged_in", False):
    st.switch_page(PAGES[0])

with st.sidebar.container(key="account"):
    st.caption("Signed in as")
    st.markdown(plain_links(f"**{user.email}**"))  # shown as text, not a mailto link
    if st.button("Log out", icon=":material/logout:", width="stretch"):
        end_session()
        st.rerun()

page.run()
