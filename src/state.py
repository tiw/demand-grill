"""MRD State Schema — the soul of the system.

Per ADR-005 in ARCHITECTURE.md, schema_version is embedded into state itself
so historical sessions can be migrated forward when fields change.

Design principles:
- Every slot carries a `confidence` or `is_validated` flag so downstream
  nodes (Drafter, Critic) can render/decide based on maturity.
- `source_turns` traces structured fields back to raw conversation, which is
  essential for debugging and the data flywheel.
- `user_edits` is the data flywheel entry point — recorded from day 1.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Annotated, Any, Literal, Optional
from uuid import uuid4

from pydantic import BaseModel, Field

SCHEMA_VERSION = "0.1.0"


# =============================================================================
# Enums
# =============================================================================
class Stage(str, Enum):
    ICEBREAKER = "icebreaker"
    BACKGROUND = "background"
    OBJECTIVE = "objective"
    KA_DRILLING = "ka_drilling"
    REVIEW = "review"
    COMPLETED = "completed"


class Priority(str, Enum):
    P0 = "P0"
    P1 = "P1"
    P2 = "P2"


# =============================================================================
# Slot models — each carries its own maturity signals
# =============================================================================
class BackgroundSlot(BaseModel):
    raw_text: str = ""
    structured: Optional[str] = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    source_turns: list[int] = Field(default_factory=list)


class ObjectiveSlot(BaseModel):
    statement: Optional[str] = None
    metric: Optional[str] = None
    baseline: Optional[str] = None
    target: Optional[str] = None
    is_validated: bool = False
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    source_turns: list[int] = Field(default_factory=list)


class KeyActionSlot(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex[:8])
    description: str
    linked_objective: Optional[str] = None
    priority: Optional[Priority] = None
    open_questions: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    source_turns: list[int] = Field(default_factory=list)


class ChatTurn(BaseModel):
    role: Literal["user", "assistant", "system"]
    content: str
    ts: datetime = Field(default_factory=datetime.utcnow)


class EditDiff(BaseModel):
    """Captured when user edits the right-side doc.

    This is the seed of the RLHF data flywheel — pair (ai_version, user_version)
    is the most valuable artifact this product produces.
    """

    field_path: str  # e.g. "objective.statement"
    ai_version: str
    user_version: str
    ts: datetime = Field(default_factory=datetime.utcnow)


# =============================================================================
# Root state — what flows through LangGraph
# =============================================================================
class MRDState(BaseModel):
    """Global state for one MRD authoring session.

    LangGraph nodes return a partial dict that is merged into this state.
    Lists are explicitly replaced (not appended) by default — nodes that want
    to append should return the full new list.
    """

    # --- identity / schema ---
    session_id: str = Field(default_factory=lambda: uuid4().hex)
    schema_version: str = SCHEMA_VERSION

    # --- stage machine ---
    stage: Stage = Stage.ICEBREAKER

    # --- structured slots ---
    background: BackgroundSlot = Field(default_factory=BackgroundSlot)
    objective: ObjectiveSlot = Field(default_factory=ObjectiveSlot)
    key_actions: list[KeyActionSlot] = Field(default_factory=list)

    # --- conversation ---
    chat_history: list[ChatTurn] = Field(default_factory=list)
    pending_user_message: Optional[str] = None
    last_assistant_message: Optional[str] = None

    # --- routing signals ---
    missing_fields: list[str] = Field(default_factory=list)
    is_complete: bool = False

    # --- rendered output ---
    # Drafter writes the right-pane markdown here; UI reads it directly.
    mrd_markdown: str = ""

    # --- data flywheel ---
    user_edits: list[EditDiff] = Field(default_factory=list)

    # --- timestamps ---
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    # =========================================================================
    # Helpers used by nodes & UI
    # =========================================================================
    def state_summary(self) -> str:
        """Human-readable snapshot for prompt injection.

        Kept terse: the LLM doesn't need our internal scaffolding, just the
        business-relevant fields and their maturity.
        """
        lines: list[str] = [f"Stage: {self.stage.value}"]

        if self.background.structured:
            lines.append(
                f"Background: {self.background.structured} "
                f"(confidence={self.background.confidence:.2f})"
            )
        else:
            lines.append("Background: <unknown>")

        if self.objective.statement:
            obj_bits = [self.objective.statement]
            if self.objective.metric:
                obj_bits.append(f"metric={self.objective.metric}")
            if self.objective.baseline:
                obj_bits.append(f"baseline={self.objective.baseline}")
            if self.objective.target:
                obj_bits.append(f"target={self.objective.target}")
            lines.append("Objective: " + " | ".join(obj_bits))
        else:
            lines.append("Objective: <unknown>")

        if self.key_actions:
            lines.append("Key Actions:")
            for ka in self.key_actions:
                bits = [f"- {ka.description}"]
                if ka.linked_objective:
                    bits.append(f"(→ {ka.linked_objective})")
                if ka.priority:
                    bits.append(f"[{ka.priority.value}]")
                lines.append(" ".join(bits))
        else:
            lines.append("Key Actions: <none yet>")

        return "\n".join(lines)

    def recent_turns(self, n: int = 6) -> list[ChatTurn]:
        return self.chat_history[-n:]

    def to_langchain_messages(self) -> list[dict[str, str]]:
        """Convert chat history to the format expected by LangChain chat models."""
        return [{"role": t.role, "content": t.content} for t in self.chat_history]

    def add_turn(self, role: Literal["user", "assistant", "system"], content: str) -> None:
        self.chat_history.append(ChatTurn(role=role, content=content))
        self.updated_at = datetime.utcnow()


# =============================================================================
# LangGraph integration
# =============================================================================
# LangGraph 0.2+ supports Pydantic models directly as the State type. Nodes
# return a partial dict (e.g. {"stage": Stage.OBJECTIVE}) and LangGraph merges
# it into the model.
GraphState = MRDState


# =============================================================================
# Schema migration scaffolding (ADR-005)
# =============================================================================
def migrate(raw: dict[str, Any]) -> dict[str, Any]:
    """Forward-migrate a raw state dict to the current schema version.

    v0.1 has no prior versions, so this is a no-op stub. When we bump to
    v0.2.0 with breaking changes, add a branch here.
    """
    version = raw.get("schema_version", "0.0.0")
    if version == SCHEMA_VERSION:
        return raw
    # Future:
    # if version == "0.1.0":
    #     raw = _migrate_0_1_0_to_0_2_0(raw)
    raw["schema_version"] = SCHEMA_VERSION
    return raw
