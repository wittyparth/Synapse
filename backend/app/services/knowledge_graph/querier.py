"""GraphQuerier — execute graph queries against PostgreSQL via recursive CTEs.

Orchestrates :mod:`app.repositories.entity_repo` functions and formats results
into typed dict shapes suitable for API serialization.

See: docs/features/02-knowledge-graph.md Part 4
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.core.metrics import (
    kg_querier_cache_hit_total,
    kg_querier_cache_miss_total,
    kg_querier_duration_seconds,
    kg_querier_queries_total,
)
from app.db.models.entity import GraphEntity
from app.db.models.relationship import GraphRelationship
from app.repositories import entity_repo
from app.services.knowledge_graph.cache import GraphQueryCache

logger = logging.getLogger(__name__)


class GraphQuerier:
    """Executes graph queries against PostgreSQL using recursive CTEs.

    Constructor accepts an async DB session; all methods are async and
    scope queries to the given organization.

    Typical usage::

        querier = GraphQuerier(db)
        result = await querier.get_entity_with_neighbors(entity_id, org_id, depth=2)
    """

    def __init__(
        self,
        db: AsyncSession,
        qdrant_client: Any = None,
        embedder: Any = None,
        cache: GraphQueryCache | None = None,
    ) -> None:
        self.db = db
        self.qdrant_client = qdrant_client
        self.embedder = embedder
        self.cache = cache

    # ------------------------------------------------------------------
    # Metrics helper
    # ------------------------------------------------------------------

    async def _record_query(
        self,
        query_type: str,
        coro: Any,
    ) -> Any:
        """Execute *coro*, record timing + success/failure in Prometheus."""
        start = time.monotonic()
        try:
            result = await coro
            kg_querier_queries_total.labels(query_type=query_type, status="success").inc()
            return result
        except BaseException:
            kg_querier_queries_total.labels(query_type=query_type, status="failure").inc()
            raise
        finally:
            kg_querier_duration_seconds.labels(query_type=query_type).observe(
                time.monotonic() - start,
            )

    # ------------------------------------------------------------------
    # Entity + neighborhood
    # ------------------------------------------------------------------

    async def get_entity_with_neighbors(
        self,
        entity_id: UUID,
        org_id: UUID,
        *,
        depth: int = 2,
        limit: int = 0,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Get an entity with its relationship graph neighborhood."""
        cache = self.cache

        # Check cache
        if cache:
            cached = await cache.get_entity(org_id, entity_id)
            if cached is not None:
                kg_querier_cache_hit_total.labels(cache_type="entity").inc()
                return cached  # type: ignore[return-value]
            kg_querier_cache_miss_total.labels(cache_type="entity").inc()

        async def _fetch() -> dict[str, Any]:
            entity = await entity_repo.get_current_entity_by_id(self.db, entity_id)
            if entity is None:
                raise NotFoundError(
                    message="Entity not found",
                    details={"entity_id": str(entity_id)},
                )

            max_limit = settings.KG_QUERIER_MAX_LIMIT
            actual_limit = limit if limit > 0 else settings.KG_QUERIER_DEFAULT_LIMIT
            actual_limit = min(actual_limit, max_limit)

            traversal_rows = await entity_repo.get_entity_neighbors(
                self.db, entity_id, org_id, max_depth=depth,
            )

            neighbors: list[dict[str, Any]] = []
            seen_neighbors: set[UUID] = set()
            for row in traversal_rows:
                nid: UUID = row["id"]
                if nid == entity_id or nid in seen_neighbors:
                    continue
                seen_neighbors.add(nid)
                neighbors.append({
                    "id": str(nid),
                    "name": row["name"],
                    "type": row["entity_type"],
                    "relationship_type": row["relationship_type"],
                    "depth": row["depth"],
                })

            if offset > 0:
                neighbors = neighbors[offset:]
            if actual_limit > 0:
                neighbors = neighbors[:actual_limit]

            relationships = await entity_repo.get_relationships_for_entity(self.db, entity_id)

            return {
                "entity": _entity_to_dict(entity),
                "relationships": [_relationship_to_dict(r) for r in relationships],
                "neighbors": neighbors,
                "total_neighbors": len(seen_neighbors),
            }

        result = await self._record_query("entity_detail", _fetch())

        # Populate cache
        if cache:
            await cache.set_entity(org_id, entity_id, result)  # type: ignore[arg-type]

        return result

    async def find_by_name(
        self,
        name: str,
        org_id: UUID,
    ) -> dict[str, Any] | None:
        """Find a single entity by name (ILIKE search, returns first match)."""
        cache = self.cache

        async def _fetch() -> dict[str, Any] | None:
            entities, _ = await entity_repo.search_entities(self.db, org_id, query=name.strip(), limit=1)
            if entities:
                return _entity_to_dict(entities[0])

            # Stage 2: Fall back to vector similarity search in Qdrant
            if self.qdrant_client and self.embedder:
                try:
                    query_vector = self.embedder.embed_query(name.strip())
                    collection_name = f"org_{org_id}_entities"
                    results = await self.qdrant_client.search(
                        collection_name=collection_name,
                        query_vector=query_vector,
                        limit=3,
                    )
                    for hit in results:
                        ent_id_str = hit.payload.get("id") or hit.payload.get("entity_id")
                        if ent_id_str:
                            ent_id = UUID(ent_id_str)
                            entity = await entity_repo.get_current_entity_by_id(self.db, ent_id)
                            if entity:
                                return _entity_to_dict(entity)
                except Exception as e:
                    logger.warning("Qdrant vector search failed in find_by_name: %s", e)

            return None

        result = await self._record_query("find_by_name", _fetch())

        # Cache result if found
        if cache and result is not None:
            ent_id = UUID(result["id"])
            await cache.set_entity(org_id, ent_id, result)  # type: ignore[arg-type]

        return result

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
        """Get a full subgraph view suitable for D3 / ReactFlow visualization."""
        cache = self.cache

        # Check cache
        if cache:
            cached = await cache.get_subgraph(org_id, entity_id, depth)
            if cached is not None:
                kg_querier_cache_hit_total.labels(cache_type="subgraph").inc()
                return cached
            kg_querier_cache_miss_total.labels(cache_type="subgraph").inc()

        async def _fetch() -> dict[str, Any]:
            nodes, edges = await entity_repo.get_entity_subgraph(
                self.db, entity_id, org_id, max_depth=depth, relationship_types=relationship_types,
            )
            return {"nodes": nodes, "edges": edges}

        result = await self._record_query("subgraph", _fetch())

        # Populate cache
        if cache:
            await cache.set_subgraph(org_id, entity_id, depth, result)

        return result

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
        """Find the shortest path between two entities via BFS recursive CTE."""
        async def _fetch() -> dict[str, Any] | None:
            return cast(
                "dict[str, Any] | None",
                await entity_repo.find_shortest_path(
                    self.db, source_id, target_id, org_id, max_depth=max_depth,
                ),
            )
        return await self._record_query("path", _fetch())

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
        """Search entities by query string with a true hybrid retrieval (Keyword + Vector) fused via RRF."""
        from sqlalchemy import select
        from app.db.models.entity import GraphEntity

        async def _fetch() -> list[dict[str, Any]]:
            # 1. Run Keyword Search
            conditions = [
                GraphEntity.organization_id == org_id,
                GraphEntity.is_current.is_(True),
            ]
            if query:
                conditions.append(GraphEntity.name.ilike(f"%{query.strip()}%"))
            if entity_types:
                conditions.append(GraphEntity.entity_type.in_(entity_types))

            stmt = select(GraphEntity).where(*conditions).order_by(GraphEntity.name.asc()).limit(limit * 2)
            res = await self.db.execute(stmt)
            keyword_entities = list(res.scalars().all())

            # 2. Run Vector Search (if client/embedder are available)
            vector_entities: list[GraphEntity] = []
            if self.qdrant_client and self.embedder and query:
                try:
                    # Handle embedder interface variations
                    if hasattr(self.embedder, "embed_query"):
                        query_vector = await self.embedder.embed_query(query.strip())
                    elif hasattr(self.embedder, "embed"):
                        query_vector = await self.embedder.embed(query.strip())
                    else:
                        query_vector = None

                    if query_vector is not None:
                        collection_name = f"org_{org_id}_entities"
                        results = await self.qdrant_client.search(
                            collection_name=collection_name,
                            query_vector=query_vector,
                            limit=limit * 2,
                        )
                        ent_ids = []
                        for hit in results:
                            ent_id_str = hit.payload.get("id") or hit.payload.get("entity_id")
                            if ent_id_str:
                                ent_ids.append(UUID(ent_id_str))

                        if ent_ids:
                            stmt = select(GraphEntity).where(
                                GraphEntity.id.in_(ent_ids),
                                GraphEntity.organization_id == org_id,
                                GraphEntity.is_current.is_(True)
                            )
                            if entity_types:
                                stmt = stmt.where(GraphEntity.entity_type.in_(entity_types))
                            res = await self.db.execute(stmt)
                            # Order them according to the rank in ent_ids
                            fetched = {e.id: e for e in res.scalars().all()}
                            vector_entities = [fetched[eid] for eid in ent_ids if eid in fetched]
                except Exception as e:
                    logger.warning("Qdrant vector search failed in search_by_query: %s", e)

            # 3. Reciprocal Rank Fusion (RRF)
            # RRF Score = sum( 1 / (60 + rank) )
            rrf_scores: dict[UUID, float] = {}
            entities_map: dict[UUID, GraphEntity] = {}

            # Process keyword ranks
            for rank, ent in enumerate(keyword_entities, start=1):
                rrf_scores[ent.id] = rrf_scores.get(ent.id, 0.0) + (1.0 / (60.0 + rank))
                entities_map[ent.id] = ent

            # Process vector ranks
            for rank, ent in enumerate(vector_entities, start=1):
                rrf_scores[ent.id] = rrf_scores.get(ent.id, 0.0) + (1.0 / (60.0 + rank))
                entities_map[ent.id] = ent

            # Sort by descending RRF score
            sorted_ids = sorted(rrf_scores.keys(), key=lambda eid: rrf_scores[eid], reverse=True)
            merged_entities = [entities_map[eid] for eid in sorted_ids[:limit]]
            return [_entity_to_dict(e) for e in merged_entities]

        return await self._record_query("search", _fetch())

    # ------------------------------------------------------------------
    # Decision graph
    # ------------------------------------------------------------------

    async def get_decision_graph(
        self,
        topic: str,
        org_id: UUID,
        *,
        max_depth: int | None = None,
    ) -> dict[str, Any]:
        """Find decision-related entities and relationships for a given topic."""
        depth = max_depth or settings.KG_QUERIER_DECISION_MAX_DEPTH

        async def _fetch() -> dict[str, Any]:
            query = text("""
                WITH RECURSIVE decision_graph AS (
                    SELECT
                        ge.id, ge.name, ge.entity_type,
                        ge.description, ge.properties,
                        ge.normalized_name, ge.extraction_confidence,
                        1 AS depth
                    FROM graph_entities ge
                    WHERE ge.organization_id = :org_id
                      AND ge.is_current = TRUE
                      AND ge.entity_type = 'decision'
                      AND ge.name ILIKE :pattern

                    UNION

                    SELECT
                        te.id, te.name, te.entity_type,
                        te.description, te.properties,
                        te.normalized_name, te.extraction_confidence,
                        dg.depth + 1
                    FROM decision_graph dg
                    JOIN graph_relationships r
                        ON (r.source_entity_id = dg.id OR r.target_entity_id = dg.id)
                       AND r.is_current = TRUE
                    JOIN graph_entities te
                        ON te.id = CASE
                            WHEN r.source_entity_id = dg.id THEN r.target_entity_id
                            ELSE r.source_entity_id
                        END
                       AND te.is_current = TRUE
                       AND te.organization_id = :org_id
                       AND te.entity_type = 'decision'
                    WHERE dg.depth < :max_depth
                      AND te.id != dg.id
                )
                SELECT DISTINCT
                    id, name, entity_type,
                    description, properties,
                    normalized_name, extraction_confidence, depth
                FROM decision_graph
                ORDER BY depth, name
            """)
            result = await self.db.execute(
                query,
                {"org_id": org_id, "pattern": f"%{topic}%", "max_depth": depth},
            )
            rows = result.fetchall()

            decision_entities: list[dict[str, Any]] = []
            decision_ids: set[UUID] = set()
            for row in rows:
                rid: UUID = row._mapping["id"]
                decision_ids.add(rid)
                decision_entities.append({
                    "id": str(rid),
                    "name": row._mapping["name"],
                    "entity_type": row._mapping["entity_type"],
                    "description": row._mapping["description"],
                    "properties": row._mapping["properties"],
                    "normalized_name": row._mapping["normalized_name"],
                    "extraction_confidence": row._mapping["extraction_confidence"],
                    "depth": row._mapping["depth"],
                })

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

        return await self._record_query("decision_graph", _fetch())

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

    async def natural_language_query(
        self,
        query: str,
        org_id: UUID,
        *,
        depth: int = 2,
        max_entities: int | None = None,
    ) -> dict[str, Any]:
        """Extract entity mentions from query via DB ILIKE and return merged subgraph."""
        from sqlalchemy import or_, select
        from app.db.models.entity import GraphEntity

        async def _fetch() -> dict[str, Any]:
            # 1. Extract candidate words from query (skip short words)
            words = {w.lower() for w in query.split() if len(w) > 2}
            if not words:
                return {"nodes": [], "edges": [], "query_entities": []}

            max_ents = max_entities or settings.KG_QUERIER_NL_MAX_ENTITIES  # type: ignore[assignment]

            # 2. Find matching entities via DB ILIKE
            name_conditions = [GraphEntity.name.ilike(f"%{w}%") for w in words]
            stmt = (
                select(GraphEntity)
                .where(
                    GraphEntity.organization_id == org_id,
                    GraphEntity.is_current == True,
                    or_(*name_conditions),
                )
                .limit(max_ents)
            )
            res = await self.db.execute(stmt)
            matched_entities = res.scalars().all()

            if not matched_entities:
                return {"nodes": [], "edges": [], "query_entities": []}

            # 3. Get subgraph for each matched entity in parallel
            subgraphs = await asyncio.gather(
                *[
                    self.get_entity_subgraph(ent.id, org_id, depth=depth)
                    for ent in matched_entities
                ],
                return_exceptions=True,
            )

            # 4. Merge subgraphs, collecting names + handling exceptions
            query_entities_names: list[str] = []
            valid_subgraphs: list[dict[str, Any]] = []
            for ent, sg in zip(matched_entities, subgraphs):
                if isinstance(sg, BaseException):
                    logger.warning(
                        "Failed to get subgraph for entity %s during NL query: %s",
                        ent.name, sg,
                    )
                    continue
                query_entities_names.append(ent.name)
                valid_subgraphs.append(sg)  # type: ignore[arg-type]

            merged = self._merge_subgraphs(valid_subgraphs)
            merged["query_entities"] = query_entities_names
            return merged

        return await self._record_query("nl_query", _fetch())

    def _merge_subgraphs(
        self,
        subgraphs: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Merge multiple subgraph dicts into one, deduplicating nodes and edges."""
        nodes_map: dict[str, Any] = {}
        edges_map: dict[str, Any] = {}
        for sg in subgraphs:
            for node in sg.get("nodes", []):
                node_id = node.get("id") or node.get("name", "")
                nodes_map[node_id] = node
            for edge in sg.get("edges", []):
                edge_key = f"{edge.get('source', '')}->{edge.get('target', '')}"
                edges_map[edge_key] = edge
        return {
            "nodes": list(nodes_map.values()),
            "edges": list(edges_map.values()),
        }

    async def get_entities_active_at(
        self,
        org_id: UUID,
        at_time: datetime,
        db: AsyncSession | None = None,
    ) -> list[dict[str, Any]]:
        """Query entities that were active/valid at a specific point in time."""
        from sqlalchemy import select, or_
        from app.db.models.entity import GraphEntity

        async def _fetch() -> list[dict[str, Any]]:
            session = self.db

            stmt = select(GraphEntity).where(
                GraphEntity.organization_id == org_id,
                GraphEntity.valid_from <= at_time,
                or_(
                    GraphEntity.valid_until.is_(None),
                    GraphEntity.valid_until > at_time
                )
            ).order_by(GraphEntity.name.asc())

            res = await session.execute(stmt)
            entities = res.scalars().all()
            return [_entity_to_dict(e) for e in entities]

        return await self._record_query("active_at", _fetch())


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
