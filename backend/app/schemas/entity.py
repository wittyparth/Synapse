"""Knowledge graph entity and alias schemas."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import Field

from app.schemas.base import BaseSchema, TimestampSchema

# --- GraphEntity ---


class GraphEntityBase(BaseSchema):
    """Base graph entity schema."""

    entity_type: str = Field(max_length=50)
    name: str = Field(max_length=1024)
    description: str | None = None
    properties: dict[str, Any] = Field(default_factory=dict)
    extraction_confidence: float = 1.0


class GraphEntityCreate(GraphEntityBase):
    """Schema for creating a graph entity."""

    organization_id: UUID


class GraphEntityUpdate(BaseSchema):
    """Schema for updating a graph entity."""

    entity_type: str | None = Field(default=None, max_length=50)
    name: str | None = Field(default=None, max_length=1024)
    description: str | None = None
    properties: dict[str, Any] | None = None
    extraction_confidence: float | None = None


class GraphEntityRead(GraphEntityBase, TimestampSchema):
    """Schema for reading a graph entity."""

    id: UUID
    organization_id: UUID
    normalized_name: str | None = None
    source_document_ids: list = Field(default_factory=list)
    embedding_id: UUID | None = None
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    version: int = 1
    is_current: bool = True


# --- EntityAlias ---


class EntityAliasBase(BaseSchema):
    """Base entity alias schema."""

    alias_name: str = Field(max_length=1024)
    normalized_alias: str = Field(max_length=1024)
    resolution_method: str | None = Field(default=None, max_length=50)


class EntityAliasCreate(EntityAliasBase):
    """Schema for creating an entity alias."""

    organization_id: UUID
    canonical_entity_id: UUID


class EntityAliasUpdate(BaseSchema):
    """Schema for updating an entity alias."""

    alias_name: str | None = Field(default=None, max_length=1024)
    normalized_alias: str | None = Field(default=None, max_length=1024)
    resolution_method: str | None = Field(default=None, max_length=50)


class EntityAliasRead(EntityAliasBase, TimestampSchema):
    """Schema for reading an entity alias."""

    id: UUID
    organization_id: UUID
    canonical_entity_id: UUID
    resolution_confidence: float = 1.0
