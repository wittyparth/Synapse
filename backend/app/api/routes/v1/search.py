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
    EmbeddingSvc,
    VectorStoreSvc,
)
from app.core.config import settings
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.metrics import rag_query_cost_total as METRIC_QUERY_COST
from app.core.permissions import require_permission
from app.db.models.analytics import SearchQueryLog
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

# Rough token estimation: ~4 chars per token for English text
_ESTIMATED_COST_PER_TOKEN = 0.000003  # $3 per million tokens (GPT-4o-mini)


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _validate_query(query: str) -> None:
    """Query guardrails: length check and token budget estimation."""
    rag_settings = settings.rag
    if len(query) > rag_settings.max_query_length:
        raise BadRequestError(
            f"Query too long ({len(query)} chars, max {rag_settings.max_query_length})"
        )
    estimated_tokens = int(len(query.split()) * 1.3) + len(query)
    if estimated_tokens > rag_settings.max_input_tokens:
        raise BadRequestError(
            f"Query exceeds token budget (estimated {estimated_tokens}, max {rag_settings.max_input_tokens})"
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
    await require_permission(db, user.id, organization_id, "knowledge_graph", "read")

    _validate_query(body.query)

    import time
    start_time = time.perf_counter()

    collection = f"org_{organization_id}_documents"

    match body.mode:
        case SearchMode.MULTI_HOP:
            documents = await multi_hop.search(body.query, organization_id, use_compression=body.use_compression)
        case SearchMode.HYBRID:
            documents = await hybrid_search.search(body.query, organization_id, use_compression=body.use_compression)
        case _:
            documents = await retrieval.retrieve(
                query=body.query,
                collection_name=collection,
                limit=8,
                use_compression=body.use_compression,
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

    duration_ms = int((time.perf_counter() - start_time) * 1000)

    answer_text = result.get("answer", "")
    estimated_tokens = _estimate_tokens(answer_text) + _estimate_tokens(body.query)
    estimated_cost = estimated_tokens * _ESTIMATED_COST_PER_TOKEN

    log_entry = SearchQueryLog(
        organization_id=organization_id,
        user_id=user.id,
        query_text=body.query,
        result_count=len(documents),
        response_time_ms=duration_ms,
        token_count=estimated_tokens,
        has_answer=bool(result.get("answer")),
    )
    db.add(log_entry)
    METRIC_QUERY_COST.labels(organization_id=str(organization_id)).inc(estimated_cost)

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
    multi_hop: MultiHopRetrieverSvc,
    llm: LLMClientDeps,
    organization_id: OrgID = None,
) -> AsyncIterable[ServerSentEvent]:
    """SSE streaming answer generation.

    Streams tokens as ``token`` events, then sends ``citations`` and ``done`` events.
    Browser consumers use ``EventSource`` or ``fetch`` with ``ReadableStream``.
    """
    await require_permission(db, user.id, organization_id, "knowledge_graph", "read")

    _validate_query(body.query)

    import time
    start_time = time.perf_counter()

    collection = f"org_{organization_id}_documents"

    match body.mode:
        case SearchMode.MULTI_HOP:
            documents = await multi_hop.search(body.query, organization_id, use_compression=body.use_compression)
        case SearchMode.HYBRID:
            documents = await hybrid_search.search(body.query, organization_id, use_compression=body.use_compression)
        case _:
            documents = await retrieval.retrieve(
                query=body.query,
                collection_name=collection,
                limit=8,
                use_compression=body.use_compression,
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

    duration_ms = int((time.perf_counter() - start_time) * 1000)

    from app.services.query_reasoning import AnswerSynthesizer

    synthesizer = AnswerSynthesizer(llm)
    event_id = 0
    full_answer = ""
    async for event in synthesizer.synthesize_stream(body.query, documents, graph_entities):
        event_id += 1
        if event["type"] == "token":
            full_answer += event["data"]
        elif event["type"] == "done":
            full_answer = event["data"].get("answer", full_answer)
        yield ServerSentEvent(
            raw_data=event["data"] if isinstance(event["data"], str) else json.dumps(event["data"]),
            event=event["type"],
            id=str(event_id),
        )

    estimated_tokens = _estimate_tokens(full_answer) + _estimate_tokens(body.query)
    estimated_cost = estimated_tokens * _ESTIMATED_COST_PER_TOKEN
    log_entry = SearchQueryLog(
        organization_id=organization_id,
        user_id=user.id,
        query_text=body.query,
        result_count=len(documents),
        response_time_ms=duration_ms,
        token_count=estimated_tokens,
        has_answer=bool(full_answer.strip()),
    )
    db.add(log_entry)
    METRIC_QUERY_COST.labels(organization_id=str(organization_id)).inc(estimated_cost)


@router.get("/suggest", response_model=SuggestResponse)
async def search_suggestions(
    db: DBSession,
    user: CurrentUser,
    embedder: EmbeddingSvc,
    vector_store: VectorStoreSvc,
    q: str = Query(..., min_length=1),
    organization_id: OrgID = None,
) -> Any:
    """Get query autocomplete suggestions from entity names and document filenames using semantic + keyword lookup."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "read")

    suggestions = []

    # 1. Semantic suggestions via Qdrant entities collection
    collection_name = f"org_{organization_id}_entities"
    try:
        query_vector = embedder.embed_query(q)
        results = await vector_store.client.search(
            collection_name=collection_name,
            query_vector=query_vector,
            limit=10,
        )
        for hit in results:
            name = hit.payload.get("name")
            if name and name not in suggestions:
                suggestions.append(name)
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning("Semantic suggest failed: %s", e)

    # 2. Database Keyword Fallback
    from app.repositories import entity_repo

    entities, _ = await entity_repo.search_entities(
        db, organization_id, query=q, limit=10
    )
    for e in entities:
        if e.name and e.name not in suggestions:
            suggestions.append(e.name)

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
    embedder: EmbeddingSvc,
    vector_store: VectorStoreSvc,
    organization_id: OrgID = None,
) -> Any:
    """Find documents related to a given document using semantic similarity + graph context."""
    await require_permission(db, user.id, organization_id, "knowledge_graph", "read")

    from app.db.models.rag_document import RAGDocument

    doc = await db.get(RAGDocument, body.document_id)
    if not doc:
        raise NotFoundError(f"Document {body.document_id} not found")

    collection = f"org_{organization_id}_documents"
    doc_id_str = str(body.document_id)

    # 1. Fetch source document chunks vectors from Qdrant
    records = []
    try:
        from qdrant_client.models import Filter, FieldCondition, MatchValue
        records, _ = await vector_store.client.scroll(
            collection_name=collection,
            scroll_filter=Filter(
                must=[FieldCondition(key="parent_doc_id", match=MatchValue(value=doc_id_str))]
            ),
            limit=20,
            with_vectors=True,
            with_payload=True,
        )
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning("Failed to scroll target document chunks: %s", e)

    # Calculate average vector
    query_vector = None
    if records:
        vectors_list = []
        for r in records:
            if r.vector:
                if isinstance(r.vector, dict) and "dense" in r.vector:
                    vectors_list.append(r.vector["dense"])
                elif isinstance(r.vector, list):
                    vectors_list.append(r.vector)
        if vectors_list:
            vec_len = len(vectors_list[0])
            avg_vec = [0.0] * vec_len
            for vec in vectors_list:
                for i in range(vec_len):
                    avg_vec[i] += vec[i]
            num_vecs = len(vectors_list)
            query_vector = [val / num_vecs for val in avg_vec]

    if query_vector is None:
        # Fall back to embedding the document filename
        query_vector = embedder.embed_query(doc.filename)

    # 2. Run vector similarity search on documents in Qdrant (excluding source doc)
    search_results = []
    try:
        from qdrant_client.models import Filter, FieldCondition, MatchValue
        search_filter = Filter(
            must_not=[FieldCondition(key="parent_doc_id", match=MatchValue(value=doc_id_str))]
        )
        search_results = await vector_store.client.search(
            collection_name=collection,
            query_vector=query_vector,
            query_filter=search_filter,
            limit=body.limit * 2,
        )
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning("Semantic search for related docs failed: %s", e)

    # 3. Query Knowledge Graph traversal context (discover doc connections via entities/relations)
    from app.db.models.entity import GraphEntity
    from app.db.models.relationship import GraphRelationship
    from sqlalchemy import or_

    entities_stmt = select(GraphEntity).where(
        GraphEntity.organization_id == organization_id,
        GraphEntity.is_current.is_(True),
        GraphEntity.source_document_ids.like(f'%"{doc_id_str}"%')
    )
    entities_res = await db.execute(entities_stmt)
    doc_entities = list(entities_res.scalars().all())

    relationships_stmt = select(GraphRelationship).where(
        GraphRelationship.organization_id == organization_id,
        GraphRelationship.is_current.is_(True),
        GraphRelationship.source_document_ids.like(f'%"{doc_id_str}"%')
    )
    relationships_res = await db.execute(relationships_stmt)
    doc_relationships = list(relationships_res.scalars().all())

    ent_ids = [e.id for e in doc_entities]
    connected_relationships = []
    if ent_ids:
        conn_stmt = select(GraphRelationship).where(
            GraphRelationship.organization_id == organization_id,
            GraphRelationship.is_current.is_(True),
            or_(
                GraphRelationship.source_entity_id.in_(ent_ids),
                GraphRelationship.target_entity_id.in_(ent_ids)
            )
        )
        conn_res = await db.execute(conn_stmt)
        connected_relationships = list(conn_res.scalars().all())

    related_doc_counts: dict[str, int] = {}
    
    def add_docs(doc_ids_json: Any) -> None:
        if not doc_ids_json:
            return
        try:
            if isinstance(doc_ids_json, list):
                ids = doc_ids_json
            else:
                ids = json.loads(doc_ids_json)
            if isinstance(ids, list):
                for d_id in ids:
                    if d_id and d_id != doc_id_str:
                        related_doc_counts[d_id] = related_doc_counts.get(d_id, 0) + 1
        except Exception:
            pass

    for ent in doc_entities:
        add_docs(ent.source_document_ids)
    for rel in doc_relationships:
        add_docs(rel.source_document_ids)
    for rel in connected_relationships:
        add_docs(rel.source_document_ids)

    graph_related_docs = []
    if related_doc_counts:
        top_doc_ids = []
        for d_id_str in related_doc_counts.keys():
            try:
                top_doc_ids.append(UUID(d_id_str))
            except ValueError:
                continue
        if top_doc_ids:
            stmt = select(RAGDocument).where(RAGDocument.id.in_(top_doc_ids))
            res = await db.execute(stmt)
            graph_related_docs = list(res.scalars().all())

    # 4. Fuse Qdrant + KG traversal results
    combined_items = {}

    for idx, r in enumerate(search_results):
        # Extract fields robustly from either raw ScoredPoint (via payload) or model attributes
        if hasattr(r, "payload") and r.payload is not None:
            d_id = r.payload.get("parent_doc_id")
            score = getattr(r, "score", 0.5)
            content = r.payload.get("content") or r.payload.get("page_content") or ""
            metadata = r.payload.get("metadata") or {}
            title = metadata.get("title") or metadata.get("filename") or r.payload.get("name") or "Untitled"
        else:
            d_id = getattr(r, "parent_doc_id", None)
            score = getattr(r, "score", 0.5)
            content = getattr(r, "content", "") or ""
            metadata = getattr(r, "metadata", {}) or {}
            title = metadata.get("title") or metadata.get("filename") or "Untitled"

        if d_id and d_id != doc_id_str:
            excerpt = content[:200] if content else ""
            combined_items[d_id] = {
                "id": d_id,
                "title": title,
                "score": score,
                "excerpt": excerpt,
                "graph_count": 0
            }

    for doc_obj in graph_related_docs:
        d_id = str(doc_obj.id)
        g_count = related_doc_counts.get(d_id, 0)
        graph_boost = min(0.3, g_count * 0.05)

        if d_id in combined_items:
            combined_items[d_id]["score"] += graph_boost
            combined_items[d_id]["graph_count"] = g_count
        else:
            combined_items[d_id] = {
                "id": d_id,
                "title": doc_obj.filename,
                "score": 0.5 + graph_boost,
                "excerpt": f"Connected via {g_count} entity relationships in Knowledge Graph." if g_count > 1 else "Connected via Knowledge Graph relationship.",
                "graph_count": g_count
            }

    sorted_items = sorted(combined_items.values(), key=lambda x: x["score"], reverse=True)

    items = [
        RelatedItem(
            id=x["id"],
            title=x["title"],
            score=x["score"],
            excerpt=x["excerpt"],
        )
        for x in sorted_items
    ]

    return RelatedResponse(items=items[:body.limit], total=len(items))
