"""Supabase client for the current browser session."""

import os
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv
from supabase import Client, create_client

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


# scope="session" matters: the client remembers who is signed in, so a client
# shared by all sessions (the default) would mix up different users' logins.
@st.cache_resource(scope="session")
def get_supabase_client() -> Client:
    load_dotenv(ENV_FILE)
    url = os.getenv("SUPABASE_URL")
    key = os.getenv("SUPABASE_ANON_KEY")
    if not url or not key:
        raise RuntimeError(
            "SUPABASE_URL and SUPABASE_ANON_KEY must be set. "
            "Add them to .env, then restart the app."
        )
    return create_client(url, key)
