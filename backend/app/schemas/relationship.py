"""Knowledge graph relationship schemas."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import Field

from app.schemas.base import BaseSchema, TimestampSchema

# --- GraphRelationship ---


class GraphRelationshipBase(BaseSchema):
    """Base graph relationship schema."""

    relationship_type: str = Field(max_length=50)
    source_entity_id: UUID
    target_entity_id: UUID
    description: str | None = None
    extraction_confidence: float = 1.0


class GraphRelationshipCreate(GraphRelationshipBase):
    """Schema for creating a graph relationship."""

    organization_id: UUID


class GraphRelationshipUpdate(BaseSchema):
    """Schema for updating a graph relationship."""

    relationship_type: str | None = Field(default=None, max_length=50)
    source_entity_id: UUID | None = None
    target_entity_id: UUID | None = None
    description: str | None = None
    extraction_confidence: float | None = None


class GraphRelationshipRead(GraphRelationshipBase, TimestampSchema):
    """Schema for reading a graph relationship."""

    id: UUID
    organization_id: UUID
    properties: dict[str, Any] = Field(default_factory=dict)
    source_document_ids: list = Field(default_factory=list)
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    is_current: bool = True
