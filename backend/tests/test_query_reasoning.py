"""Tests for query reasoning services."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.rag.models import SearchResult
from app.services.query_reasoning import (
    AnswerSynthesizer,
    HybridSearchService,
    MultiHopRetriever,
    classify_intent,
)


@pytest.fixture
def mock_llm() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def mock_retrieval() -> AsyncMock:
    svc = AsyncMock()
    svc.retrieve = AsyncMock(return_value=[])
    return svc


@pytest.fixture
def mock_reranker() -> AsyncMock:
    r = AsyncMock()
    r.rerank = AsyncMock(return_value=[])
    return r


class TestIntentClassifier:
    """Tests for query intent classification."""

    @pytest.mark.asyncio
    async def test_classify_semantic(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(return_value="semantic")
        intent = await classify_intent(llm, "What is our philosophy?")
        assert intent == "semantic"

    @pytest.mark.asyncio
    async def test_classify_fallback_to_hybrid(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(return_value="unknown_type")
        intent = await classify_intent(llm, "test")
        assert intent == "hybrid"


class TestHybridSearchService:
    """Tests for HybridSearchService."""

    @pytest.mark.asyncio
    async def test_search_returns_empty_when_no_results(self) -> None:
        service = HybridSearchService(
            retrieval_service=AsyncMock(),
            reranker=AsyncMock(),
        )
        service.retrieval.retrieve = AsyncMock(return_value=[])
        results = await service.search("test", uuid4(), top_k=8)
        assert results == []

    @pytest.mark.asyncio
    async def test_search_reranks_results(self) -> None:
        mock_doc = MagicMock(spec=SearchResult)
        mock_doc.title = "Test Doc"
        mock_doc.content = "Content"
        mock_doc.score = 0.9

        retrieval = AsyncMock()
        retrieval.retrieve = AsyncMock(return_value=[mock_doc])

        reranker = AsyncMock()
        reranker.rerank = AsyncMock(return_value=[mock_doc])

        service = HybridSearchService(
            retrieval_service=retrieval,
            reranker=reranker,
        )
        results = await service.search("test query", uuid4(), top_k=8)
        assert len(results) == 1
        reranker.rerank.assert_called_once()


class TestMultiHopRetriever:
    """Tests for MultiHopRetriever."""

    @pytest.mark.asyncio
    async def test_single_query_passes_through(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(return_value="simple question?")
        hybrid = AsyncMock(spec=HybridSearchService)
        hybrid.search = AsyncMock(return_value=[])
        retriever = MultiHopRetriever(hybrid_search=hybrid, llm=llm)
        results = await retriever.search("simple question?", uuid4(), top_k=5)
        assert results == []


class TestAnswerSynthesizer:
    """Tests for AnswerSynthesizer."""

    @pytest.mark.asyncio
    async def test_synthesize_returns_valid_structure(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(return_value="This is the answer.")
        synth = AnswerSynthesizer(llm=llm)

        mock_doc = MagicMock(spec=SearchResult)
        mock_doc.metadata = {"title": "Deployment Guide", "source_type": "document"}
        mock_doc.content = "We use Kubernetes."
        mock_doc.score = 0.95
        mock_doc.parent_doc_id = "doc-123"

        result = await synth.synthesize("How do we deploy?", [mock_doc])
        assert "answer" in result
        assert "citations" in result
        assert len(result["citations"]) == 1
        assert result["citations"][0]["title"] == "Deployment Guide"

    @pytest.mark.asyncio
    async def test_synthesize_with_graph_entities(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(return_value="Answer with entities.")
        synth = AnswerSynthesizer(llm=llm)

        entities = [
            {"name": "Auth Service", "entity_type": "service", "description": "Handles auth"}
        ]
        result = await synth.synthesize("Test query", [], graph_entities=entities)
        assert len(result["entities"]) == 1
        assert result["entities"][0]["name"] == "Auth Service"

    @pytest.mark.asyncio
    async def test_synthesize_empty_documents(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(return_value="No information available.")
        synth = AnswerSynthesizer(llm=llm)
        result = await synth.synthesize("Unknown topic", [])
        assert result["citations"] == []


class TestQueryAnalyticsService:
    """Tests for QueryAnalyticsService."""

    @pytest.mark.asyncio
    async def test_log_query_success_with_answers(self) -> None:
        from app.services.query_reasoning import QueryAnalyticsService
        from unittest.mock import patch, AsyncMock

        db = MagicMock()
        service = QueryAnalyticsService(db_session=db)

        org_id = uuid4()
        user_id = uuid4()
        query = "how to deploy"
        answer = {"citations": [{"title": "Doc"}]}
        latency = 120

        with patch("app.repositories.analytics.log_query", new_callable=AsyncMock) as mock_log, \
             patch("app.repositories.analytics.create_event", new_callable=AsyncMock) as mock_event:
            await service.log_query(user_id, org_id, query, answer, latency)

            mock_log.assert_called_once_with(
                db,
                organization_id=org_id,
                user_id=user_id,
                query_text=query,
                result_count=1,
                response_time_ms=latency,
                has_answer=True,
            )
            mock_event.assert_not_called()

    @pytest.mark.asyncio
    async def test_log_query_knowledge_gap(self) -> None:
        from app.services.query_reasoning import QueryAnalyticsService
        from unittest.mock import patch, AsyncMock

        db = MagicMock()
        service = QueryAnalyticsService(db_session=db)

        org_id = uuid4()
        user_id = uuid4()
        query = "what is the meaning of life"
        answer = {"citations": []}
        latency = 80

        with patch("app.repositories.analytics.log_query", new_callable=AsyncMock) as mock_log, \
             patch("app.repositories.analytics.create_event", new_callable=AsyncMock) as mock_event:
            await service.log_query(user_id, org_id, query, answer, latency)

            mock_log.assert_called_once_with(
                db,
                organization_id=org_id,
                user_id=user_id,
                query_text=query,
                result_count=0,
                response_time_ms=latency,
                has_answer=False,
            )
            mock_event.assert_called_once_with(
                db,
                organization_id=org_id,
                event_type="knowledge_gap",
                actor_user_id=user_id,
                properties={"query": query},
            )

