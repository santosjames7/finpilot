"""The FinPilot agent graph.

For now a single node that sends the conversation to the model and adds its
reply. Finance tools will be added later.
"""

import os
from pathlib import Path

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, MessagesState, StateGraph

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
REQUIRED = ["LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"]


def get_chat_model() -> ChatOpenAI:
    """The chat model configured by LLM_BASE_URL, LLM_API_KEY and LLM_MODEL.

    Values already set in the environment win over the .env file.
    """
    load_dotenv(ENV_FILE)
    # Checked first: with a value missing, ChatOpenAI would quietly fall back
    # to OpenAI's own endpoint or an OPENAI_API_KEY from the environment.
    missing = [name for name in REQUIRED if not os.getenv(name, "").strip()]
    if missing:
        raise RuntimeError(
            f"Missing value(s) for {', '.join(missing)}. "
            f"Set them in {ENV_FILE} or in the environment."
        )
    return ChatOpenAI(
        model=os.environ["LLM_MODEL"].strip(),
        base_url=os.environ["LLM_BASE_URL"].strip(),
        api_key=os.environ["LLM_API_KEY"].strip(),
        timeout=60,
    )


def build_agent():
    """Build and compile the agent graph.

    Invoke it with {"messages": [...]}; the result's "messages" holds the
    conversation with the model's reply added at the end.
    """
    model = get_chat_model()

    def chat(state: MessagesState) -> dict:
        return {"messages": [model.invoke(state["messages"])]}

    graph = StateGraph(MessagesState)
    graph.add_node("chat", chat)
    graph.add_edge(START, "chat")
    graph.add_edge("chat", END)
    return graph.compile()
