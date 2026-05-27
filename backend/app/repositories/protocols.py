"""Shared protocols for dependency injection in knowledge graph services.

Combines the resolver-side and builder-side ``EntityRepoProtocol`` definitions
into a single unified protocol so both ``EntityResolver`` and ``GraphBuilder``
accept the same interface.
"""

from __future__ import annotations

from typing import Any, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.entity import EntityAlias, GraphEntity
from app.db.models.relationship import GraphRelationship


class EntityRepoProtocol(Protocol):
    """Unified protocol for entity repository operations.

    Covers both read (resolver) and write (builder) operations so that a
    single concrete implementation (or mock) satisfies both consumers.
    """

    # ── Reads ──────────────────────────────────────────────────────────

    async def get_by_id(self, entity_id: UUID) -> GraphEntity | None:
        """Get an entity by ID."""
        ...

    async def get_by_normalized_name(
        self, org_id: UUID, normalized: str
    ) -> GraphEntity | None:
        """Look up a current entity by normalized name."""
        ...

    async def get_alias(self, org_id: UUID, normalized: str) -> EntityAlias | None:
        """Look up an alias by normalized alias string."""
        ...

    async def get_entity_by_normalized_name(
        self, db: AsyncSession, organization_id: UUID, normalized_name: str
    ) -> GraphEntity | None:
        """Look up a current entity by normalized name (with db session)."""
        ...

    async def get_all_entity_names(
        self, db: AsyncSession, organization_id: UUID
    ) -> list[tuple[str, str, UUID]]:
        """Fetch all (normalized_name, entity_type, id) for current entities."""
        ...

    # ── Writes (entity) ────────────────────────────────────────────────

    async def create_entity(
        self,
        db: AsyncSession,
        *,
        organization_id: UUID,
        entity_type: str,
        name: str,
        normalized_name: str,
        description: str | None = None,
        properties: dict[str, Any] | None = None,
        source_document_ids: list[str] | None = None,
        extraction_confidence: float = 1.0,
    ) -> GraphEntity: ...

    async def update_entity(
        self,
        db: AsyncSession,
        entity: GraphEntity,
        *,
        name: str | None = None,
        description: str | None = None,
        properties: dict[str, Any] | None = None,
        source_document_ids: list[str] | None = None,
        extraction_confidence: float | None = None,
    ) -> GraphEntity: ...

    async def version_entity(
        self,
        db: AsyncSession,
        entity_id: UUID,
        *,
        description: str | None = None,
        properties: dict[str, Any] | None = None,
        source_document_ids: list[str] | None = None,
        extraction_confidence: float | None = None,
    ) -> GraphEntity: ...

    # ── Writes (alias) ─────────────────────────────────────────────────

    async def create_alias(
        self,
        db: AsyncSession,
        *,
        organization_id: UUID,
        canonical_entity_id: UUID,
        alias_name: str,
        normalized_alias: str,
        resolution_method: str = "llm_verified",
        resolution_confidence: float = 1.0,
    ) -> EntityAlias: ...

    # ── Writes (relationship) ──────────────────────────────────────────

    async def create_relationship(
        self,
        db: AsyncSession,
        *,
        organization_id: UUID,
        source_entity_id: UUID,
        target_entity_id: UUID,
        relationship_type: str,
        description: str | None = None,
        properties: dict[str, Any] | None = None,
        source_document_ids: list[str] | None = None,
        extraction_confidence: float = 1.0,
    ) -> Any: ...

    async def update_relationship(
        self,
        db: AsyncSession,
        rel: Any,
        *,
        description: str | None = None,
        properties: dict[str, Any] | None = None,
        source_document_ids: list[str] | None = None,
    ) -> Any: ...

    async def get_relationships_for_entity(
        self,
        db: AsyncSession,
        entity_id: UUID,
        *,
        relationship_type: str | None = None,
        direction: str = "both",
        skip: int = 0,
        limit: int = 100,
    ) -> list[GraphRelationship]: ...

    # ── Graph traversal ────────────────────────────────────────────────

    async def get_entity_neighbors(
        self,
        db: AsyncSession,
        entity_id: UUID,
        organization_id: UUID,
        *,
        max_depth: int = 2,
        relationship_types: list[str] | None = None,
    ) -> list[dict[str, Any]]: ...
