"""Knowledge graph query routes — subgraph, path-finding, NL query, temporal, decision graph.

Wires the :class:`app.services.knowledge_graph.querier.GraphQuerier` to HTTP endpoints
for all graph traversal and search operations not covered by entity CRUD.
"""

from __future__ import annotations

"""Knowledge graph query routes — subgraph, path-finding, NL query, decision graph.

Wires the :class:`app.services.knowledge_graph.querier.GraphQuerier` to HTTP endpoints
for all graph traversal and search operations not covered by entity CRUD.
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, DBSession, OrgID
from app.core.exceptions import NotFoundError
from app.core.permissions import require_permission
from app.schemas.knowledge_graph import (
    DecisionGraphResponse,
    NlQueryRequest,
    NlQueryResponse,
    PathRequest,
    PathResponse,
    SubgraphResponse,
)
from app.services.knowledge_graph.querier import GraphQuerier

router = APIRouter()


def _querier(db: DBSession) -> GraphQuerier:
    return GraphQuerier(db)


# ---------------------------------------------------------------------------
# Subgraph
# ---------------------------------------------------------------------------


@router.get(
    "/entities/{entity_id}/subgraph",
    response_model=SubgraphResponse,
)
async def get_entity_subgraph(
    db: DBSession,
    user: CurrentUser,
    entity_id: UUID,
    organization_id: OrgID = None,
    depth: int = Query(default=2, ge=1, le=10),
) -> Any:
    """Get a full subgraph for visualization (D3/ReactFlow format)."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "read")
    qr = _querier(db)
    return await qr.get_entity_subgraph(entity_id, organization_id, depth=depth)


# ---------------------------------------------------------------------------
# Path finding
# ---------------------------------------------------------------------------


@router.post(
    "/graph/path",
    response_model=PathResponse,
)
async def find_path(
    db: DBSession,
    user: CurrentUser,
    body: PathRequest,
    organization_id: OrgID = None,
) -> Any:
    """Find the shortest path between two entities via BFS recursive CTE."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "read")
    qr = _querier(db)
    result = await qr.find_path(
        body.source_entity_id,
        body.target_entity_id,
        organization_id,
        max_depth=body.max_depth,
    )
    if result is None:
        raise NotFoundError(
            message="No path found between the specified entities",
            details={
                "source_id": str(body.source_entity_id),
                "target_id": str(body.target_entity_id),
                "max_depth": body.max_depth,
            },
        )
    return result


# ---------------------------------------------------------------------------
# Natural language query
# ---------------------------------------------------------------------------


@router.post(
    "/graph/nl-query",
    response_model=NlQueryResponse,
)
async def natural_language_query(
    db: DBSession,
    user: CurrentUser,
    body: NlQueryRequest,
    organization_id: OrgID = None,
) -> Any:
    """Query the knowledge graph using natural language."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "read")
    qr = _querier(db)
    return await qr.natural_language_query(
        body.query,
        organization_id,
        depth=body.max_depth,
        max_entities=body.max_entities,
    )


# ---------------------------------------------------------------------------
# Decision graph
# ---------------------------------------------------------------------------


@router.get(
    "/graph/decision-graph",
    response_model=DecisionGraphResponse,
)
async def get_decision_graph(
    db: DBSession,
    user: CurrentUser,
    topic: str = Query(..., min_length=1, max_length=256, description="topic to search for"),
    organization_id: OrgID = None,
) -> Any:
    """Find decision-related entities and relationships for a given topic."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "read")
    qr = _querier(db)
    return await qr.get_decision_graph(topic, organization_id)
