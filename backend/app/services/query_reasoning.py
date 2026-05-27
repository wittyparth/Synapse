"""Query Reasoning — hybrid search, multi-hop retrieval, graph-enhanced retrieval, answer synthesis.

Builds on the template's existing RAG retrieval services and Qdrant vector store.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any, Protocol
from uuid import UUID

import logfire

from app.rag.models import SearchResult


def _text_similarity(a: str, b: str) -> float:
    """Jaccard-like similarity on word tokens — lightweight diversity measure."""
    if not a or not b:
        return 0.0
    tokens_a = set(a.lower().split())
    tokens_b = set(b.lower().split())
    if not tokens_a or not tokens_b:
        return 0.0
    intersection = tokens_a & tokens_b
    union = tokens_a | tokens_b
    return len(intersection) / len(union)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Protocols for dependency injection
# ---------------------------------------------------------------------------


class RetrievalServiceProtocol(Protocol):
    """Protocol for the template's existing retrieval service."""

    async def retrieve(
        self,
        query: str,
        collection_name: str,
        limit: int = 5,
        min_score: float = 0.0,
        filter: str = "",
        use_reranker: bool = False,
        dense_weight: float = 0.5,
        bm25_weight: float = 0.5,
        use_compression: bool = False,
        org_id: str = "",
    ) -> list[SearchResult]: ...


class RerankerProtocol(Protocol):
    """Protocol for reranking services."""

    async def rerank(
        self, query: str, results: list[SearchResult], top_k: int
    ) -> list[SearchResult]: ...


class EmbedderProtocol(Protocol):
    """Protocol for embedding services."""

    async def embed(self, text: str) -> list[float]: ...


class LLMProtocol(Protocol):
    """Protocol for an LLM client."""

    async def invoke(self, prompt: str) -> str: ...

    def stream(self, prompt: str) -> AsyncIterator[str]:
        """Stream tokens. Implement as async generator (``async def`` with ``yield``)."""
        ...


# ---------------------------------------------------------------------------
# Intent classification
# ---------------------------------------------------------------------------

INTENT_CLASSIFICATION_PROMPT = """Classify this search query into one of these intents:

- semantic: seeks understanding, concepts, philosophy ("What's our deployment philosophy?")
- keyword_lookup: specific term, config, error message ("JWT_SECRET rotation policy")
- hybrid: general how-to, process question ("How does the auth system work?")
- phrase_match: exact wording, incident reports ("exact error message from last incident")

Query: {query}
Intent:"""

INTENT_WEIGHTS: dict[str, dict[str, float]] = {
    "semantic": {"dense": 0.8, "bm25": 0.2},
    "keyword_lookup": {"dense": 0.2, "bm25": 0.8},
    "hybrid": {"dense": 0.5, "bm25": 0.5},
    "phrase_match": {"dense": 0.4, "bm25": 0.6},
}


async def classify_intent(llm: LLMProtocol, query: str, redis: Any = None) -> str:
    """Classify query intent using the LLM with Redis caching."""
    import hashlib

    query_clean = query.strip()
    if not query_clean:
        return "hybrid"

    cache_key = f"intent:{hashlib.md5(query_clean.encode()).hexdigest()}"
    if redis:
        try:
            cached = await redis.get(cache_key)
            if cached:
                val = cached.decode("utf-8") if isinstance(cached, bytes) else str(cached)
                if val in INTENT_WEIGHTS:
                    return val
        except Exception as e:
            logger.warning(f"Failed to read intent from Redis: {e}")

    intent = await llm.invoke(INTENT_CLASSIFICATION_PROMPT.format(query=query_clean))
    intent = intent.strip().lower()
    if intent not in INTENT_WEIGHTS:
        intent = "hybrid"

    if redis:
        try:
            await redis.setex(cache_key, 60, intent)
        except Exception as e:
            logger.warning(f"Failed to save intent to Redis: {e}")

    return intent


# ---------------------------------------------------------------------------
# Hybrid Search Service
# ---------------------------------------------------------------------------


class HybridSearchService:
    """Three-stage hybrid search with intent-aware weighting + reranking.

    Stage 1: Dense + sparse parallel retrieval (via template's RetrievalService)
    Stage 2: Intent-aware RRF weighting
    Stage 3: Reranking (via template's Reranker)

    Optional stages (config-toggled):
    - HyDE: hypothetical document embedding before retrieval
    - MMR: diversity reranking after initial reranker
    """

    def __init__(
        self,
        retrieval_service: RetrievalServiceProtocol,
        reranker: RerankerProtocol,
        llm: LLMProtocol | None = None,
        redis: Any = None,
        settings: Any = None,
    ) -> None:
        self.retrieval = retrieval_service
        self.reranker = reranker
        self.llm = llm
        self.redis = redis
        self.settings = settings

    async def _hyde_query(self, query: str) -> str:
        """Generate a hypothetical document that answers the query (HyDE)."""
        hyde_prompt = f"Write a concise paragraph that directly answers: {query}"
        return await self.llm.invoke(hyde_prompt)

    @staticmethod
    def _mmr_rerank(
        documents: list[SearchResult],
        lambda_param: float = 0.7,
        top_k: int = 10,
    ) -> list[SearchResult]:
        """Maximum Marginal Relevance diversity reranking using score as relevance proxy.

        Since SearchResult does not carry vectors after retrieval, we use the
        query-document score as the relevance term and cosine similarity between
        documents (approximated via content embedding overlap) as the diversity term.
        """
        if len(documents) <= top_k:
            return documents[:top_k]

        n = len(documents)
        scores = [d.score for d in documents]

        selected = []
        candidates = list(range(n))
        while len(selected) < top_k and candidates:
            mmr_scores = []
            for i in candidates:
                relevance = scores[i]
                if selected:
                    sim_to_selected = max(
                        _text_similarity(documents[i].content, documents[j].content)
                        for j in selected
                    )
                else:
                    sim_to_selected = 0.0
                mmr_scores.append(lambda_param * relevance - (1 - lambda_param) * sim_to_selected)
            best_idx = candidates[int(max(range(len(mmr_scores)), key=lambda x: mmr_scores[x]))]
            selected.append(best_idx)
            candidates.remove(best_idx)

        return [documents[i] for i in selected]

    async def search(
        self,
        query: str,
        org_id: UUID,
        *,
        top_k: int = 8,
        filters: dict[str, str] | None = None,
        use_compression: bool = False,
    ) -> list[SearchResult]:
        """Execute the 3-stage hybrid search pipeline with optional HyDE and MMR.

        1. (Optional) HyDE: generate hypothetical document for better embedding
        2. Classify intent for weighting
        3. Retrieve candidates from vector store with intent weights
        4. (Optional) MMR diversity reranking
        5. Rerank top results
        """
        with logfire.span("HybridSearchService.search", query_length=len(query), top_k=top_k):
            collection = f"org_{org_id}_documents"
            effective_query = query

            # --- Stage 0: HyDE (config-toggled) ---
            use_hyde = self.settings and self.settings.enable_hyde and self.llm is not None
            if use_hyde:
                try:
                    effective_query = await self._hyde_query(query)
                    logfire.info("HyDE generated", original_len=len(query), hyde_len=len(effective_query))
                except Exception as e:
                    logger.warning(f"HyDE generation failed, falling back to original query: {e}")
                    effective_query = query

            dense_weight = 0.5
            bm25_weight = 0.5

            if self.llm:
                try:
                    intent = await classify_intent(self.llm, query, self.redis)
                    weights = INTENT_WEIGHTS.get(intent, {"dense": 0.5, "bm25": 0.5})
                    dense_weight = weights["dense"]
                    bm25_weight = weights["bm25"]
                    logfire.info(
                        "Query intent classified",
                        intent=intent,
                        dense_weight=dense_weight,
                        bm25_weight=bm25_weight,
                    )
                except Exception as e:
                    logger.warning(f"Failed to classify query intent: {e}")

            stage1_results = await self.retrieval.retrieve(
                query=effective_query,
                collection_name=collection,
                limit=top_k * 3,
                dense_weight=dense_weight,
                bm25_weight=bm25_weight,
                use_compression=use_compression,
            )

            if not stage1_results:
                return []

            # --- Stage 3.5: MMR diversity reranking (config-toggled) ---
            use_mmr = self.settings and self.settings.enable_mmr
            if use_mmr and len(stage1_results) > top_k:
                mmr_lambda = self.settings.mmr_lambda if hasattr(self.settings, "mmr_lambda") else 0.7
                stage1_results = self._mmr_rerank(
                    documents=stage1_results,
                    lambda_param=mmr_lambda,
                    top_k=top_k * 2,
                )

            reranked = await self.reranker.rerank(
                query=query,
                results=stage1_results,
                top_k=top_k,
            )
            logfire.info(
                "Hybrid search complete", candidates=len(stage1_results), final=len(reranked)
            )
            return reranked


# ---------------------------------------------------------------------------
# Multi-Hop Retriever
# ---------------------------------------------------------------------------


DECOMPOSITION_PROMPT = """Break this complex question into 2-3 independent sub-questions.
Each sub-question should be answerable from a single document.
Original: {query}
Sub-questions (one per line):"""


class MultiHopRetriever:
    """Handles complex multi-step queries via decompose → parallel retrieve → merge → rerank."""

    def __init__(
        self,
        hybrid_search: HybridSearchService,
        llm: LLMProtocol,
    ) -> None:
        self.hybrid_search = hybrid_search
        self.llm = llm

    async def search(
        self,
        query: str,
        org_id: UUID,
        *,
        top_k: int = 8,
        use_compression: bool = False,
    ) -> list[SearchResult]:
        """Decompose complex queries into sub-questions, retrieve in parallel, merge via RRF."""
        with logfire.span("MultiHopRetriever.retrieve", query_length=len(query), top_k=top_k):
            sub_queries = await self._decompose(query)

            if len(sub_queries) <= 1:
                return await self.hybrid_search.search(query, org_id, top_k=top_k, use_compression=use_compression)

            results = await asyncio.gather(
                *[self.hybrid_search.search(sq, org_id, top_k=top_k, use_compression=use_compression) for sq in sub_queries],
                return_exceptions=True,
            )

            all_results: list[SearchResult] = []
            for r in results:
                if isinstance(r, list):
                    all_results.extend(r)

            if not all_results:
                return []

            reranked = await self.hybrid_search.reranker.rerank(
                query=query,
                results=all_results[:50],
                top_k=top_k,
            )
            logfire.info(
                "Multi-hop retrieve complete", sub_queries=len(sub_queries), final=len(reranked)
            )
            return reranked

    async def _decompose(self, query: str) -> list[str]:
        """Break complex query into sub-questions using LLM."""
        response = await self.llm.invoke(DECOMPOSITION_PROMPT.format(query=query))
        lines = [q.strip() for q in response.split("\n") if q.strip()]
        return [q for q in lines if q.endswith("?") or len(q) > 10]


# ---------------------------------------------------------------------------
# Answer Synthesis
# ---------------------------------------------------------------------------

SYNTHESIS_PROMPT = """You are an organizational knowledge assistant. Answer the question using ONLY the provided context.

RULES:
1. Begin with a direct, concise answer (1-2 sentences).
2. Follow with supporting details from the context.
3. Every factual claim MUST include a citation: [Source: Document Title]
4. If the context contradicts itself, say so explicitly and add: "The documents contain conflicting information about this topic."
5. If the context is insufficient, say "I don't have enough information to answer this completely."
6. Include relevant entity references from the knowledge graph when available.

CONTEXT:
{context}

QUESTION: {question}
ANSWER:"""


class AnswerSynthesizer:
    """Generate citation-grounded answers from retrieved context."""

    def __init__(self, llm: LLMProtocol) -> None:
        self.llm = llm

    def _build_context(
        self,
        query: str,
        documents: list[SearchResult],
        graph_entities: list[dict[str, Any]] | None = None,
    ) -> str:
        """Build the prompt context from documents and graph entities."""
        context_parts: list[str] = []

        if graph_entities:
            entity_lines = [
                f"Entity: {e.get('name', 'unknown')} ({e.get('entity_type', 'unknown')}): "
                f"{e.get('description', '')}"
                for e in graph_entities[:5]
            ]
            context_parts.append(
                "--- Related Knowledge Graph Entities ---\n" + "\n".join(entity_lines) + "\n"
            )

        for i, doc in enumerate(documents[:8]):
            title = doc.metadata.get("title", doc.metadata.get("filename", "Untitled"))
            source = doc.metadata.get("source_type", "unknown")
            content = getattr(doc, "content", "")
            context_parts.append(f"--- Document {i + 1}: [{source}] {title} ---\n{content}\n")

        return "\n".join(context_parts)

    def _build_citations(self, documents: list[SearchResult]) -> list[dict[str, Any]]:
        """Build citation list from documents."""
        return [
            {
                "title": d.metadata.get("title", d.metadata.get("filename", "Untitled")),
                "source_type": d.metadata.get("source_type", "unknown"),
                "source_id": d.parent_doc_id or "",
                "relevance_score": d.score,
                "excerpt": (d.content or "")[:200],
            }
            for d in documents[:8]
        ]

    async def synthesize(
        self,
        query: str,
        documents: list[SearchResult],
        graph_entities: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Generate a cited answer from retrieved documents and optional graph context.

        Returns dict with 'answer', 'citations', and 'entities' keys.
        """
        with logfire.span(
            "AnswerSynthesizer.synthesize", query_length=len(query), doc_count=len(documents)
        ):
            context = self._build_context(query, documents, graph_entities)
            answer = await self.llm.invoke(SYNTHESIS_PROMPT.format(context=context, question=query))

        return {
            "answer": answer,
            "citations": self._build_citations(documents),
            "entities": graph_entities or [],
        }

    async def synthesize_stream(
        self,
        query: str,
        documents: list[SearchResult],
        graph_entities: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Stream-token version of ``synthesize``.

        Yields dicts with keys:
        - ``type``: ``"token"`` | ``"citations"`` | ``"done"``
        - ``data``: token text, citation list, or final metadata.
        """
        with logfire.span(
            "AnswerSynthesizer.synthesize_stream",
            query_length=len(query),
            doc_count=len(documents),
        ):
            context = self._build_context(query, documents, graph_entities)
            prompt = SYNTHESIS_PROMPT.format(context=context, question=query)

            full_answer = ""
            async for token in self.llm.stream(prompt):
                full_answer += token
                yield {"type": "token", "data": token}

            citations = self._build_citations(documents)
            yield {"type": "citations", "data": citations}
            yield {
                "type": "done",
                "data": {
                    "answer": full_answer,
                    "citations": citations,
                    "entities": graph_entities or [],
                },
            }


# ---------------------------------------------------------------------------
# Graph-Enhanced Retriever
# ---------------------------------------------------------------------------


class GraphEnhancedRetriever:
    """Combine vector search with knowledge graph traversal for richer context."""

    def __init__(
        self,
        hybrid_search: HybridSearchService,
        multi_hop: MultiHopRetriever,
        synthesizer: AnswerSynthesizer,
        entity_extractor: Any,  # Should implement extract_entities_from_query
        graph_querier: Any,  # Should implement find_by_name, get_entity_with_neighbors
    ) -> None:
        self.hybrid_search = hybrid_search
        self.multi_hop = multi_hop
        self.synthesizer = synthesizer
        self.entity_extractor = entity_extractor
        self.graph_querier = graph_querier

    async def retrieve_and_answer(
        self,
        query: str,
        org_id: UUID,
        *,
        top_k: int = 8,
        use_multi_hop: bool = False,
    ) -> dict[str, Any]:
        """Full pipeline: extract entities → vector search → graph expansion → synthesize."""
        retriever = self.multi_hop if use_multi_hop else self.hybrid_search
        documents = await retriever.search(query, org_id, top_k=top_k)

        graph_entities = []
        if hasattr(self.entity_extractor, "extract_from_query"):
            entity_names = await self.entity_extractor.extract_from_query(query)
            for name in entity_names:
                try:
                    entity = await self.graph_querier.find_by_name(name, org_id)
                    if entity:
                        neighbors = await self.graph_querier.get_entity_with_neighbors(
                            entity.id, org_id, depth=1
                        )
                        graph_entities.append(neighbors)
                except Exception:
                    continue

        return await self.synthesizer.synthesize(query, documents, graph_entities)


# ---------------------------------------------------------------------------
# Query Analytics
# ---------------------------------------------------------------------------


class QueryAnalyticsService:
    """Log queries for analytics and knowledge gap detection."""

    def __init__(self, db_session: Any) -> None:
        self.db = db_session

    async def log_query(
        self,
        user_id: UUID | None,
        org_id: UUID,
        query: str,
        answer: dict[str, Any],
        latency_ms: int,
    ) -> None:
        """Log a query for analytics purposes."""
        citations = answer.get("citations", [])
        has_answer = len(citations) > 0

        from app.repositories import analytics as analytics_repo

        # Log query to database
        await analytics_repo.log_query(
            self.db,
            organization_id=org_id,
            user_id=user_id,
            query_text=query,
            result_count=len(citations),
            response_time_ms=latency_ms,
            has_answer=has_answer,
        )

        if not has_answer:
            logger.info("Knowledge gap detected for org %s: %r", org_id, query[:100])
            # Log knowledge gap event
            await analytics_repo.create_event(
                self.db,
                organization_id=org_id,
                event_type="knowledge_gap",
                actor_user_id=user_id,
                properties={"query": query},
            )
