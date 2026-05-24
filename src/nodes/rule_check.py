"""Rule Check Node — deterministic Guardrails (Layer 1 per ARCHITECTURE §3).

Per ADR: this is pure Python, NOT an LLM. Catches missing-field problems
instantly and routes back to the Interviewer instead of letting LLM
self-evaluate (which would Sycophancy out and prematurely declare done).

Also drives the stage machine: icebreaker → background → objective →
ka_drilling → review → completed.
"""

from __future__ import annotations

from typing import Literal

from src.state import MRDState, Stage

# How long an objective statement has to be before we accept it as "real"
# (anti-Sycophancy: stops the model from accepting "提升用户体验" as an O).
MIN_OBJECTIVE_LENGTH = 10
MIN_BACKGROUND_LENGTH = 15


def rule_check_node(state: MRDState) -> dict:
    """Compute missing_fields, advance stage, decide is_complete.

    Pure function: no I/O, no LLM. Easy to unit test.
    """
    missing: list[str] = []

    # ---- Background ----
    bg_ok = (
        state.background.structured is not None
        and len(state.background.structured.strip()) >= MIN_BACKGROUND_LENGTH
    )
    if not bg_ok:
        missing.append("background.structured")

    # ---- Objective ----
    obj = state.objective
    obj_statement_ok = (
        obj.statement is not None and len(obj.statement.strip()) >= MIN_OBJECTIVE_LENGTH
    )
    if not obj_statement_ok:
        missing.append("objective.statement")
    if not obj.metric:
        missing.append("objective.metric")
    if not obj.target:
        missing.append("objective.target")
    # baseline is nice-to-have, not blocking in v0.1.

    # ---- Key Actions ----
    if not state.key_actions:
        missing.append("key_actions[0]")
    else:
        for idx, ka in enumerate(state.key_actions):
            if not ka.linked_objective:
                missing.append(f"key_actions[{idx}].linked_objective")

    # ---- Stage advancement ----
    new_stage = _advance_stage(state.stage, state, missing)

    # ---- Completion ----
    is_complete = len(missing) == 0 and new_stage in (Stage.REVIEW, Stage.COMPLETED)

    return {
        "missing_fields": missing,
        "stage": new_stage,
        "is_complete": is_complete,
    }


def _advance_stage(current: Stage, state: MRDState, missing: list[str]) -> Stage:
    """Stage machine — strictly forward only (no regressions)."""
    # First user turn moves us from icebreaker → background.
    has_user_turn = any(t.role == "user" for t in state.chat_history)

    if current == Stage.ICEBREAKER and has_user_turn:
        return Stage.BACKGROUND

    if current == Stage.BACKGROUND and "background.structured" not in missing:
        return Stage.OBJECTIVE

    if current == Stage.OBJECTIVE and not any(
        m.startswith("objective.") for m in missing
    ):
        return Stage.KA_DRILLING

    if current == Stage.KA_DRILLING and not any(
        m.startswith("key_actions") for m in missing
    ):
        return Stage.REVIEW

    if current == Stage.REVIEW and not missing:
        return Stage.COMPLETED

    return current


# =============================================================================
# Routing function — used by LangGraph's add_conditional_edges
# =============================================================================
RouteDecision = Literal["continue", "end"]


def route_after_rule_check(state: MRDState) -> RouteDecision:
    """Where to go after rule check.

    v0.1: stay in the loop until the user explicitly stops, OR the
    Interviewer just spoke (we always pause for user reply).

    The graph design is: every "tick" = one user message → extract →
    rule_check → drafter → interviewer → END (wait for next user input).
    So this router actually always returns "end" for the v0.1 turn-based
    loop. Kept as a function so v0.5 can introduce internal retries.
    """
    return "end"
