"""Knowledge graph entity models with temporal versioning (SCD Type 2)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Column, DateTime, Float, ForeignKey, Text, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlmodel import Field, SQLModel

from app.db.base import TimestampMixin


class GraphEntity(TimestampMixin, SQLModel, table=True):
    """Knowledge graph node with SCD Type 2 temporal versioning."""

    __tablename__ = "graph_entities"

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
    # Identity
    entity_type: str = Field(
        max_length=50
    )  # person|project|product|decision|technology|team|document|concept
    name: str = Field(max_length=1024)
    normalized_name: str = Field(max_length=1024)  # lowercase, stripped for dedup
    description: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    # Properties
    properties: dict[str, Any] = Field(default={}, sa_column=Column(Text, default="{}"))
    # Source tracking
    source_document_ids: list[str] = Field(default=[], sa_column=Column(Text, default="[]"))
    extraction_confidence: float = Field(default=1.0, sa_type=Float)
    # Vector reference
    embedding_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(PG_UUID(as_uuid=True), nullable=True),
    )
    # Temporal versioning (SCD Type 2)
    valid_from: datetime = Field(
        default_factory=lambda: datetime.now(),
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now(), "nullable": False},
    )
    valid_until: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True), sa_column_kwargs={"nullable": True}
    )
    version: int = Field(default=1)
    is_current: bool = Field(default=True)

    def __repr__(self) -> str:
        return f"<GraphEntity(id={self.id}, type={self.entity_type}, name={self.name}, current={self.is_current})>"


class EntityAlias(SQLModel, table=True):
    """Resolved aliases for entity deduplication."""

    __tablename__ = "entity_aliases"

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
    canonical_entity_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("graph_entities.id", ondelete="CASCADE"),
            nullable=False,
        )
    )
    alias_name: str = Field(max_length=1024)
    normalized_alias: str = Field(max_length=1024)
    resolution_method: str | None = Field(
        default=None, max_length=50
    )  # embedding_similarity|llm_verified|manual
    resolution_confidence: float = Field(default=1.0, sa_type=Float)
    created_at: datetime = Field(
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now(), "nullable": False},
    )

    def __repr__(self) -> str:
        return f"<EntityAlias(alias={self.alias_name}, entity={self.canonical_entity_id})>"
