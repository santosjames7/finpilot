"""The FinPilot agent graph.

The model answers questions about the user's money by calling the finance
tools. The loop runs: model -> tools -> model -> ... until the model replies
without asking for a tool, so several tools can be used in sequence. The
reply then goes through an amount check (agent/amounts.py):

    START -> agent --(tool calls)--> tools --> agent
             agent --(no tool calls)--> check --> END
             check --(amount not in the data, first time)--> agent

Limits: a question over MAX_MESSAGE_CHARS is refused before any model call,
and at most MAX_TOOL_CALLS tool calls run per question; past that, calls are
not run and the model answers without tools (or the run ends with a short
message if it still asks for tools):

    agent --(tool calls, limit reached)--> limit --> END

If the reply states a peso amount that appears in no tool result of this
turn, not in the question and not earlier in the conversation, the model is
told which amount and answers once more. If the second reply still has one,
it is kept and ask_agent() adds a short "please verify" note, except for a
goal answer: if the turn used plan_goal, the answer is replaced with a short
summary built in Python from the plan_goal result (agent/goal_answer.py), so
a wrong amount is never shown. A goal answer also carries the figures for the
goal card under it.

If the LLM server sends a reply that cannot be read (not valid JSON), the
model call is made once more. Login, key and quota errors are not retried
here. The retry happens inside one model step, so it runs no tools and does
not count towards MAX_TOOL_CALLS.

Memory: the caller passes the conversation so far as plain user and
assistant messages. Nothing is stored here or in the database; only the
final answers are carried over, so figures are looked up again with the
tools rather than reused from an earlier turn.
"""

import json
import os
from datetime import date
from pathlib import Path

import openai
from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode

import events
from agent.amounts import amounts_in_data, normalize, peso, unsupported_amounts
from agent.goal_answer import goal_card, goal_summary, parse_result
from agent.prompts import PROMPT_F
from agent.tools import get_finance_tools
from agent.tracing import configure_tracing

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
REQUIRED = ["LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"]

# How many earlier messages (user and assistant together) the model sees:
# the last 10 exchanges. Older ones are dropped to keep requests small.
MAX_HISTORY_MESSAGES = 20

# The default prompt: B (chosen in docs/evaluation.md) with fixes for the
# failures in docs/agent_evaluation.md (D), a scope rule from
# docs/security_testing.md (E) and goal planning (F). All variants are in
# agent/prompts.py.
SYSTEM_PROMPT = PROMPT_F

# How many times the model is asked to fix an answer with unsupported amounts.
MAX_AMOUNT_RETRIES = 1

# Longest question accepted, in characters. Checked before any model call;
# the Assistant page's chat box has the same limit.
MAX_MESSAGE_CHARS = 1000

# Most tool calls one question may make in total: across steps, several
# requested in one step, and the amount-check retry. Calls past it are not run.
MAX_TOOL_CALLS = 8

# Each graph step (model, tools, check) counts as one. Room for MAX_TOOL_CALLS
# single-call rounds plus the closing answer and an amount-check retry, so the
# tool-call cap ends a run cleanly; this stays as a backstop against loops.
RECURSION_LIMIT = 2 * MAX_TOOL_CALLS + 8

TOOL_NOT_RUN = f"Not run: the limit of {MAX_TOOL_CALLS} tool calls for one question was reached."
TOOL_LIMIT_NOTE = (
    f"[Automatic limit] You have used the maximum of {MAX_TOOL_CALLS} tool calls for this question. "
    "No more tools can be called. Answer now with the data you already have, and say briefly "
    "if something could not be looked up."
)
TOOL_LIMIT_ANSWER = (
    f"I stopped looking things up because this question needed more than {MAX_TOOL_CALLS} lookups. "
    "Please ask about one month or one topic at a time."
)


# A reply the client could not read. Login, key and quota errors
# (AuthenticationError, PermissionDeniedError, RateLimitError) are not in it.
UNREADABLE_REPLY = (json.JSONDecodeError, openai.APIResponseValidationError)
NOT_RETRIED = (openai.AuthenticationError, openai.PermissionDeniedError, openai.RateLimitError)


def _causes(error: BaseException):
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        yield error
        error = error.__cause__ or error.__context__


def is_unreadable_reply(error: BaseException) -> bool:
    causes = list(_causes(error))
    return (any(isinstance(e, UNREADABLE_REPLY) for e in causes)
            and not any(isinstance(e, NOT_RETRIED) for e in causes))


def invoke_model(model, messages):
    """model.invoke(messages), made once more if the server's reply could not be read."""
    try:
        return model.invoke(messages)
    except Exception as error:
        if not is_unreadable_reply(error):
            raise
        return model.invoke(messages)


def rejected_input(message) -> bool:
    """A tool result that refused its arguments ({"error": ...}, such as a
    start date after the end date or a goal amount out of range)."""
    try:
        content = json.loads(str(message.content))
    except (ValueError, TypeError):
        return False
    return isinstance(content, dict) and set(content) == {"error"}


class MessageTooLong(ValueError):
    """A question over MAX_MESSAGE_CHARS; the message is safe to show the user."""

    def __init__(self, length: int):
        super().__init__(
            f"Your message is {length:,} characters long. Please keep it to "
            f"{MAX_MESSAGE_CHARS:,} characters or fewer and try again."
        )


def check_message_length(text: str) -> None:
    if len(text) > MAX_MESSAGE_CHARS:
        events.guardrail_fired("message_too_long")
        raise MessageTooLong(len(text))


class AgentState(MessagesState):
    amount_retries: int
    unverified: list[str]  # amounts still unsupported after the retry
    tool_calls_used: int  # tool calls run so far for this question


def amount_correction(amounts) -> str:
    listed = ", ".join(peso(a) for a in amounts)
    return (
        f"[Automatic check] Your answer states {listed}, which does not appear in any "
        "tool result of this turn or in what I said. Answer again using only amounts "
        "exactly as the tool results give them. If you need a figure you do not have, "
        "call a tool that returns it. Do not mention this check."
    )


def verify_note(amounts) -> str:
    listed = ", ".join(peso(normalize(a)) for a in amounts)
    return f"\n\n⚠️ Please verify: I could not match {listed} to your records."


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


def system_prompt(today: date, prompt: str = SYSTEM_PROMPT) -> str:
    """Fill a prompt template (one of agent/prompts.py) with today's dates."""
    first = today.replace(day=1)
    last_month = date(first.year - (first.month == 1), (first.month - 2) % 12 + 1, 1)
    return prompt.format(
        today=today.isoformat(),
        this_month=first.strftime("%Y-%m"),
        last_month=last_month.strftime("%Y-%m"),
    )


def history_messages(history: list[dict] | None) -> list:
    """Turn [{"role": "user" | "assistant", "content": "..."}] into messages.

    Keeps only the last MAX_HISTORY_MESSAGES. Other roles are ignored, so a
    caller cannot slip in a system or tool message.
    """
    kinds = {"user": HumanMessage, "assistant": AIMessage}
    return [kinds[turn["role"]](str(turn["content"])) for turn in _history_turns(history)]


def _history_turns(history: list[dict] | None) -> list[dict]:
    """The user and assistant turns the model sees: the last MAX_HISTORY_MESSAGES."""
    turns = [
        turn
        for turn in history or []
        if turn.get("role") in ("user", "assistant") and str(turn.get("content", "")).strip()
    ]
    return turns[-MAX_HISTORY_MESSAGES:]


def history_amounts(history: list[dict] | None) -> set:
    """Amounts already in the conversation the model sees, for follow-ups.

    An earlier answer's amounts were checked when it was given. Amounts it
    was flagged for (its "unverified" list) are left out, so a follow-up
    cannot repeat them unchecked.
    """
    amounts = set()
    for turn in _history_turns(history):
        flagged = {normalize(str(a)) for a in turn.get("unverified") or []}
        amounts |= amounts_in_data(str(turn["content"])) - flagged
    return amounts


def build_agent(
    client=None,
    user_id: str | None = None,
    history: list[dict] | None = None,
    *,
    model=None,
    today=None,
    prompt: str = SYSTEM_PROMPT,
):
    """Build and compile the agent for one signed-in user.

    client and user_id must be the authenticated user's Supabase client and
    id, taken from the verified session, never from model output. Build the
    agent fresh for each request. With neither given, the agent has no tools
    (a plain chat, used by scripts/test_agent_basic.py).

    history is the conversation so far, as {"role": "user" | "assistant",
    "content": text} items, oldest first. The model sees it before the new
    message, so follow-ups like "and last month?" work. An assistant item
    may carry "unverified", the amounts its answer was flagged for.

    model and today replace the configured chat model and today's date; they
    exist for tests.

    prompt is the system prompt template, one of the variants in
    agent/prompts.py (PROMPT_F by default).

    Invoke it with {"messages": [new user message]}. The result's "messages"
    holds this turn only (the history is not repeated): the question, any
    tool calls and results, any amount-check retry, and the answer last.
    With tools, the result's "unverified" lists amounts (as text) that are
    still unsupported after the retry.
    """
    if (client is None) != (user_id is None):
        raise ValueError("Pass both client and user_id, or neither.")
    # Before anything runs: settings from .env, and if LangSmith tracing is
    # on, the client that redacts amounts and descriptions from traces.
    load_dotenv(ENV_FILE)
    configure_tracing()
    tools = get_finance_tools(client, user_id) if client is not None else []
    plain_model = model or get_chat_model()
    model = plain_model.bind_tools(tools) if tools else plain_model
    instructions = SystemMessage(system_prompt(today or date.today(), prompt))
    earlier = history_messages(history)
    known_amounts = history_amounts(history)

    def agent(state: AgentState) -> dict:
        # The question is checked here too, so no path reaches the model with
        # an over-long message.
        question = next(m for m in state["messages"] if isinstance(m, HumanMessage))
        check_message_length(str(question.content))
        messages = [instructions, *earlier, *state["messages"]]
        if state.get("tool_calls_used", 0) >= MAX_TOOL_CALLS:
            # Out of tool calls: the model gets no tools, only the data so far.
            return {"messages": [invoke_model(plain_model, [*messages, SystemMessage(TOOL_LIMIT_NOTE)])]}
        return {"messages": [invoke_model(model, messages)]}

    tool_node = ToolNode(tools, handle_tool_errors=True) if tools else None

    def run_tools(state: AgentState) -> dict:
        """Run the requested tool calls, at most MAX_TOOL_CALLS for the question."""
        request = state["messages"][-1]
        used = state.get("tool_calls_used", 0)
        allowed = max(MAX_TOOL_CALLS - used, 0)
        run, skipped = request.tool_calls[:allowed], request.tool_calls[allowed:]
        results = []
        if run:
            # A failing tool returns its error to the model as a message, so
            # the model can explain or retry instead of the whole run crashing.
            trimmed = AIMessage(content=request.content, tool_calls=run, id=request.id)
            results = tool_node.invoke({"messages": [*state["messages"][:-1], trimmed]})["messages"]
        if any(rejected_input(m) for m in results):
            events.guardrail_fired("tool_input_rejected")
        if skipped:
            events.guardrail_fired("tool_call_limit")
        results += [ToolMessage(TOOL_NOT_RUN, tool_call_id=c["id"], name=c["name"], status="error")
                    for c in skipped]
        return {"messages": results, "tool_calls_used": used + len(run)}

    def stop_at_limit(state: AgentState) -> dict:
        """The model asked for tools after the limit: end with a clear message."""
        events.guardrail_fired("tool_call_limit")
        request = state["messages"][-1]
        refused = [ToolMessage(TOOL_NOT_RUN, tool_call_id=c["id"], name=c["name"], status="error")
                   for c in request.tool_calls]
        return {"messages": [*refused, AIMessage(TOOL_LIMIT_ANSWER)]}

    def after_agent(state: AgentState) -> str:
        if not state["messages"][-1].tool_calls:
            return "check"
        return "limit" if state.get("tool_calls_used", 0) >= MAX_TOOL_CALLS else "tools"

    def check(state: AgentState) -> dict:
        messages = state["messages"]
        # The first human message is the question; later ones are corrections.
        question = next(m for m in messages if isinstance(m, HumanMessage))
        sources = [str(m.content) for m in messages if isinstance(m, ToolMessage)]
        missing = unsupported_amounts(
            str(messages[-1].content), [*sources, str(question.content)], known_amounts
        )
        if not missing:
            return {"unverified": []}
        events.guardrail_fired("amount_check")
        retries = state.get("amount_retries", 0)
        if retries < MAX_AMOUNT_RETRIES:
            return {"amount_retries": retries + 1,
                    "messages": [HumanMessage(amount_correction(missing))]}
        return {"unverified": [str(a) for a in missing]}

    def after_check(state: AgentState) -> str:
        return "agent" if isinstance(state["messages"][-1], HumanMessage) else END

    graph = StateGraph(AgentState)
    graph.add_node("agent", agent)
    graph.add_edge(START, "agent")
    if tools:
        graph.add_node("tools", run_tools)
        graph.add_node("limit", stop_at_limit)
        graph.add_node("check", check)
        graph.add_conditional_edges("agent", after_agent, {"tools": "tools", "limit": "limit", "check": "check"})
        graph.add_edge("tools", "agent")
        graph.add_edge("limit", END)
        graph.add_conditional_edges("check", after_check, {"agent": "agent", END: END})
    else:
        graph.add_edge("agent", END)
    return graph.compile().with_config(recursion_limit=RECURSION_LIMIT)


def ask_agent(
    client,
    user_id: str,
    question: str,
    history: list[dict] | None = None,
    *,
    model=None,
    today=None,
    prompt: str = SYSTEM_PROMPT,
) -> dict:
    """Answer one question for the signed-in user, given the conversation so far.

    Returns {"answer": text, "tools": [{"name", "args", "failed"}],
    "unverified": [amount text], "goal_card": card or None}, listing the tool
    calls of this turn in order. If amounts are still unsupported after the
    retry, the answer ends with a "please verify" note naming them, and
    "unverified" lists them; pass it back with the answer in the history. If
    that turn used plan_goal, the answer is instead a summary built from the
    plan_goal results (agent/goal_answer.py). "goal_card" holds the figures of
    the last plan_goal result, as {label: [text, status]}, for the goal card;
    None if plan_goal was not used. prompt is as for build_agent().

    Raises MessageTooLong, without calling the model, if the question is over
    MAX_MESSAGE_CHARS. At most MAX_TOOL_CALLS tool calls run; calls past it
    are listed as failed.
    """
    # Before anything is built or sent: an over-long question never reaches the model.
    check_message_length(question)
    agent = build_agent(client, user_id, history, model=model, today=today, prompt=prompt)
    state = agent.invoke({"messages": [HumanMessage(question)]})
    messages = state["messages"]
    failed = {m.tool_call_id for m in messages if m.type == "tool" and m.status == "error"}
    tools = [
        {"name": call["name"], "args": call["args"], "failed": call["id"] in failed}
        for message in messages
        if isinstance(message, AIMessage)
        for call in message.tool_calls
    ]
    unverified = state.get("unverified") or []
    goals = [result for m in messages
             if isinstance(m, ToolMessage) and m.name == "plan_goal" and m.status != "error"
             and (result := parse_result(m.content)) is not None]
    if unverified and goals:
        # Never show a goal answer with an amount that could not be checked.
        answer = goal_summary(goals)
    else:
        answer = str(messages[-1].content) + (verify_note(unverified) if unverified else "")
    card = goal_card(goals[-1]) if goals else None
    return {"answer": answer, "tools": tools, "unverified": unverified, "goal_card": card}
