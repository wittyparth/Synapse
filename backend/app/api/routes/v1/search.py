"""Query reasoning and search API endpoints.

POST   /search/ask          Submit question, get answer with citations
POST   /search/ask/stream   SSE streaming answer generation
GET    /search/suggest       Query autocomplete suggestions
POST   /search/related       Find documents related to a given doc
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterable
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlalchemy import select

from app.api.deps import (
    CurrentUser,
    DBSession,
    HybridSearchSvc,
    LLMClientDeps,
    MultiHopRetrieverSvc,
    OrgID,
    RetrievalSvc,
)
from app.core.exceptions import AuthorizationError, NotFoundError
from app.schemas.search import (
    RelatedRequest,
    RelatedResponse,
    RelatedItem,
    SearchMode,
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
    hybrid_search: HybridSearchSvc,
    multi_hop: MultiHopRetrieverSvc,
    llm: LLMClientDeps,
    organization_id: OrgID = None,
) -> Any:
    """Submit a natural language question and get an LLM-synthesized answer with citations."""
    await _validate_org_access(db, user, organization_id)

    collection = f"org_{organization_id}_documents"

    match body.mode:
        case SearchMode.MULTI_HOP:
            documents = await multi_hop.search(body.query, organization_id)
        case SearchMode.HYBRID:
            documents = await hybrid_search.search(body.query, organization_id)
        case _:
            documents = await retrieval.retrieve(
                query=body.query,
                collection_name=collection,
                limit=8,
            )

    from app.repositories import entity_repo

    entities, _ = await entity_repo.search_entities(
        db, organization_id, query=body.query, limit=5
    )

    graph_entities = [
        {
            "id": str(e.id),
            "name": e.name,
            "entity_type": e.entity_type,
            "description": e.description,
        }
        for e in entities
    ]

    from app.services.query_reasoning import AnswerSynthesizer

    synthesizer = AnswerSynthesizer(llm)
    result = await synthesizer.synthesize(body.query, documents, graph_entities)

    return SearchResponse(
        query=body.query,
        answer=result["answer"],
        citations=[
            SearchCitation(
                title=c.get("title", "Untitled"),
                source_type=c.get("source_type", "unknown"),
                source_id=c.get("source_id", ""),
                relevance_score=c.get("relevance_score", 0.0),
                excerpt=c.get("excerpt", ""),
            )
            for c in result.get("citations", [])
        ],
        entities=graph_entities,
    )


@router.post("/ask/stream", response_class=EventSourceResponse)
async def ask_question_stream(
    db: DBSession,
    user: CurrentUser,
    body: SearchRequest,
    retrieval: RetrievalSvc,
    hybrid_search: HybridSearchSvc,
    llm: LLMClientDeps,
    organization_id: OrgID = None,
) -> AsyncIterable[ServerSentEvent]:
    """SSE streaming answer generation.

    Streams tokens as ``token`` events, then sends ``citations`` and ``done`` events.
    Browser consumers use ``EventSource`` or ``fetch`` with ``ReadableStream``.
    """
    await _validate_org_access(db, user, organization_id)
    collection = f"org_{organization_id}_documents"

    match body.mode:
        case SearchMode.HYBRID:
            documents = await hybrid_search.search(body.query, organization_id)
        case _:
            documents = await retrieval.retrieve(
                query=body.query,
                collection_name=collection,
                limit=8,
            )

    from app.repositories import entity_repo

    entities, _ = await entity_repo.search_entities(
        db, organization_id, query=body.query, limit=5
    )
    graph_entities = [
        {
            "id": str(e.id),
            "name": e.name,
            "entity_type": e.entity_type,
            "description": e.description,
        }
        for e in entities
    ]

    from app.services.query_reasoning import AnswerSynthesizer

    synthesizer = AnswerSynthesizer(llm)
    event_id = 0
    async for event in synthesizer.synthesize_stream(body.query, documents, graph_entities):
        event_id += 1
        yield ServerSentEvent(
            raw_data=event["data"] if isinstance(event["data"], str) else json.dumps(event["data"]),
            event=event["type"],
            id=str(event_id),
        )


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
    """Find documents related to a given document using semantic similarity."""
    await _validate_org_access(db, user, organization_id)

    from app.db.models.rag_document import RAGDocument

    doc = await db.get(RAGDocument, body.document_id)
    if not doc:
        raise NotFoundError(f"Document {body.document_id} not found")
    query_text = doc.filename

    collection = f"org_{organization_id}_documents"

    results = await retrieval.retrieve(
        query=query_text,
        collection_name=collection,
        limit=body.limit + 1,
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
