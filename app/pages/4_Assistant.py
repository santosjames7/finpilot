import streamlit as st
from langgraph.errors import GraphRecursionError

from agent.graph import MAX_MESSAGE_CHARS, MessageTooLong, ask_agent
from db.supabase_client import get_supabase_client
from safe_markdown import plain_links
from services.auth import current_user

st.set_page_config(layout="centered")


def show_tools(tools: list[dict]) -> None:
    label = f"Tools used ({len(tools)})" if tools else "No tools used"
    with st.expander(label):
        if not tools:
            st.caption("Answered without looking up your data.")
        for tool in tools:
            status = " (failed)" if tool["failed"] else ""
            st.code(f"{tool['name']}({tool['args']}){status}", language=None)


def show_message(message: dict) -> None:
    with st.chat_message(message["role"]):
        if message["role"] == "user":
            st.text(message["content"])  # exactly as typed, not as Markdown
        else:
            # Links and images in an answer (it may quote stored text such as
            # a transaction description) are shown as plain text, also when
            # earlier messages are drawn again.
            st.markdown(plain_links(message["content"]))
            show_tools(message["tools"])


st.title("Assistant")

user = None
if "user" in st.session_state:
    try:
        client = get_supabase_client()
    except Exception as error:
        st.error(f"Could not set up Supabase: {error}")
        st.stop()
    user = current_user(client)

if not user:
    st.info("Please log in to chat with the assistant.")
    st.stop()

# The conversation lives only in this browser session; it is not saved.
chat = st.session_state.setdefault("chat", [])

caption_column, clear_column = st.columns([4, 1], vertical_alignment="center")
caption_column.caption(
    "Ask about your spending, budgets and savings. The assistant can read "
    "your records but cannot change them."
)
if clear_column.button("Clear chat", disabled=not chat):
    chat.clear()
    st.rerun()

for message in chat:
    show_message(message)

# The agent refuses longer messages too (ask_agent), in case this is bypassed.
question = st.chat_input("Ask about your money", max_chars=MAX_MESSAGE_CHARS)
if question and question.strip():
    question = question.strip()
    show_message({"role": "user", "content": question})
    # "unverified" goes back too, so a follow-up cannot reuse a flagged amount.
    history = [
        {"role": m["role"], "content": m["content"], "unverified": m.get("unverified", [])}
        for m in chat
    ]
    with st.chat_message("assistant"):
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
            })
            st.rerun()
