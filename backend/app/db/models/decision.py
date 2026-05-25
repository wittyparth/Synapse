"""Decision memory models for structured decision capture."""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import Column, Date, DateTime, ForeignKey, Text, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlmodel import Field, SQLModel

from app.db.base import TimestampMixin


class Decision(TimestampMixin, SQLModel, table=True):
    """Structured decision record."""

    __tablename__ = "decisions"

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        sa_column=Column(PG_UUID(as_uuid=True), primary_key=True),
    )
    organization_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        )
    )
    # Decision details
    title: str = Field(max_length=512)
    description: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    context: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    decision_type: str | None = Field(
        default=None, max_length=50
    )  # architectural|process|strategy|technical|hiring|budget
    # Status
    status: str = Field(default="active", max_length=20)  # active|superseded|deprecated|implemented
    # People
    decided_by_user_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True),
    )
    decided_by_entity_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(PG_UUID(as_uuid=True), ForeignKey("graph_entities.id"), nullable=True),
    )
    stakeholders: list[dict[str, Any]] = Field(default=[], sa_column=Column(Text, default="[]"))
    # Date
    decided_at: date | None = Field(default=None, sa_type=Date)
    effective_at: date | None = Field(default=None, sa_type=Date)
    # Source
    source_document_ids: list[str] = Field(default=[], sa_column=Column(Text, default="[]"))
    extraction_confidence: float = Field(default=1.0)  # 1.0 = manually entered
    # Metadata
    tags: list[str] = Field(default=[], sa_column=Column(Text, default="[]"))
    related_entity_ids: list[str] = Field(default=[], sa_column=Column(Text, default="[]"))

    def __repr__(self) -> str:
        return f"<Decision(id={self.id}, title={self.title}, status={self.status})>"


class DecisionOption(SQLModel, table=True):
    """Alternatives considered for a decision."""

    __tablename__ = "decision_options"

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        sa_column=Column(PG_UUID(as_uuid=True), primary_key=True),
    )
    decision_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True), ForeignKey("decisions.id", ondelete="CASCADE"), nullable=False
        )
    )
    title: str = Field(max_length=512)
    description: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    pros: list[str] = Field(default=[], sa_column=Column(Text, default="[]"))
    cons: list[str] = Field(default=[], sa_column=Column(Text, default="[]"))
    is_chosen: bool = Field(default=False)
    rank: int | None = Field(default=None)  # 1 = first choice
    created_at: datetime = Field(
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now(), "nullable": False},
    )

    def __repr__(self) -> str:
        return f"<DecisionOption(id={self.id}, title={self.title}, chosen={self.is_chosen})>"


class DecisionOutcome(SQLModel, table=True):
    """What happened after a decision was made."""

    __tablename__ = "decision_outcomes"

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        sa_column=Column(PG_UUID(as_uuid=True), primary_key=True),
    )
    decision_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True), ForeignKey("decisions.id", ondelete="CASCADE"), nullable=False
        )
    )
    rating: str | None = Field(default=None, max_length=20)  # positive|neutral|negative
    summary: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    evidence: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    documented_by_user_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True),
    )
    documented_at: datetime = Field(
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now(), "nullable": False},
    )
    created_at: datetime = Field(
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now(), "nullable": False},
    )

    def __repr__(self) -> str:
        return f"<DecisionOutcome(id={self.id}, decision={self.decision_id}, rating={self.rating})>"
