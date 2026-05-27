"""Knowledge graph entity + graph API routes."""

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, DBSession, OrgID
from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.permissions import require_permission
from app.repositories import entity_repo as repo
from app.schemas.knowledge_graph import (
    AliasCreate,
    AliasRead,
    EntityCreate,
    EntityRead,
    EntityUpdate,
    EntityVersionRead,
    EntityWithNeighbors,
    GraphQueryRequest,
    GraphQueryResponse,
    MergeRequest,
    MergeResponse,
    NeighborEntity,
    RelationshipCreate,
    RelationshipRead,
    ResolveRequest,
    ResolveResponse,
    SubgraphResponse,
)

router = APIRouter()


# ---------------------------------------------------------------------------
# Entity CRUD
# ---------------------------------------------------------------------------


@router.get("/entities", response_model=list[EntityRead])
async def list_entities(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
    entity_type: str | None = Query(None, max_length=50),
    q: str | None = Query(None, max_length=256, description="Search query"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """Search and list entities."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "read")
    entities, total = await repo.search_entities(
        db,
        organization_id,
        query=q,
        entity_type=entity_type,
        skip=skip,
        limit=limit,
    )
    return entities


@router.get("/entities/active-at", response_model=list[EntityRead])
async def get_entities_active_at(
    db: DBSession,
    user: CurrentUser,
    at_time: datetime = Query(..., description="point in time (ISO 8601)"),
    organization_id: OrgID = None,
) -> Any:
    """Get entities that were active/valid at a specific point in time."""
    from app.services.knowledge_graph.querier import GraphQuerier

    await require_permission(db, user.id, organization_id, "knowledge_graph", "read")
    qr = GraphQuerier(db)
    return await qr.get_entities_active_at(organization_id, at_time)


@router.get("/entities/{entity_id}", response_model=EntityWithNeighbors)
async def get_entity(
    db: DBSession,
    user: CurrentUser,
    entity_id: UUID,
    organization_id: OrgID = None,
    depth: int = Query(2, ge=0, le=5),
) -> Any:
    """Get an entity with its relationships and neighbors."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "read")
    entity = await repo.get_current_entity_by_id(db, entity_id)
    if not entity:
        raise NotFoundError(f"Entity {entity_id} not found")
    if entity.organization_id != organization_id:
        raise AuthorizationError("Entity belongs to a different organization")

    relationships = await repo.get_relationships_for_entity(db, entity_id)
    neighbors_raw = await repo.get_entity_neighbors(db, entity_id, organization_id, max_depth=depth)

    neighbors = [
        NeighborEntity(
            id=str(n["id"]),
            name=n["name"],
            entity_type=n["entity_type"],
            depth=n["depth"],
        )
        for n in neighbors_raw
    ]

    return {
        "entity": entity,
        "relationships": relationships,
        "neighbors": neighbors,
    }


@router.get("/entities/{entity_id}/graph", response_model=SubgraphResponse)
async def get_entity_graph(
    db: DBSession,
    user: CurrentUser,
    entity_id: UUID,
    organization_id: OrgID = None,
    depth: int = Query(2, ge=0, le=5),
    relationship_types: str | None = Query(None, description="Comma-separated relationship types"),
) -> Any:
    """Get subgraph for visualization (D3/ReactFlow format)."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "read")
    entity = await repo.get_current_entity_by_id(db, entity_id)
    if not entity:
        raise NotFoundError(f"Entity {entity_id} not found")
    if entity.organization_id != organization_id:
        raise AuthorizationError("Entity belongs to a different organization")

    types = relationship_types.split(",") if relationship_types else None
    nodes, edges = await repo.get_entity_subgraph(
        db,
        entity_id,
        organization_id,
        max_depth=depth,
        relationship_types=types,
    )
    return {"nodes": nodes, "edges": edges}


@router.get("/entities/{entity_id}/versions", response_model=list[EntityVersionRead])
async def get_entity_versions(
    db: DBSession,
    user: CurrentUser,
    entity_id: UUID,
    organization_id: OrgID = None,
) -> Any:
    """Get all versions of an entity (timeline)."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "read")
    entity = await repo.get_current_entity_by_id(db, entity_id)
    if not entity:
        raise NotFoundError(f"Entity {entity_id} not found")
    if entity.organization_id != organization_id:
        raise AuthorizationError("Entity belongs to a different organization")

    versions = await repo.get_entity_versions(db, entity_id)
    return versions


@router.get("/entities/{entity_id}/aliases", response_model=list[AliasRead])
async def get_entity_aliases(
    db: DBSession,
    user: CurrentUser,
    entity_id: UUID,
    organization_id: OrgID = None,
) -> Any:
    """Get all aliases for an entity."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "read")
    entity = await repo.get_current_entity_by_id(db, entity_id)
    if not entity:
        raise NotFoundError(f"Entity {entity_id} not found")
    if entity.organization_id != organization_id:
        raise AuthorizationError("Entity belongs to a different organization")

    return await repo.get_aliases_for_entity(db, entity_id)


@router.post("/entities", response_model=EntityRead, status_code=201)
async def create_entity(
    db: DBSession,
    user: CurrentUser,
    body: EntityCreate,
    organization_id: OrgID = None,
) -> Any:
    """Create a new entity."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "create")
    import re

    normalized = re.sub(r"\s+", " ", body.name.lower().strip())
    entity = await repo.create_entity(
        db,
        organization_id=organization_id,
        entity_type=body.entity_type,
        name=body.name,
        normalized_name=normalized,
        description=body.description,
        properties=body.properties,
        source_document_ids=body.source_document_ids,
        extraction_confidence=body.extraction_confidence,
    )
    return entity


@router.patch("/entities/{entity_id}", response_model=EntityRead)
async def update_entity(
    db: DBSession,
    user: CurrentUser,
    entity_id: UUID,
    body: EntityUpdate,
    organization_id: OrgID = None,
) -> Any:
    """Update an entity."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "update")
    entity = await repo.get_current_entity_by_id(db, entity_id)
    if not entity:
        raise NotFoundError(f"Entity {entity_id} not found")
    if entity.organization_id != organization_id:
        raise AuthorizationError("Entity belongs to a different organization")

    return await repo.update_entity(
        db,
        entity,
        name=body.name,
        description=body.description,
        properties=body.properties,
        source_document_ids=body.source_document_ids,
        extraction_confidence=body.extraction_confidence,
    )


@router.delete("/entities/{entity_id}", status_code=204)
async def delete_entity(
    db: DBSession,
    user: CurrentUser,
    entity_id: UUID,
    organization_id: OrgID = None,
) -> None:
    """Delete an entity."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "update")
    entity = await repo.get_current_entity_by_id(db, entity_id)
    if not entity:
        raise NotFoundError(f"Entity {entity_id} not found")
    if entity.organization_id != organization_id:
        raise AuthorizationError("Entity belongs to a different organization")

    await repo.delete_entity(db, entity_id)


# ---------------------------------------------------------------------------
# Relationships
# ---------------------------------------------------------------------------


@router.get("/entities/{entity_id}/relationships", response_model=list[RelationshipRead])
async def get_entity_relationships(
    db: DBSession,
    user: CurrentUser,
    entity_id: UUID,
    organization_id: OrgID = None,
    relationship_type: str | None = Query(None, max_length=50),
    direction: str = Query("both", pattern="^(outgoing|incoming|both)$"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """Get all relationships for a specific entity."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "read")
    entity = await repo.get_current_entity_by_id(db, entity_id)
    if not entity:
        raise NotFoundError(f"Entity {entity_id} not found")
    if entity.organization_id != organization_id:
        raise AuthorizationError("Entity belongs to a different organization")

    return await repo.get_relationships_for_entity(
        db,
        entity_id,
        relationship_type=relationship_type,
        direction=direction,
        skip=skip,
        limit=limit,
    )


@router.get("/relationships", response_model=list[RelationshipRead])
async def list_relationships(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
    relationship_type: str | None = Query(None, max_length=50),
    entity_id: UUID | None = Query(None, description="Filter by entity (source or target)"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """List relationships for this organization."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "read")
    return await repo.list_relationships(
        db,
        relationship_type=relationship_type,
        entity_id=entity_id,
        skip=skip,
        limit=limit,
    )


@router.get("/relationships/{relationship_id}", response_model=RelationshipRead)
async def get_relationship(
    db: DBSession,
    user: CurrentUser,
    relationship_id: UUID,
    organization_id: OrgID = None,
) -> Any:
    """Get a relationship by ID."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "read")
    rel = await repo.get_relationship_by_id(db, relationship_id)
    if not rel:
        raise NotFoundError(f"Relationship {relationship_id} not found")
    if rel.organization_id != organization_id:
        raise AuthorizationError("Relationship belongs to a different organization")
    return rel


@router.post("/relationships", response_model=RelationshipRead, status_code=201)
async def create_relationship(
    db: DBSession,
    user: CurrentUser,
    body: RelationshipCreate,
    organization_id: OrgID = None,
) -> Any:
    """Create a new relationship."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "create")
    # Verify source and target entities exist
    source = await repo.get_current_entity_by_id(db, body.source_entity_id)
    if not source or source.organization_id != organization_id:
        raise NotFoundError(f"Source entity {body.source_entity_id} not found")
    target = await repo.get_current_entity_by_id(db, body.target_entity_id)
    if not target or target.organization_id != organization_id:
        raise NotFoundError(f"Target entity {body.target_entity_id} not found")

    rel = await repo.create_relationship(
        db,
        organization_id=organization_id,
        source_entity_id=body.source_entity_id,
        target_entity_id=body.target_entity_id,
        relationship_type=body.relationship_type,
        description=body.description,
        properties=body.properties,
        source_document_ids=body.source_document_ids,
        extraction_confidence=body.extraction_confidence,
    )
    return rel


@router.delete("/relationships/{relationship_id}", status_code=204)
async def delete_relationship(
    db: DBSession,
    user: CurrentUser,
    relationship_id: UUID,
    organization_id: OrgID = None,
) -> None:
    """Delete a relationship."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "update")
    rel = await repo.get_relationship_by_id(db, relationship_id)
    if not rel:
        raise NotFoundError(f"Relationship {relationship_id} not found")
    if rel.organization_id != organization_id:
        raise AuthorizationError("Relationship belongs to a different organization")
    await repo.delete_relationship(db, relationship_id)


# ---------------------------------------------------------------------------
# Aliases
# ---------------------------------------------------------------------------


@router.post("/entities/{entity_id}/aliases", response_model=AliasRead, status_code=201)
async def create_alias(
    db: DBSession,
    user: CurrentUser,
    entity_id: UUID,
    body: AliasCreate,
    organization_id: OrgID = None,
) -> Any:
    """Create an alias for an entity."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "update")
    entity = await repo.get_current_entity_by_id(db, entity_id)
    if not entity:
        raise NotFoundError(f"Entity {entity_id} not found")
    if entity.organization_id != organization_id:
        raise AuthorizationError("Entity belongs to a different organization")

    import re

    normalized = re.sub(r"\s+", " ", body.alias_name.lower().strip())
    alias = await repo.create_alias(
        db,
        organization_id=organization_id,
        canonical_entity_id=entity_id,
        alias_name=body.alias_name,
        normalized_alias=normalized,
        resolution_method=body.resolution_method,
        resolution_confidence=body.resolution_confidence,
    )
    return alias


@router.delete("/aliases/{alias_id}", status_code=204)
async def delete_alias(
    db: DBSession,
    user: CurrentUser,
    alias_id: UUID,
    organization_id: OrgID = None,
) -> None:
    """Delete an alias."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "update")
    alias = await repo.get_alias_by_id(db, alias_id)
    if not alias:
        raise NotFoundError(f"Alias {alias_id} not found")
    await repo.delete_alias(db, alias_id)


# ---------------------------------------------------------------------------
# Resolve & Merge
# ---------------------------------------------------------------------------


@router.post("/entities/resolve", response_model=ResolveResponse)
async def resolve_entities(
    db: DBSession,
    user: CurrentUser,
    body: ResolveRequest,
    organization_id: OrgID = None,
) -> Any:
    """Check if two entities refer to the same real-world entity."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "read")
    entity_a = await repo.get_current_entity_by_id(db, body.entity_a_id)
    entity_b = await repo.get_current_entity_by_id(db, body.entity_b_id)
    if not entity_a or not entity_b:
        raise NotFoundError("One or both entities not found")

    # Simple resolve: check normalized names and alias table
    if entity_a.normalized_name == entity_b.normalized_name:
        return ResolveResponse(are_same=True, confidence=1.0, reason="Identical normalized names")

    # Check alias table
    alias_a = await repo.get_alias_by_normalized(db, organization_id, entity_a.normalized_name)
    alias_b = await repo.get_alias_by_normalized(db, organization_id, entity_b.normalized_name)
    if alias_a and alias_b and alias_a.canonical_entity_id == alias_b.canonical_entity_id:
        return ResolveResponse(
            are_same=True,
            confidence=0.95,
            reason="Both resolve to the same canonical entity via aliases",
        )

    return ResolveResponse(
        are_same=False, confidence=0.0, reason="Names differ and no alias resolution found"
    )


@router.post("/entities/merge", response_model=MergeResponse)
async def merge_entities(
    db: DBSession,
    user: CurrentUser,
    body: MergeRequest,
    organization_id: OrgID = None,
) -> Any:
    """Merge alias entities into canonical entity."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "merge")
    canonical = await repo.get_current_entity_by_id(db, body.canonical_id)
    if not canonical:
        raise NotFoundError(f"Canonical entity {body.canonical_id} not found")
    if canonical.organization_id != organization_id:
        raise AuthorizationError("Entity belongs to a different organization")

    merged_count = 0
    for alias_id in body.alias_ids:
        alias_entity = await repo.get_current_entity_by_id(db, alias_id)
        if not alias_entity:
            continue
        if alias_entity.organization_id != organization_id:
            continue

        # Create alias for the old name
        await repo.create_alias(
            db,
            organization_id=organization_id,
            canonical_entity_id=body.canonical_id,
            alias_name=alias_entity.name,
            normalized_alias=alias_entity.normalized_name,
            resolution_method="manual",
        )

        # Re-parent relationships from alias to canonical
        rels = await repo.get_relationships_for_entity(db, alias_id)
        for rel in rels:
            if rel.source_entity_id == alias_id:
                rel.source_entity_id = body.canonical_id
            if rel.target_entity_id == alias_id:
                rel.target_entity_id = body.canonical_id
            db.add(rel)
            await db.flush()

        # Merge source document IDs
        alias_source_ids = list(alias_entity.source_document_ids or [])
        canonical = await repo.update_entity(
            db,
            canonical,
            source_document_ids=alias_source_ids,
        )

        # Delete the alias entity
        await repo.delete_entity(db, alias_id)
        merged_count += 1

    await db.refresh(canonical)
    return MergeResponse(merged_entity=canonical, merged_count=merged_count)


# ---------------------------------------------------------------------------
# Graph Query
# ---------------------------------------------------------------------------


@router.post("/graph/query", response_model=GraphQueryResponse)
async def query_graph(
    db: DBSession,
    user: CurrentUser,
    body: GraphQueryRequest,
    organization_id: OrgID = None,
) -> Any:
    """Query the knowledge graph using natural language."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "read")

    # Simple keyword-based graph query for now
    entities, _ = await repo.search_entities(db, organization_id, query=body.query, limit=20)

    results = []
    path: list[dict[str, Any]] | None = None

    for entity in entities:
        neighbors = await repo.get_entity_neighbors(
            db, entity.id, organization_id, max_depth=body.max_depth
        )
        entry = {
            "entity": {
                "id": str(entity.id),
                "name": entity.name,
                "entity_type": entity.entity_type,
                "description": entity.description,
            },
            "neighbors": [
                {
                    "id": str(n["id"]),
                    "name": n["name"],
                    "entity_type": n["entity_type"],
                    "relationship_type": n.get("relationship_type"),
                    "depth": n["depth"],
                }
                for n in neighbors[:10]
            ],
        }
        results.append(entry)

    return GraphQueryResponse(results=results, path=path)


# ---------------------------------------------------------------------------
# Search (simpler than full query)
# ---------------------------------------------------------------------------


@router.get("/search", response_model=list[EntityRead])
async def search_entities(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
    q: str = Query(..., min_length=1, max_length=256),
    entity_type: str | None = Query(None, max_length=50),
    limit: int = Query(20, ge=1, le=100),
) -> Any:
    """Search entities by name or type."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "read")
    entities, total = await repo.search_entities(
        db,
        organization_id,
        query=q,
        entity_type=entity_type,
        limit=limit,
    )
    return entities
