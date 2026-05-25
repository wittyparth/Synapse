"""Query reasoning and search API endpoints.

POST   /search/ask          Submit question, get answer with citations
POST   /search/ask/stream   SSE streaming answer generation
GET    /search/suggest       Query autocomplete suggestions
POST   /search/related       Find documents related to a given doc
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, DBSession
from app.core.exceptions import AuthorizationError

router = APIRouter()


def _validate_org_access(user: CurrentUser, organization_id: UUID) -> None:
    if user.organization_id != organization_id:
        raise AuthorizationError(
            message="User does not belong to this organization",
            details={
                "user_org_id": str(user.organization_id),
                "target_org_id": str(organization_id),
            },
        )


@router.post("/ask")
async def ask_question(
    db: DBSession,
    user: CurrentUser,
    query: str,
    organization_id: UUID = Query(...),
    use_multi_hop: bool = Query(False),
) -> Any:
    """Submit a natural language question and get an answer with citations."""
    _validate_org_access(user, organization_id)

    return {
        "query": query,
        "answer": "Query reasoning requires a configured LLM and retrieval service.",
        "citations": [],
        "entities": [],
    }


@router.post("/ask/stream")
async def ask_question_stream(
    db: DBSession,
    user: CurrentUser,
    query: str,
    organization_id: UUID = Query(...),
) -> Any:
    """SSE streaming answer generation (placeholder)."""
    _validate_org_access(user, organization_id)
    return {"status": "streaming requires WebSocket integration"}


@router.get("/suggest")
async def search_suggestions(
    db: DBSession,
    user: CurrentUser,
    q: str = Query(..., min_length=1),
    organization_id: UUID = Query(...),
) -> Any:
    """Get query autocomplete suggestions (placeholder — returns empty)."""
    _validate_org_access(user, organization_id)
    return {"suggestions": []}


@router.post("/related")
async def related_documents(
    db: DBSession,
    user: CurrentUser,
    document_id: UUID,
    organization_id: UUID = Query(...),
    limit: int = Query(5, ge=1, le=20),
) -> Any:
    """Find documents related to a given document (placeholder)."""
    _validate_org_access(user, organization_id)
    return {"items": [], "total": 0}
