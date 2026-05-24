"""Extractor Node — structured-output information extraction.

Per ADR-002 this is a Node not an Agent: task boundary is sharp, response
must be JSON, so we use `with_structured_output` instead of letting the
model improvise.

Inputs:  state.chat_history (last few turns), existing slots
Outputs: updated background / objective / key_actions slots
"""

from __future__ import annotations

from typing import Optional

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from src.llm import get_chat_model
from src.prompts import render
from src.state import (
    BackgroundSlot,
    KeyActionSlot,
    MRDState,
    ObjectiveSlot,
    Priority,
)


# =============================================================================
# Schema for structured output (mirrors slots but without provenance fields,
# which we attach after extraction).
# =============================================================================
class _BackgroundOut(BaseModel):
    structured: Optional[str] = Field(
        default=None,
        description="一句话提炼的业务背景；用户没说就填 null",
    )
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)


class _ObjectiveOut(BaseModel):
    statement: Optional[str] = None
    metric: Optional[str] = Field(default=None, description="如 DAU/留存率/转化率")
    baseline: Optional[str] = Field(default=None, description="当前基线值，含单位")
    target: Optional[str] = Field(default=None, description="目标值，含单位")
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)


class _KeyActionOut(BaseModel):
    description: str
    linked_objective: Optional[str] = Field(
        default=None,
        description="如果用户明说了这个 KA 服务于哪个 O，写在这里；否则 null",
    )
    priority: Optional[Priority] = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)


class _ExtractionResult(BaseModel):
    """Full structured extraction output."""

    background: Optional[_BackgroundOut] = None
    objective: Optional[_ObjectiveOut] = None
    key_actions: list[_KeyActionOut] = Field(default_factory=list)


# =============================================================================
# Node
# =============================================================================
def extractor_node(state: MRDState) -> dict:
    # If there's no fresh user content since last extract, skip cheaply.
    if not state.chat_history:
        return {}
    if state.chat_history[-1].role != "user":
        return {}

    recent_serialized = "\n".join(
        f"{t.role}: {t.content}" for t in state.recent_turns(n=8)
    )
    existing_serialized = state.state_summary()

    system_text = render(
        "extractor",
        existing_state=existing_serialized,
        recent_turns=recent_serialized,
    )

    # Use function_calling method explicitly: it's the most portable structured-
    # output mechanism across OpenAI, Anthropic, and DeepSeek (which expose tool-
    # calling but not OpenAI's strict json_schema mode).
    llm = get_chat_model("extractor").with_structured_output(
        _ExtractionResult,
        method="function_calling",
    )
    result: _ExtractionResult = llm.invoke(
        [
            SystemMessage(content=system_text),
            HumanMessage(content="抽取上述对话中的结构化字段，严格遵循 schema。"),
        ]
    )

    # Merge extraction into existing slots. Rule:
    # - if existing confidence >= new confidence and existing has content,
    #   keep existing (avoid regression from a noisy new turn).
    # - else, take the new value.
    last_turn_idx = len(state.chat_history) - 1

    updates: dict = {}

    if result.background and _is_better(
        new_conf=result.background.confidence,
        old_conf=state.background.confidence,
        old_has_content=bool(state.background.structured),
    ):
        updates["background"] = BackgroundSlot(
            raw_text=state.chat_history[-1].content,
            structured=result.background.structured,
            confidence=result.background.confidence,
            source_turns=[*state.background.source_turns, last_turn_idx],
        )

    if result.objective and _is_better(
        new_conf=result.objective.confidence,
        old_conf=state.objective.confidence,
        old_has_content=bool(state.objective.statement),
    ):
        updates["objective"] = ObjectiveSlot(
            statement=result.objective.statement,
            metric=result.objective.metric or state.objective.metric,
            baseline=result.objective.baseline or state.objective.baseline,
            target=result.objective.target or state.objective.target,
            is_validated=False,  # Critic decides this in v0.5
            confidence=result.objective.confidence,
            source_turns=[*state.objective.source_turns, last_turn_idx],
        )

    if result.key_actions:
        # Append-or-update by description match (simple heuristic for v0.1).
        existing = list(state.key_actions)
        existing_descs = {ka.description.strip().lower() for ka in existing}
        for new_ka in result.key_actions:
            key = new_ka.description.strip().lower()
            if key in existing_descs:
                continue  # don't duplicate; v0.5 can do smarter merging
            existing.append(
                KeyActionSlot(
                    description=new_ka.description,
                    linked_objective=new_ka.linked_objective,
                    priority=new_ka.priority,
                    confidence=new_ka.confidence,
                    source_turns=[last_turn_idx],
                )
            )
        if len(existing) != len(state.key_actions):
            updates["key_actions"] = existing

    return updates


def _is_better(*, new_conf: float, old_conf: float, old_has_content: bool) -> bool:
    """Decide whether to overwrite an existing slot.

    Heuristic for v0.1:
    - if there was nothing → take whatever we got
    - else only overwrite when new confidence strictly beats old
    """
    if not old_has_content:
        return True
    return new_conf > old_conf
