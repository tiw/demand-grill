"""LangGraph assembly.

The v0.1 graph (per ARCHITECTURE §3.2) — every "turn" runs:

    user msg → Extractor → RuleCheck → Drafter → Interviewer → END (wait for user)

Why this order?
- Extractor first: turn raw user text into structured slots
- RuleCheck second: compute missing_fields, advance stage (deterministic gate)
- Drafter third: re-render the right-pane markdown so user sees state move
- Interviewer last: ask the next question informed by all of the above

The graph compiles with a SQLite checkpointer so sessions survive process
restarts and can be resumed by `thread_id`.
"""

from __future__ import annotations

import os
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from src.nodes import (
    drafter_node,
    extractor_node,
    interviewer_node,
    rule_check_node,
)
from src.state import MRDState


# =============================================================================
# Graph builder
# =============================================================================
def build_graph(checkpointer: Any | None = None):
    """Construct and compile the v0.1 graph.

    `checkpointer` is optional for tests (use None → no persistence).
    """
    builder = StateGraph(MRDState)

    builder.add_node("extractor", extractor_node)
    builder.add_node("rule_check", rule_check_node)
    builder.add_node("drafter", drafter_node)
    builder.add_node("interviewer", interviewer_node)

    builder.add_edge(START, "extractor")
    builder.add_edge("extractor", "rule_check")
    builder.add_edge("rule_check", "drafter")
    builder.add_edge("drafter", "interviewer")
    builder.add_edge("interviewer", END)

    return builder.compile(checkpointer=checkpointer)


# =============================================================================
# App-level singleton
# =============================================================================
@lru_cache(maxsize=1)
def get_graph():
    """Return a compiled graph wired to the on-disk SQLite checkpointer.

    Cached so Streamlit reruns don't reopen the DB every render.
    """
    db_path = os.getenv("CHECKPOINT_DB_PATH", "./data/checkpoints.sqlite")
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    # check_same_thread=False so Streamlit's threading model doesn't bite us;
    # SqliteSaver serializes writes internally.
    conn = sqlite3.connect(db_path, check_same_thread=False)
    checkpointer = SqliteSaver(conn)

    return build_graph(checkpointer=checkpointer)


# =============================================================================
# Convenience: run one full turn
# =============================================================================
def step(
    user_message: str,
    *,
    thread_id: str,
    initial_state: MRDState | None = None,
) -> MRDState:
    """Run one full graph turn synchronously.

    For tests / batch runs. Streamlit uses `step_streaming` instead so
    Interviewer tokens render live.
    """
    graph = get_graph()
    config = {"configurable": {"thread_id": thread_id}}

    # If thread is new, prime it with the initial state + user msg.
    # Otherwise LangGraph loads the prior state from checkpoint and we
    # only need to pass the new turn.
    existing = graph.get_state(config)
    if existing.values and existing.values.get("session_id"):
        # resume: only pass the appended user turn
        from src.state import ChatTurn

        prior_history = existing.values.get("chat_history", [])
        new_history = list(prior_history) + [ChatTurn(role="user", content=user_message)]
        update: dict = {"chat_history": new_history, "pending_user_message": user_message}
    else:
        # fresh: build full initial state
        from src.state import ChatTurn

        state = initial_state or MRDState()
        state.chat_history.append(ChatTurn(role="user", content=user_message))
        state.pending_user_message = user_message
        update = state.model_dump()

    result = graph.invoke(update, config=config)
    return MRDState.model_validate(result)


def step_streaming(
    user_message: str,
    *,
    thread_id: str,
    initial_state: MRDState | None = None,
):
    """Run one turn, yielding (event_type, payload) tuples.

    Event types:
    - ("token", str)         — Interviewer token (stream into UI)
    - ("done", MRDState)     — final state after the turn

    Streamlit consumes this with `st.write_stream` for live response rendering.
    """
    graph = get_graph()
    config = {"configurable": {"thread_id": thread_id}}

    # Same priming logic as `step`.
    existing = graph.get_state(config)
    from src.state import ChatTurn

    if existing.values and existing.values.get("session_id"):
        prior_history = existing.values.get("chat_history", [])
        new_history = list(prior_history) + [ChatTurn(role="user", content=user_message)]
        update: dict = {"chat_history": new_history, "pending_user_message": user_message}
    else:
        state = initial_state or MRDState()
        state.chat_history.append(ChatTurn(role="user", content=user_message))
        state.pending_user_message = user_message
        update = state.model_dump()

    # stream_mode="messages" yields (message_chunk, metadata) per LLM token.
    for chunk, metadata in graph.stream(update, config=config, stream_mode="messages"):
        node_name = metadata.get("langgraph_node")
        # Only forward tokens from the Interviewer (extractor uses structured
        # output, no streaming surface; drafter/rule_check don't call LLM).
        if node_name == "interviewer" and getattr(chunk, "content", None):
            yield ("token", chunk.content)

    # After the stream ends, fetch final state.
    final = graph.get_state(config).values
    yield ("done", MRDState.model_validate(final))
