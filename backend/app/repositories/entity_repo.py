"""Entity, relationship, and alias repository (PostgreSQL async).

Provides CRUD operations for knowledge graph entities with SCD Type 2 versioning,
graph relationship management, alias resolution, and recursive CTE graph traversal.
"""

import json
import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.entity import EntityAlias, GraphEntity
from app.db.models.relationship import GraphRelationship

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Entity CRUD
# ---------------------------------------------------------------------------


async def get_entity_by_id(db: AsyncSession, entity_id: UUID) -> GraphEntity | None:
    """Get an entity by ID (any version, prefers current)."""
    return await db.get(GraphEntity, entity_id)


async def get_current_entity_by_id(db: AsyncSession, entity_id: UUID) -> GraphEntity | None:
    """Get the current (latest) version of an entity."""
    result = await db.execute(
        select(GraphEntity).where(GraphEntity.id == entity_id, GraphEntity.is_current.is_(True))
    )
    return result.scalar_one_or_none()


async def get_entity_by_normalized_name(
    db: AsyncSession, organization_id: UUID, normalized_name: str
) -> GraphEntity | None:
    """Look up a current entity by its normalized name."""
    result = await db.execute(
        select(GraphEntity).where(
            GraphEntity.organization_id == organization_id,
            GraphEntity.normalized_name == normalized_name,
            GraphEntity.is_current.is_(True),
        )
    )
    return result.scalar_one_or_none()


async def search_entities(
    db: AsyncSession,
    organization_id: UUID,
    *,
    query: str | None = None,
    entity_type: str | None = None,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[GraphEntity], int]:
    """Search current entities by name, type, or both."""
    conditions = [
        GraphEntity.organization_id == organization_id,
        GraphEntity.is_current.is_(True),
    ]
    if query:
        conditions.append(GraphEntity.name.ilike(f"%{query}%"))
    if entity_type:
        conditions.append(GraphEntity.entity_type == entity_type)

    base_query = select(GraphEntity).where(*conditions)
    count_query = select(func.count()).select_from(base_query.subquery())
    total = await db.scalar(count_query) or 0

    result = await db.execute(base_query.order_by(GraphEntity.name.asc()).offset(skip).limit(limit))
    return list(result.scalars().all()), total


async def create_entity(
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
) -> GraphEntity:
    """Create a new graph entity."""
    entity = GraphEntity(
        organization_id=organization_id,
        entity_type=entity_type,
        name=name,
        normalized_name=normalized_name,
        description=description,
        properties=_serialize_json(properties or {}),
        source_document_ids=_serialize_json(source_document_ids or []),
        extraction_confidence=extraction_confidence,
        version=1,
        is_current=True,
    )
    db.add(entity)
    await db.flush()
    await db.refresh(entity)
    return entity


async def update_entity(
    db: AsyncSession,
    entity: GraphEntity,
    *,
    name: str | None = None,
    description: str | None = None,
    properties: dict[str, Any] | None = None,
    source_document_ids: list[str] | None = None,
    extraction_confidence: float | None = None,
) -> GraphEntity:
    """Update entity fields in-place (no versioning — for current-version edits)."""
    if name is not None:
        entity.name = name
        entity.normalized_name = _normalize(name)
    if description is not None:
        entity.description = description
    if properties is not None:
        current = _deserialize_json(entity.properties)
        current.update(properties)
        entity.properties = _serialize_json(current)
    if source_document_ids is not None:
        current_ids = _deserialize_json(entity.source_document_ids)
        merged = list(set(current_ids + source_document_ids))
        entity.source_document_ids = _serialize_json(merged)
    if extraction_confidence is not None:
        entity.extraction_confidence = extraction_confidence
    db.add(entity)
    await db.flush()
    await db.refresh(entity)
    return entity


async def version_entity(
    db: AsyncSession,
    entity_id: UUID,
    *,
    description: str | None = None,
    properties: dict[str, Any] | None = None,
    source_document_ids: list[str] | None = None,
    extraction_confidence: float | None = None,
) -> GraphEntity:
    """SCD Type 2 versioning: close current version, insert new version."""
    current = await get_current_entity_by_id(db, entity_id)
    if not current:
        msg = f"Entity {entity_id} not found or no current version"
        raise ValueError(msg)

    # Close current version
    current.is_current = False
    current.valid_until = datetime.now(UTC)
    db.add(current)

    # Merge source document IDs
    current_docs = _deserialize_json(current.source_document_ids) or []
    if source_document_ids:
        merged_docs = list(set(current_docs + source_document_ids))
    else:
        merged_docs = current_docs

    # Insert new version
    new_entity = GraphEntity(
        organization_id=current.organization_id,
        entity_type=current.entity_type,
        name=current.name,
        normalized_name=current.normalized_name,
        description=description if description is not None else current.description,
        properties=_serialize_json(
            {
                **(_deserialize_json(current.properties)),
                **(properties or {}),
            }
        ),
        source_document_ids=_serialize_json(merged_docs),
        extraction_confidence=extraction_confidence
        if extraction_confidence is not None
        else current.extraction_confidence,
        version=current.version + 1,
        is_current=True,
        valid_from=datetime.now(UTC),
    )
    db.add(new_entity)
    await db.flush()
    await db.refresh(new_entity)
    return new_entity


async def delete_entity(db: AsyncSession, entity_id: UUID) -> None:
    """Delete an entity (hard delete)."""
    entity = await db.get(GraphEntity, entity_id)
    if entity:
        await db.delete(entity)
        await db.flush()


async def get_entity_versions(db: AsyncSession, entity_id: UUID) -> list[GraphEntity]:
    """Get all versions of an entity, ordered by version desc."""
    result = await db.execute(
        select(GraphEntity).where(GraphEntity.id == entity_id).order_by(GraphEntity.version.desc())
    )
    return list(result.scalars().all())


async def get_entity_at_time(
    db: AsyncSession, entity_id: UUID, at_datetime: datetime
) -> GraphEntity | None:
    """Point-in-time query: get entity state as of a specific datetime."""
    result = await db.execute(
        select(GraphEntity)
        .where(
            GraphEntity.id == entity_id,
            GraphEntity.valid_from <= at_datetime,
            (GraphEntity.valid_until.is_(None)) | (GraphEntity.valid_until > at_datetime),
        )
        .order_by(GraphEntity.version.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


# ---------------------------------------------------------------------------
# Relationship CRUD
# ---------------------------------------------------------------------------


async def create_relationship(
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
) -> GraphRelationship:
    """Create a new relationship between two entities."""
    rel = GraphRelationship(
        organization_id=organization_id,
        source_entity_id=source_entity_id,
        target_entity_id=target_entity_id,
        relationship_type=relationship_type,
        description=description,
        properties=_serialize_json(properties or {}),
        source_document_ids=_serialize_json(source_document_ids or []),
        extraction_confidence=extraction_confidence,
    )
    db.add(rel)
    await db.flush()
    await db.refresh(rel)
    return rel


async def get_relationship_by_id(
    db: AsyncSession, relationship_id: UUID
) -> GraphRelationship | None:
    """Get a relationship by ID."""
    return await db.get(GraphRelationship, relationship_id)


async def get_relationships_for_entity(
    db: AsyncSession,
    entity_id: UUID,
    *,
    relationship_type: str | None = None,
    direction: str = "both",
    skip: int = 0,
    limit: int = 100,
) -> list[GraphRelationship]:
    """Get relationships for an entity, optionally filtered by type and direction.

    Direction: 'outgoing' (source), 'incoming' (target), 'both'.
    """
    if direction == "outgoing":
        conditions = [GraphRelationship.source_entity_id == entity_id]
    elif direction == "incoming":
        conditions = [GraphRelationship.target_entity_id == entity_id]
    else:
        conditions = (
            GraphRelationship.source_entity_id == entity_id,
            GraphRelationship.target_entity_id == entity_id,
        )

    query = select(GraphRelationship).where(*conditions)
    if relationship_type:
        query = query.where(GraphRelationship.relationship_type == relationship_type)
    query = query.offset(skip).limit(limit)
    result = await db.execute(query)
    return list(result.scalars().all())


async def update_relationship(
    db: AsyncSession,
    rel: GraphRelationship,
    *,
    description: str | None = None,
    properties: dict[str, Any] | None = None,
    source_document_ids: list[str] | None = None,
) -> GraphRelationship:
    """Update a relationship."""
    if description is not None:
        rel.description = description
    if properties is not None:
        current = _deserialize_json(rel.properties)
        current.update(properties)
        rel.properties = _serialize_json(current)
    if source_document_ids is not None:
        current_ids = _deserialize_json(rel.source_document_ids)
        merged = list(set(current_ids + source_document_ids))
        rel.source_document_ids = _serialize_json(merged)
    db.add(rel)
    await db.flush()
    await db.refresh(rel)
    return rel


async def list_relationships(
    db: AsyncSession,
    *,
    relationship_type: str | None = None,
    entity_id: UUID | None = None,
    skip: int = 0,
    limit: int = 100,
) -> list[GraphRelationship]:
    """List relationships, optionally filtered by type or entity."""
    conditions: list[Any] = []
    if relationship_type:
        conditions.append(GraphRelationship.relationship_type == relationship_type)
    if entity_id:
        conditions.append(
            or_(
                GraphRelationship.source_entity_id == entity_id,
                GraphRelationship.target_entity_id == entity_id,
            )
        )
    query = (
        select(GraphRelationship)
        .where(*conditions)
        .offset(skip)
        .limit(limit)
        .order_by(GraphRelationship.created_at.desc())
    )
    result = await db.execute(query)
    return list(result.scalars().all())


async def delete_relationship(db: AsyncSession, relationship_id: UUID) -> None:
    """Delete a relationship (hard delete)."""
    rel = await db.get(GraphRelationship, relationship_id)
    if rel:
        await db.delete(rel)
        await db.flush()


# ---------------------------------------------------------------------------
# Alias CRUD
# ---------------------------------------------------------------------------


async def get_alias_by_id(db: AsyncSession, alias_id: UUID) -> EntityAlias | None:
    """Get an alias by its primary key."""
    return await db.get(EntityAlias, alias_id)


async def get_alias_by_normalized(
    db: AsyncSession, organization_id: UUID, normalized_alias: str
) -> EntityAlias | None:
    """Look up an alias by normalized name."""
    result = await db.execute(
        select(EntityAlias).where(
            EntityAlias.organization_id == organization_id,
            EntityAlias.normalized_alias == normalized_alias,
        )
    )
    return result.scalar_one_or_none()


async def create_alias(
    db: AsyncSession,
    *,
    organization_id: UUID,
    canonical_entity_id: UUID,
    alias_name: str,
    normalized_alias: str,
    resolution_method: str = "llm_verified",
    resolution_confidence: float = 1.0,
) -> EntityAlias:
    """Create an alias for an entity."""
    alias = EntityAlias(
        organization_id=organization_id,
        canonical_entity_id=canonical_entity_id,
        alias_name=alias_name,
        normalized_alias=normalized_alias,
        resolution_method=resolution_method,
        resolution_confidence=resolution_confidence,
    )
    db.add(alias)
    await db.flush()
    await db.refresh(alias)
    return alias


async def get_aliases_for_entity(db: AsyncSession, entity_id: UUID) -> list[EntityAlias]:
    """Get all aliases for an entity."""
    result = await db.execute(
        select(EntityAlias).where(EntityAlias.canonical_entity_id == entity_id)
    )
    return list(result.scalars().all())


async def delete_alias(db: AsyncSession, alias_id: UUID) -> None:
    """Delete an alias."""
    alias = await db.get(EntityAlias, alias_id)
    if alias:
        await db.delete(alias)
        await db.flush()


# ---------------------------------------------------------------------------
# Graph Traversal (Recursive CTEs)
# ---------------------------------------------------------------------------


async def get_all_entity_names(
    db: AsyncSession, organization_id: UUID
) -> list[tuple[str, str, UUID]]:
    """Fetch all (normalized_name, entity_type, id) for current entities.

    Used by the resolver for fuzzy pre-filtering in Stage 1.
    """
    result = await db.execute(
        select(GraphEntity.normalized_name, GraphEntity.entity_type, GraphEntity.id).where(
            GraphEntity.organization_id == organization_id,
            GraphEntity.is_current.is_(True),
        )
    )
    rows = result.all()
    return [(row[0], row[1], row[2]) for row in rows]


async def get_entity_neighbors(
    db: AsyncSession,
    entity_id: UUID,
    organization_id: UUID,
    *,
    max_depth: int = 2,
    relationship_types: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Traverse the graph from an entity using recursive CTE.

    Returns deduplicated rows with entity + relationship info.
    """
    type_filter = ""
    params: dict[str, Any] = {
        "entity_id": entity_id,
        "org_id": organization_id,
        "max_depth": max_depth,
    }
    if relationship_types:
        placeholders = ", ".join(f":rt_{i}" for i in range(len(relationship_types)))
        type_filter = f"AND r.relationship_type IN ({placeholders})"
        for i, rt in enumerate(relationship_types):
            params[f"rt_{i}"] = rt

    query = text(f"""
        WITH RECURSIVE graph_traversal AS (
            -- Seed: start entity
            SELECT
                e.id, e.name, e.entity_type, e.normalized_name,
                CAST(NULL AS UUID) AS source_entity_id,
                CAST(NULL AS UUID) AS target_entity_id,
                CAST(NULL AS VARCHAR) AS relationship_type,
                CAST(NULL AS VARCHAR) AS rel_description,
                CAST(0 AS INTEGER) AS depth
            FROM graph_entities e
            WHERE e.id = :entity_id
              AND e.organization_id = :org_id
              AND e.is_current = TRUE

            UNION

            -- Recursive: follow relationships
            SELECT
                te.id, te.name, te.entity_type, te.normalized_name,
                r.source_entity_id,
                r.target_entity_id,
                r.relationship_type,
                r.description AS rel_description,
                gt.depth + 1 AS depth
            FROM graph_traversal gt
            JOIN graph_relationships r
                ON (r.source_entity_id = gt.id OR r.target_entity_id = gt.id)
            JOIN graph_entities te
                ON te.id = CASE WHEN r.source_entity_id = gt.id
                                THEN r.target_entity_id ELSE r.source_entity_id END
            WHERE gt.depth < :max_depth
              AND r.is_current = TRUE
              AND te.is_current = TRUE
              AND te.organization_id = :org_id
              {type_filter}
        )
        SELECT DISTINCT
            id, name, entity_type, normalized_name,
            source_entity_id, target_entity_id,
            relationship_type, rel_description, depth
        FROM graph_traversal
        WHERE depth > 0
        ORDER BY depth, name
    """)

    result = await db.execute(query, params)
    rows = result.fetchall()
    return [dict(row._mapping) for row in rows]


async def find_shortest_path(
    db: AsyncSession,
    source_id: UUID,
    target_id: UUID,
    organization_id: UUID,
    max_depth: int = 4,
) -> dict[str, Any] | None:
    """BFS shortest path between two entities via recursive CTE."""
    query = text("""
        WITH RECURSIVE path_cte AS (
            -- Seed: start from source
            SELECT
                e.id, e.name, e.entity_type,
                CAST(ARRAY[e.id] AS UUID[]) AS path_ids,
                CAST(ARRAY[e.name] AS TEXT[]) AS path_names,
                0 AS depth
            FROM graph_entities e
            WHERE e.id = :source_id
              AND e.organization_id = :org_id
              AND e.is_current = TRUE

            UNION

            SELECT
                te.id, te.name, te.entity_type,
                p.path_ids || te.id,
                p.path_names || te.name,
                p.depth + 1
            FROM path_cte p
            JOIN graph_relationships r
                ON (r.source_entity_id = p.id OR r.target_entity_id = p.id)
            JOIN graph_entities te
                ON te.id = CASE WHEN r.source_entity_id = p.id
                                THEN r.target_entity_id ELSE r.source_entity_id END
            WHERE p.depth < :max_depth
              AND te.id <> ALL(p.path_ids)
              AND te.is_current = TRUE
              AND r.is_current = TRUE
        )
        SELECT path_names, depth
        FROM path_cte
        WHERE id = :target_id
        ORDER BY depth
        LIMIT 1
    """)

    result = await db.execute(
        query,
        {
            "source_id": source_id,
            "target_id": target_id,
            "org_id": organization_id,
            "max_depth": max_depth,
        },
    )
    row = result.fetchone()
    if row:
        return {
            "path": list(row._mapping["path_names"]),
            "depth": row._mapping["depth"],
        }
    return None


async def get_entity_subgraph(
    db: AsyncSession,
    entity_id: UUID,
    organization_id: UUID,
    *,
    max_depth: int = 2,
    relationship_types: list[str] | None = None,
    relationship_type_filter: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Get full subgraph (nodes + edges) for D3/ReactFlow visualization.

    Returns (nodes, edges).
    """
    # Use relationship_types if provided, fall back to relationship_type_filter for backward compat
    types = relationship_types
    if types is None and relationship_type_filter:
        types = [relationship_type_filter]

    neighbors = await get_entity_neighbors(
        db,
        entity_id,
        organization_id,
        max_depth=max_depth,
        relationship_types=types,
    )

    nodes: dict[UUID, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    # Include the seed entity
    seed = await get_current_entity_by_id(db, entity_id)
    if seed:
        nodes[seed.id] = {
            "id": str(seed.id),
            "name": seed.name,
            "entity_type": seed.entity_type,
            "depth": 0,
        }

    for row in neighbors:
        nid = row["id"]
        if nid not in nodes:
            nodes[nid] = {
                "id": str(nid),
                "name": row["name"],
                "entity_type": row["entity_type"],
                "depth": row["depth"],
            }
        if row["source_entity_id"] and row["target_entity_id"]:
            edges.append(
                {
                    "source": str(row["source_entity_id"]),
                    "target": str(row["target_entity_id"]),
                    "relationship_type": row["relationship_type"],
                    "description": row["rel_description"],
                }
            )

    return list(nodes.values()), edges


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _normalize(name: str) -> str:
    """Normalize entity name for dedup lookup."""
    return name.lower().strip()


def _serialize_json(value: Any) -> str:
    """Serialize a Python value to JSON string for Text-column storage."""
    if isinstance(value, str):
        return value
    return json.dumps(value, default=str)


def _deserialize_json(value: Any) -> Any:
    """Deserialize a JSON string from Text-column storage to Python value."""
    if value is None:
        return {} if isinstance(value, dict) else []
    if isinstance(value, (dict, list)):
        return value  # Already deserialized by SQLModel
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return value
    return value
