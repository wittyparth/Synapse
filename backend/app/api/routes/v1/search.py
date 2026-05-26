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
from sqlalchemy import select

from app.api.deps import CurrentUser, DBSession, OrgID, RetrievalSvc
from app.core.exceptions import AuthorizationError
from app.schemas.search import (
    RelatedRequest,
    RelatedResponse,
    RelatedItem,
    SearchRequest,
    SearchResponse,
    SearchCitation,
    SuggestResponse,
)

router = APIRouter()


async def _validate_org_access(db: DBSession, user: CurrentUser, organization_id: UUID) -> None:
    """Ensure the current user belongs to the target organization."""
    from app.db.models.organization import OrganizationMember

    result = await db.execute(
        select(OrganizationMember).where(
            OrganizationMember.user_id == user.id,
            OrganizationMember.organization_id == organization_id,
        )
    )
    if result.scalar_one_or_none() is None:
        raise AuthorizationError(
            message="User does not belong to this organization",
        )


@router.post("/ask", response_model=SearchResponse)
async def ask_question(
    db: DBSession,
    user: CurrentUser,
    body: SearchRequest,
    retrieval: RetrievalSvc,
    organization_id: OrgID = None,
) -> Any:
    """Submit a natural language question and get an answer with citations."""
    await _validate_org_access(db, user, organization_id)

    collection = f"org_{organization_id}_documents"

    results = await retrieval.retrieve(
        query=body.query,
        collection_name=collection,
        limit=8,
    )

    citations = [
        SearchCitation(
            title=(r.metadata.get("title") or r.metadata.get("filename", "Untitled")),
            source_type=r.metadata.get("source_type", "unknown"),
            source_id=r.parent_doc_id or "",
            relevance_score=r.score,
            excerpt=r.content[:200] if r.content else "",
        )
        for r in results
    ]

    from app.repositories import entity_repo

    entities, _ = await entity_repo.search_entities(
        db, organization_id, query=body.query, limit=5
    )

    answer: str
    if citations:
        answer = (
            f"I found {len(citations)} relevant source{'s' if len(citations) != 1 else ''} "
            f"related to your question. The top result mentions: "
            f"\"{citations[0].excerpt[:120]}...\""
        )
    else:
        answer = "I couldn't find any relevant information in the connected knowledge sources."

    return SearchResponse(
        query=body.query,
        answer=answer,
        citations=citations,
        entities=[
            {
                "id": str(e.id),
                "name": e.name,
                "entity_type": e.entity_type,
                "description": e.description,
            }
            for e in entities
        ],
    )


@router.post("/ask/stream")
async def ask_question_stream(
    db: DBSession,
    user: CurrentUser,
    body: SearchRequest,
    organization_id: OrgID = None,
) -> Any:
    """SSE streaming answer generation (placeholder for future)."""
    await _validate_org_access(db, user, organization_id)
    return {"status": "streaming requires WebSocket integration"}


@router.get("/suggest", response_model=SuggestResponse)
async def search_suggestions(
    db: DBSession,
    user: CurrentUser,
    q: str = Query(..., min_length=1),
    organization_id: OrgID = None,
) -> Any:
    """Get query autocomplete suggestions from entity names."""
    await _validate_org_access(db, user, organization_id)

    from app.repositories import entity_repo

    entities, _ = await entity_repo.search_entities(
        db, organization_id, query=q, limit=10
    )

    suggestions = [e.name for e in entities if e.name]

    from app.db.models.rag_document import RAGDocument

    doc_query = select(RAGDocument.filename).where(
        RAGDocument.filename.ilike(f"%{q}%")
    ).limit(5)
    result = await db.execute(doc_query)
    for row in result.scalars().all():
        if row and row not in suggestions:
            suggestions.append(row)

    return SuggestResponse(suggestions=suggestions[:15])


@router.post("/related", response_model=RelatedResponse)
async def related_documents(
    db: DBSession,
    user: CurrentUser,
    body: RelatedRequest,
    retrieval: RetrievalSvc,
    organization_id: OrgID = None,
) -> Any:
    """Find documents related to a given document."""
    await _validate_org_access(db, user, organization_id)

    collection = f"org_{organization_id}_documents"

    results = await retrieval.retrieve(
        query="",
        collection_name=collection,
        limit=body.limit,
    )

    items = [
        RelatedItem(
            id=r.parent_doc_id or "",
            title=r.metadata.get("title") or r.metadata.get("filename", "Untitled"),
            score=r.score,
            excerpt=r.content[:200] if r.content else "",
        )
        for r in results
        if r.parent_doc_id != str(body.document_id)
    ]

    return RelatedResponse(items=items[:body.limit], total=len(items))
