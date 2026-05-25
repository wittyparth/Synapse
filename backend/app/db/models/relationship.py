"""Knowledge graph relationship model (edge)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Column, DateTime, Float, ForeignKey, Text, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlmodel import Field, SQLModel

from app.db.base import TimestampMixin


class GraphRelationship(TimestampMixin, SQLModel, table=True):
    """Knowledge graph edge between two entities."""

    __tablename__ = "graph_relationships"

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
    source_entity_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("graph_entities.id", ondelete="CASCADE"),
            nullable=False,
        )
    )
    target_entity_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("graph_entities.id", ondelete="CASCADE"),
            nullable=False,
        )
    )
    # Relationship type
    relationship_type: str = Field(
        max_length=50
    )  # works_on|leads|decided_by|mentions|uses|depends_on|contradicts|supersedes|related_to
    description: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    properties: dict[str, Any] = Field(default={}, sa_column=Column(Text, default="{}"))
    # Source tracking
    source_document_ids: list[str] = Field(default=[], sa_column=Column(Text, default="[]"))
    extraction_confidence: float = Field(default=1.0, sa_type=Float)
    # Temporal
    valid_from: datetime = Field(
        default_factory=lambda: datetime.now(),
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now(), "nullable": False},
    )
    valid_until: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True), sa_column_kwargs={"nullable": True}
    )
    is_current: bool = Field(default=True)

    def __repr__(self) -> str:
        return (
            f"<GraphRelationship(id={self.id}, "
            f"{self.source_entity_id} -[{self.relationship_type}]-> {self.target_entity_id})>"
        )
