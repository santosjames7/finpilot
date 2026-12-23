import streamlit as st
from langgraph.errors import GraphRecursionError

from agent.graph import MAX_MESSAGE_CHARS, MessageTooLong, ask_agent
from db.supabase_client import get_supabase_client
from safe_markdown import plain_links
from services.auth import current_user
from ui import goal_card_html, header_row, html

st.set_page_config(layout="centered")

# Shown while the chat is empty; a click asks the question.
EXAMPLES = [
    "How much did I spend this month?",
    "Which category did I spend the most on last month?",
    "Am I close to any of my budget limits?",
    "How does this month compare with last month?",
]
AVATARS = {"user": ":material/person:", "assistant": ":material/smart_toy:"}


def ask_example(question: str) -> None:
    st.session_state["example_question"] = question


def show_tools(tools: list[dict], key: str) -> None:
    # Kept quiet: a small collapsed line under the answer (styles: .st-key-tools_*).
    if not tools:
        st.caption("Answered without looking up your data.")
        return
    with st.container(key=f"tools_{key}"):
        with st.expander(f"Tools used ({len(tools)})", expanded=False):
            for tool in tools:
                status = " (failed)" if tool["failed"] else ""
                st.code(f"{tool['name']}({tool['args']}){status}", language=None)


def show_message(message: dict, key: str = "new") -> None:
    with st.chat_message(message["role"], avatar=AVATARS[message["role"]]):
        if message["role"] == "user":
            st.text(message["content"])  # exactly as typed, not as Markdown
        else:
            # Links and images in an answer (it may quote stored text such as
            # a transaction description) are shown as plain text, also when
            # earlier messages are drawn again.
            st.markdown(plain_links(message["content"]))
            # Built in Python from the plan_goal result, kept with the message
            # so it is drawn again with earlier messages.
            if message.get("goal_card"):
                html(goal_card_html(message["goal_card"]))
            show_tools(message["tools"], key)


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

# The conversation lives only in this browser session; it is not saved.
chat = st.session_state.setdefault("chat", [])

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
    # "unverified" goes back too, so a follow-up cannot reuse a flagged amount.
    history = [
        {"role": m["role"], "content": m["content"], "unverified": m.get("unverified", [])}
        for m in chat
    ]
    with st.chat_message("assistant", avatar=AVATARS["assistant"]):
        try:
            with st.spinner("Looking at your data..."):
                result = ask_agent(client, user.id, question, history)
        except MessageTooLong as error:
            st.warning(str(error))
        except GraphRecursionError:
            st.error("That took too many steps. Try asking a simpler question.")
        except Exception as error:
            st.error(f"The assistant could not answer: {error}")
        else:
            # Only a completed exchange is remembered.
            chat.append({"role": "user", "content": question})
            chat.append({
                "role": "assistant",
                "content": result["answer"],
                "tools": result["tools"],
                "unverified": result["unverified"],
                "goal_card": result.get("goal_card"),
            })
            st.rerun()
