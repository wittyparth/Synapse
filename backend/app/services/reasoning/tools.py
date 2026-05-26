"""Shared tool implementations for the Synapse reasoning agents.

Each tool is a standalone async function that accepts the minimal
service dependencies it needs.  The orchestrator wires dependency
instances at call time.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

import logfire

from app.rag.models import SearchResult
from app.rag.retrieval import RetrievalService
from app.services.knowledge_graph.querier import GraphQuerier
from app.services.reasoning.state import (
    DecisionRef,
    GraphEntityRef,
    RetrievedDocument,
    Source,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Vector Search
# ---------------------------------------------------------------------------


async def search_documents(
    query: str,
    org_id: UUID,
    retrieval: RetrievalService,
    *,
    top_k: int = 8,
) -> tuple[list[RetrievedDocument], list[Source]]:
    """Search the org's document collection using hybrid vector search.

    Returns (documents, sources) — both derived from the same retrieval results.
    """
    with logfire.span("tool.search_documents", query=query[:80], org_id=str(org_id)):
        collection = f"org_{org_id}_documents"
        results = await retrieval.retrieve(query=query, collection_name=collection, limit=top_k)

        docs: list[RetrievedDocument] = []
        srcs: list[Source] = []
        for r in results:
            title = r.metadata.get("title") or r.metadata.get("filename", "Untitled")
            docs.append(
                RetrievedDocument(
                    content=r.content or "",
                    score=r.score,
                    title=title,
                    source_type=r.metadata.get("source_type", "unknown"),
                    source_id=r.parent_doc_id or "",
                    doc_id=r.parent_doc_id or "",
                )
            )
            srcs.append(
                Source(
                    kind="document",
                    id=r.parent_doc_id or "",
                    title=title,
                    excerpt=(r.content or "")[:200],
                    relevance_score=r.score,
                )
            )

        logfire.info("tool.search_documents results", count=len(docs))
        return docs, srcs


# ---------------------------------------------------------------------------
# Knowledge Graph
# ---------------------------------------------------------------------------


async def query_graph_entities(
    query: str,
    org_id: UUID,
    graph_querier: GraphQuerier,
    *,
    limit: int = 5,
) -> tuple[list[GraphEntityRef], list[Source]]:
    """Search the knowledge graph for entities matching the query.

    Returns (entities, sources).
    """
    with logfire.span("tool.query_graph_entities", query=query[:80], org_id=str(org_id)):
        from app.repositories import entity_repo

        entities = await graph_querier.search_by_query(query, org_id, limit=limit)

        refs: list[GraphEntityRef] = []
        srcs: list[Source] = []
        for e in entities:
            refs.append(
                GraphEntityRef(
                    id=e.get("id", ""),
                    name=e.get("name", ""),
                    entity_type=e.get("entity_type", "unknown"),
                    description=e.get("description", ""),
                )
            )
            srcs.append(
                Source(
                    kind="graph_entity",
                    id=e.get("id", ""),
                    title=e.get("name", ""),
                    excerpt=e.get("description", "")[:200],
                    relevance_score=e.get("score", 0.0),
                )
            )

        logfire.info("tool.query_graph_entities results", count=len(refs))
        return refs, srcs


async def get_entity_neighbors(
    entity_id: str,
    org_id: UUID,
    graph_querier: GraphQuerier,
    *,
    depth: int = 1,
) -> list[GraphEntityRef]:
    """Traverse the graph to find neighbors of an entity."""
    with logfire.span("tool.get_entity_neighbors", entity_id=entity_id, depth=depth):
        from uuid import UUID as _UUID

        try:
            neighbors = await graph_querier.get_entity_with_neighbors(
                _UUID(entity_id), org_id, depth=depth
            )

            refs: list[GraphEntityRef] = []
            for n in neighbors.get("entities", []):
                refs.append(
                    GraphEntityRef(
                        id=n.get("id", ""),
                        name=n.get("name", ""),
                        entity_type=n.get("entity_type", "unknown"),
                        description=n.get("description", ""),
                    )
                )

            logfire.info("tool.get_entity_neighbors results", count=len(refs))
            return refs
        except Exception as exc:
            logger.warning("Failed to get entity neighbors: %s", exc)
            return []


# ---------------------------------------------------------------------------
# Decision Lookup
# ---------------------------------------------------------------------------


async def query_decisions(
    topic: str,
    org_id: UUID,
    db: Any,
    *,
    limit: int = 5,
) -> tuple[list[DecisionRef], list[Source]]:
    """Search for decisions related to a topic."""
    with logfire.span("tool.query_decisions", topic=topic[:80], org_id=str(org_id)):
        from app.repositories.decision_repo import search_decisions

        try:
            results = await search_decisions(db, org_id=org_id, query=topic, limit=limit)

            refs: list[DecisionRef] = []
            srcs: list[Source] = []
            for r in results:
                refs.append(
                    DecisionRef(
                        id=str(r.id),
                        title=r.title,
                        description=r.description or "",
                        status=r.status or "",
                        outcome=r.outcome if hasattr(r, "outcome") else None,
                    )
                )
                srcs.append(
                    Source(
                        kind="decision",
                        id=str(r.id),
                        title=r.title,
                        excerpt=(r.description or "")[:200],
                    )
                )

            logfire.info("tool.query_decisions results", count=len(refs))
            return refs, srcs
        except Exception as exc:
            logger.warning("Failed to query decisions: %s", exc)
            return [], []


# ---------------------------------------------------------------------------
# Intent Classification
# ---------------------------------------------------------------------------


async def classify_query_intent(
    query: str,
    llm: Any,
) -> str:
    """Classify the query to guide retrieval strategy."""
    from app.services.query_reasoning import classify_intent

    return await classify_intent(llm, query)
