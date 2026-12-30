"""Assistant: the whole conversation. Layout rules: docs/design.md.

The conversation and its checks are shared with the Dashboard's "Ask FinPilot"
section (app/chat.py).
"""

import streamlit as st

from chat import AVATARS, MAX_MESSAGE_CHARS, ask, conversation, referral_note, show_message
from db.supabase_client import get_supabase_client
from services.auth import current_user
from ui import header_row, html

st.set_page_config(layout="centered")

# Shown while the chat is empty; a click asks the question.
EXAMPLES = [
    "How much did I spend this month?",
    "Which category did I spend the most on last month?",
    "Am I close to any of my budget limits?",
    "How does this month compare with last month?",
]


def ask_example(question: str) -> None:
    st.session_state["example_question"] = question


user = None
if "user" in st.session_state:
    try:
        client = get_supabase_client()
    except Exception as error:
        st.error(f"Could not set up Supabase: {error}")
        st.stop()
    user = current_user(client)

if not user:
    st.title("Assistant")
    st.info("Please log in to chat with the assistant.")
    st.stop()

chat = conversation()

title_slot, actions = header_row("assistant_header")
with actions:
    if st.button("Clear chat", icon=":material/delete_sweep:", disabled=not chat):
        chat.clear()
        st.rerun()
title_slot.title("Assistant", anchor=False)
st.caption("Ask about your spending, budgets and savings. The assistant can read your records but "
           "cannot change them.")

# The agent refuses longer messages too (ask_agent), in case this is bypassed.
example = st.session_state.pop("example_question", None)
question = st.chat_input("Ask about your money", max_chars=MAX_MESSAGE_CHARS) or example

if not chat and not question:
    html('<div class="muted">Try one of these:</div>')
    # Two per row, made row by row so a phone stacks them in order.
    for first in range(0, len(EXAMPLES), 2):
        for column, number in zip(st.columns(2), range(first, first + 2)):
            column.button(EXAMPLES[number], key=f"example_{number}", on_click=ask_example,
                          args=(EXAMPLES[number],), width="stretch")

for number, message in enumerate(chat):
    show_message(message, str(number))

if question and question.strip():
    question = question.strip()
    show_message({"role": "user", "content": question})
    with st.chat_message("assistant", avatar=AVATARS["assistant"]):
        if ask(client, user.id, question):
            st.rerun()

referral_note()
