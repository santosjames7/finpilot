"""The conversation with FinPilot, shared by the Dashboard and the Assistant page.

Both pages draw messages and ask questions through this module, so the same
limits and checks apply wherever a question is asked:

- the agent's own limits (ask_agent: 1,000 characters per message, 8 tool
  calls per question, the number check on every amount);
- links and images in an answer shown as plain text (safe_markdown.plain_links),
  also when earlier messages are drawn again;
- the goal card built in Python from the plan_goal result, kept with the message.

The conversation lives only in this browser session (st.session_state["chat"]);
it is not saved.
"""

import openai
import streamlit as st
from langgraph.errors import GraphRecursionError

import events
from agent.graph import MAX_MESSAGE_CHARS, MessageTooLong, ask_agent
from safe_markdown import has_links, plain_links
from ui import goal_card_html, html

AVATARS = {"user": ":material/person:", "assistant": ":material/smart_toy:"}
LOADING = "Looking at your data..."
# Shown instead of any error text: an error's message can hold addresses,
# settings or data, so only its type is logged (events.assistant_error).
UNAVAILABLE = "The assistant can't be reached right now. Your data is safe. Please try again in a minute."
FAILED = "The assistant could not answer this question. Please try again."
TOO_MANY_STEPS = "That took too many steps. Try asking a simpler question."
# Shown under the chat by the interface, whatever the agent answers: the
# referral is not left to the model.
REFERRAL_NOTE = ("Estimates for budgeting, not professional advice. For investments, debt or taxes, ask a "
                 "licensed adviser. For suspected fraud, contact your bank.")

__all__ = ["AVATARS", "MAX_MESSAGE_CHARS", "ask", "conversation", "latest_exchange", "referral_note",
           "show_message"]


def conversation() -> list[dict]:
    """The shared conversation: user and assistant messages, oldest first."""
    return st.session_state.setdefault("chat", [])


def latest_exchange(chat: list[dict]) -> list[dict]:
    """The last question and its answer (empty while nothing has been answered)."""
    return chat[-2:] if len(chat) >= 2 else []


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
            # a transaction description) are shown as plain text.
            st.markdown(plain_links(message["content"]))
            if message.get("goal_card"):
                html(goal_card_html(message["goal_card"]))
            show_tools(message.get("tools", []), key)


def llm_unavailable(error: BaseException) -> bool:
    """Whether the error (or one it was raised from) means the LLM server
    could not be reached or could not serve the request right now."""
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if isinstance(error, (openai.APIConnectionError, openai.RateLimitError)):
            return True  # includes timeouts
        if isinstance(error, openai.APIStatusError) and error.status_code >= 500:
            return True
        error = error.__cause__ or error.__context__
    return False


def referral_note() -> None:
    """The static advice and referral note under the chat."""
    st.caption(REFERRAL_NOTE)


def ask(client, user_id: str, question: str) -> bool:
    """Ask the agent, with a loading state, and remember the exchange.

    Shows a warning or an error where it is called if there is no answer, and
    returns whether there was one. Only a completed exchange is remembered.
    """
    chat = conversation()
    # "unverified" goes back too, so a follow-up cannot reuse a flagged amount.
    history = [
        {"role": m["role"], "content": m["content"], "unverified": m.get("unverified", [])}
        for m in chat
    ]
    try:
        with st.spinner(LOADING):
            result = ask_agent(client, user_id, question, history)
    except MessageTooLong as error:  # logged where the limit is checked
        st.warning(str(error))  # our own message: the limit and the length only
    except GraphRecursionError:
        events.guardrail_fired("step_limit")
        st.error(TOO_MANY_STEPS)
    except Exception as error:
        events.assistant_error(error)
        st.error(UNAVAILABLE if llm_unavailable(error) else FAILED)
    else:
        if has_links(result["answer"]):
            events.guardrail_fired("link_neutralized")
        chat.append({"role": "user", "content": question})
        chat.append({
            "role": "assistant",
            "content": result["answer"],
            "tools": result["tools"],
            "unverified": result["unverified"],
            "goal_card": result.get("goal_card"),
        })
        return True
    return False
