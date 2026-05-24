"""Interviewer Agent — the only LLM that faces the user.

Responsibility: turn internal "missing fields" into warm, single-question
prompts to the user. Embeds 5-Whys discipline via the prompt.
"""

from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from src.llm import get_chat_model
from src.prompts import render
from src.state import MRDState


def interviewer_node(state: MRDState) -> dict:
    """Generate the next assistant message based on current state.

    Reads:  state.stage, state.missing_fields, state_summary, recent_turns
    Writes: appends assistant turn to chat_history; sets last_assistant_message
    """
    system_text = render(
        "interviewer",
        stage=state.stage.value,
        state_summary=state.state_summary(),
        missing_fields=", ".join(state.missing_fields) or "(none)",
    )

    # Build the message list. The interviewer is conversational, so feed it
    # the recent dialog turns (not the structured state — that's already in
    # the system prompt as a snapshot).
    messages: list = [SystemMessage(content=system_text)]
    for turn in state.recent_turns(n=10):
        if turn.role == "user":
            messages.append(HumanMessage(content=turn.content))
        elif turn.role == "assistant":
            messages.append(AIMessage(content=turn.content))
        # we skip "system" turns inside chat_history (rare)

    llm = get_chat_model("interviewer")
    response = llm.invoke(messages)
    text = response.content if isinstance(response.content, str) else str(response.content)
    text = text.strip()

    # Mutate a copy of the chat_history list — never mutate state in-place,
    # LangGraph relies on dict-merge semantics.
    new_history = list(state.chat_history)
    from src.state import ChatTurn  # local import to avoid cycles

    new_history.append(ChatTurn(role="assistant", content=text))

    return {
        "chat_history": new_history,
        "last_assistant_message": text,
    }
