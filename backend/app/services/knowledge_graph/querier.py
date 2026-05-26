"""GraphQuerier — execute graph queries against PostgreSQL via recursive CTEs.

Orchestrates :mod:`app.repositories.entity_repo` functions and formats results
into typed dict shapes suitable for API serialization.

See: docs/features/02-knowledge-graph.md Part 4
"""

from __future__ import annotations

import logging
from typing import Any, cast
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.models.entity import GraphEntity
from app.db.models.relationship import GraphRelationship
from app.repositories import entity_repo

logger = logging.getLogger(__name__)


class GraphQuerier:
    """Executes graph queries against PostgreSQL using recursive CTEs.

    Constructor accepts an async DB session; all methods are async and
    scope queries to the given organization.

    Typical usage::

        querier = GraphQuerier(db)
        result = await querier.get_entity_with_neighbors(entity_id, org_id, depth=2)
    """

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # Entity + neighborhood
    # ------------------------------------------------------------------

    async def get_entity_with_neighbors(
        self,
        entity_id: UUID,
        org_id: UUID,
        *,
        depth: int = 2,
    ) -> dict[str, Any]:
        """Get an entity with its relationship graph neighborhood.

        Returns:
            ``{"entity": {...}, "relationships": [...], "neighbors": [...]}``
            where *relationships* are full relationship objects and
            *neighbors* entries carry ``{id, name, type, relationship_type, depth}``.
        """
        entity = await entity_repo.get_current_entity_by_id(self.db, entity_id)
        if entity is None:
            raise NotFoundError(
                message="Entity not found",
                details={"entity_id": str(entity_id)},
            )

        # Traverse the graph
        traversal_rows = await entity_repo.get_entity_neighbors(
            self.db,
            entity_id,
            org_id,
            max_depth=depth,
        )

        # Build unique neighbor list (deduplicated by id, only depth > 0)
        neighbors: list[dict[str, Any]] = []
        seen_neighbors: set[UUID] = set()
        for row in traversal_rows:
            nid: UUID = row["id"]
            if nid == entity_id or nid in seen_neighbors:
                continue
            seen_neighbors.add(nid)
            neighbors.append(
                {
                    "id": str(nid),
                    "name": row["name"],
                    "type": row["entity_type"],
                    "relationship_type": row["relationship_type"],
                    "depth": row["depth"],
                }
            )

        # Get full relationship objects for the entity
        relationships = await entity_repo.get_relationships_for_entity(self.db, entity_id)

        return {
            "entity": _entity_to_dict(entity),
            "relationships": [_relationship_to_dict(r) for r in relationships],
            "neighbors": neighbors,
        }

    async def find_by_name(
        self,
        name: str,
        org_id: UUID,
    ) -> dict[str, Any] | None:
        """Find a single entity by name (ILIKE search, returns first match)."""
        entities, _ = await entity_repo.search_entities(self.db, org_id, query=name.strip(), limit=1)
        return _entity_to_dict(entities[0]) if entities else None

    # ------------------------------------------------------------------
    # Subgraph (visualization)
    # ------------------------------------------------------------------

    async def get_entity_subgraph(
        self,
        entity_id: UUID,
        org_id: UUID,
        *,
        depth: int = 2,
        relationship_types: list[str] | None = None,
    ) -> dict[str, Any]:
        """Get a full subgraph view suitable for D3 / ReactFlow visualization.

        Returns:
            ``{"nodes": [{id, name, entity_type, depth}, ...], "edges": [{source, target, relationship_type, description}, ...]}``
        """
        nodes, edges = await entity_repo.get_entity_subgraph(
            self.db,
            entity_id,
            org_id,
            max_depth=depth,
            relationship_types=relationship_types,
        )
        return {"nodes": nodes, "edges": edges}

    # ------------------------------------------------------------------
    # Path finding
    # ------------------------------------------------------------------

    async def find_path(
        self,
        source_id: UUID,
        target_id: UUID,
        org_id: UUID,
        *,
        max_depth: int = 4,
    ) -> dict[str, Any] | None:
        """Find the shortest path between two entities via BFS recursive CTE.

        Returns:
            ``{"path": [name1, name2, ...], "depth": int}`` or ``None``
            if no path exists within *max_depth*.
        """
        return cast(
            "dict[str, Any] | None",
            await entity_repo.find_shortest_path(
                self.db,
                source_id,
                target_id,
                org_id,
                max_depth=max_depth,
            ),
        )

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------

    async def search_by_query(
        self,
        query: str,
        org_id: UUID,
        *,
        entity_types: list[str] | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Search current entities by name (ILIKE) with optional type filter.

        Returns a list of entity dicts suitable for frontend rendering.
        """
        entities, _ = await entity_repo.search_entities(
            self.db,
            org_id,
            query=query,
            limit=limit,
        )

        results: list[dict[str, Any]] = []
        for entity in entities:
            if entity_types and entity.entity_type not in entity_types:
                continue
            if len(results) >= limit:
                break
            results.append(_entity_to_dict(entity))
        return results

    # ------------------------------------------------------------------
    # Decision graph
    # ------------------------------------------------------------------

    async def get_decision_graph(
        self,
        topic: str,
        org_id: UUID,
    ) -> dict[str, Any]:
        """Find decision-related entities and relationships for a given topic.

        Uses a recursive CTE that starts from entities whose name matches
        *topic* (ILIKE) and traverses relationships to find connected
        decision-type entities.

        Returns:
            ``{"entities": [...], "relationships": [...]}`` with all
            decision-related entities and their connecting relationships
            in the topic's graph neighborhood.
        """
        query = text("""
            WITH RECURSIVE topic_graph AS (
                -- Seed: find entities matching the topic
                SELECT
                    ge.id,
                    ge.name,
                    ge.entity_type,
                    ge.description,
                    ge.properties,
                    ge.normalized_name,
                    ge.extraction_confidence,
                    1 AS depth
                FROM graph_entities ge
                WHERE ge.organization_id = :org_id
                  AND ge.name ILIKE :pattern
                  AND ge.is_current = TRUE

                UNION

                -- Recursive: follow relationships in both directions
                SELECT
                    te.id,
                    te.name,
                    te.entity_type,
                    te.description,
                    te.properties,
                    te.normalized_name,
                    te.extraction_confidence,
                    tg.depth + 1
                FROM topic_graph tg
                JOIN graph_relationships r
                    ON r.source_entity_id = tg.id OR r.target_entity_id = tg.id
                JOIN graph_entities te
                    ON te.id = CASE
                        WHEN r.source_entity_id = tg.id THEN r.target_entity_id
                        ELSE r.source_entity_id
                    END
                WHERE tg.depth < 3
                  AND te.id != tg.id
                  AND te.is_current = TRUE
                  AND r.is_current = TRUE
            )
            SELECT DISTINCT
                tg.id,
                tg.name,
                tg.entity_type,
                tg.description,
                tg.properties,
                tg.normalized_name,
                tg.extraction_confidence,
                tg.depth
            FROM topic_graph tg
            WHERE tg.entity_type = 'decision'
            ORDER BY tg.depth, tg.name
        """)

        result = await self.db.execute(
            query,
            {"org_id": org_id, "pattern": f"%{topic}%"},
        )
        rows = result.fetchall()

        decision_entities: list[dict[str, Any]] = []
        decision_ids: set[UUID] = set()
        for row in rows:
            rid: UUID = row._mapping["id"]
            decision_ids.add(rid)
            decision_entities.append(
                {
                    "id": str(rid),
                    "name": row._mapping["name"],
                    "entity_type": row._mapping["entity_type"],
                    "description": row._mapping["description"],
                    "properties": row._mapping["properties"],
                    "normalized_name": row._mapping["normalized_name"],
                    "extraction_confidence": row._mapping["extraction_confidence"],
                    "depth": row._mapping["depth"],
                }
            )

        # Collect relationships that connect decision entities to each other
        # or to the topic-matched entities
        relationships: list[dict[str, Any]] = []
        seen_rel_ids: set[UUID] = set()
        for did in decision_ids:
            rels = await entity_repo.get_relationships_for_entity(self.db, did)
            for rel in rels:
                if rel.id in seen_rel_ids:
                    continue
                seen_rel_ids.add(rel.id)
                relationships.append(_relationship_to_dict(rel))

        return {"entities": decision_entities, "relationships": relationships}

    # ------------------------------------------------------------------
    # Timeline (SCD Type 2 version history)
    # ------------------------------------------------------------------

    async def get_entity_timeline(
        self,
        entity_id: UUID,
        org_id: UUID,
    ) -> list[dict[str, Any]]:
        """Get the temporal version history of an entity (SCD Type 2).

        Returns all versions ordered by version descending (newest first).
        Each entry includes ``valid_from``, ``valid_until``, ``version``,
        and ``is_current``.
        """
        versions = await entity_repo.get_entity_versions(self.db, entity_id)
        if not versions:
            raise NotFoundError(
                message="Entity not found",
                details={"entity_id": str(entity_id)},
            )

        return [
            {
                "id": str(v.id),
                "version": v.version,
                "name": v.name,
                "entity_type": v.entity_type,
                "description": v.description,
                "properties": v.properties,
                "extraction_confidence": v.extraction_confidence,
                "is_current": v.is_current,
                "valid_from": v.valid_from.isoformat() if v.valid_from else None,
                "valid_until": v.valid_until.isoformat() if v.valid_until else None,
            }
            for v in versions
        ]


# ---------------------------------------------------------------------------
# Serialization helpers
# ---------------------------------------------------------------------------


def _entity_to_dict(entity: GraphEntity) -> dict[str, Any]:
    """Convert a GraphEntity ORM instance to a JSON-safe dict."""
    return {
        "id": str(entity.id),
        "name": entity.name,
        "entity_type": entity.entity_type,
        "description": entity.description,
        "normalized_name": entity.normalized_name,
        "properties": entity.properties,
        "source_document_ids": entity.source_document_ids,
        "extraction_confidence": entity.extraction_confidence,
        "version": entity.version,
        "is_current": entity.is_current,
        "valid_from": entity.valid_from.isoformat() if entity.valid_from else None,
        "valid_until": entity.valid_until.isoformat() if entity.valid_until else None,
        "created_at": entity.created_at.isoformat() if entity.created_at else None,
        "updated_at": entity.updated_at.isoformat() if entity.updated_at else None,
    }


def _relationship_to_dict(rel: GraphRelationship) -> dict[str, Any]:
    """Convert a GraphRelationship ORM instance to a JSON-safe dict."""
    return {
        "id": str(rel.id),
        "source_entity_id": str(rel.source_entity_id),
        "target_entity_id": str(rel.target_entity_id),
        "relationship_type": rel.relationship_type,
        "description": rel.description,
        "properties": rel.properties,
        "source_document_ids": rel.source_document_ids,
        "extraction_confidence": rel.extraction_confidence,
        "is_current": rel.is_current,
        "created_at": rel.created_at.isoformat() if rel.created_at else None,
    }
