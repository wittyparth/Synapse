"""Knowledge graph Pydantic schemas."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import Field

from app.schemas.base import BaseSchema, TimestampSchema

# --- Entity ---


class EntityBase(BaseSchema):
    """Base entity schema."""

    entity_type: str = Field(
        max_length=50,
        description="person|project|product|decision|technology|team|document|concept",
    )
    name: str = Field(max_length=1024)
    description: str | None = None
    properties: dict[str, Any] = Field(default_factory=dict)
    extraction_confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class EntityCreate(EntityBase):
    """Schema for creating a new entity."""

    source_document_ids: list[str] = Field(default_factory=list)


class EntityUpdate(BaseSchema):
    """Schema for updating an entity."""

    name: str | None = Field(default=None, max_length=1024)
    description: str | None = None
    properties: dict[str, Any] | None = None
    source_document_ids: list[str] | None = None
    extraction_confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class EntityRead(EntityBase, TimestampSchema):
    """Schema for reading an entity."""

    id: UUID
    organization_id: UUID
    normalized_name: str
    source_document_ids: list[str]
    embedding_id: UUID | None = None
    valid_from: datetime
    valid_until: datetime | None = None
    version: int
    is_current: bool = True


class EntityList(BaseSchema):
    """Paginated entity list."""

    entities: list[EntityRead]
    total: int


class EntityVersionRead(BaseSchema):
    """Entity version snapshot for timeline."""

    version: int
    name: str
    entity_type: str
    description: str | None
    properties: dict[str, Any]
    valid_from: datetime
    valid_until: datetime | None
    is_current: bool


# --- Relationship ---


class RelationshipBase(BaseSchema):
    """Base relationship schema."""

    relationship_type: str = Field(
        max_length=50,
        description="works_on|leads|decided_by|mentions|uses|depends_on|contradicts|supersedes|related_to",
    )
    description: str | None = None
    properties: dict[str, Any] = Field(default_factory=dict)
    extraction_confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class RelationshipCreate(RelationshipBase):
    """Schema for creating a new relationship."""

    source_entity_id: UUID
    target_entity_id: UUID
    source_document_ids: list[str] = Field(default_factory=list)


class RelationshipRead(RelationshipBase, TimestampSchema):
    """Schema for reading a relationship."""

    id: UUID
    organization_id: UUID
    source_entity_id: UUID
    target_entity_id: UUID
    source_document_ids: list[str]
    is_current: bool = True
    valid_from: datetime
    valid_until: datetime | None = None


# --- Alias ---


class AliasCreate(BaseSchema):
    """Schema for creating an alias."""

    alias_name: str = Field(max_length=1024)
    resolution_method: str = Field(default="llm_verified", max_length=50)
    resolution_confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class AliasRead(BaseSchema):
    """Schema for reading an alias."""

    id: UUID
    canonical_entity_id: UUID
    alias_name: str
    normalized_alias: str
    resolution_method: str | None
    resolution_confidence: float
    created_at: datetime


# --- Graph / Neighbors ---


class NeighborEntity(BaseSchema):
    """Neighbor entity in graph traversal."""

    id: str
    name: str
    entity_type: str
    depth: int


class GraphEdge(BaseSchema):
    """Edge in graph visualization."""

    source: str
    target: str
    relationship_type: str
    description: str | None = None


class EntityWithNeighbors(BaseSchema):
    """Entity with its relationships and neighbors."""

    entity: EntityRead
    relationships: list[RelationshipRead]
    neighbors: list[NeighborEntity]


class SubgraphResponse(BaseSchema):
    """Graph visualization response."""

    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]


class PathResponse(BaseSchema):
    """Shortest path response."""

    path: list[str]
    depth: int


# --- Resolve / Merge ---


class ResolveRequest(BaseSchema):
    """Request to resolve two entities."""

    entity_a_id: UUID
    entity_b_id: UUID


class ResolveResponse(BaseSchema):
    """Entity resolution result."""

    are_same: bool
    confidence: float
    reason: str


class MergeRequest(BaseSchema):
    """Request to merge entities."""

    canonical_id: UUID
    alias_ids: list[UUID] = Field(default_factory=list)


class MergeResponse(BaseSchema):
    """Merge result."""

    merged_entity: EntityRead
    merged_count: int


# --- Graph / Path ---


class PathRequest(BaseSchema):
    """Shortest path request."""

    source_entity_id: UUID
    target_entity_id: UUID
    max_depth: int = Field(default=5, ge=1, le=10)


# --- NL Query ---


class GraphQueryRequest(BaseSchema):
    """Natural language graph query request."""

    query: str = Field(..., min_length=1)
    max_depth: int = Field(default=3, ge=1, le=6)


class GraphQueryResponse(BaseSchema):
    """Graph query response."""

    results: list[dict[str, Any]]
    path: list[dict[str, Any]] | None = None


class NlQueryRequest(BaseSchema):
    """Natural language graph query request (querier-based)."""

    query: str = Field(..., min_length=1)
    max_depth: int = Field(default=2, ge=1, le=6)
    max_entities: int | None = Field(default=None, ge=1, le=20)


class NlQueryResponse(BaseSchema):
    """Natural language graph query response with merged subgraph."""

    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    query_entities: list[str]


# --- Decision Graph ---


class DecisionGraphResponse(BaseSchema):
    """Decision graph response."""

    entities: list[dict[str, Any]]
    relationships: list[dict[str, Any]]


# --- Active At ---


class ActiveAtQueryParams(BaseSchema):
    """Query parameters for active-at-time."""

    at_time: datetime
