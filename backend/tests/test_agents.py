"""Tests for Supervisor, Consolidation, Staleness, and Onboarding agents."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.services.agents.consolidation import ConsolidationAgent
from app.services.agents.onboarding import OnboardingAgent
from app.services.agents.staleness import StalenessAgent
from app.services.agents.supervisor import SupervisorAgent


class TestSupervisorAgent:
    """Tests for SupervisorAgent routing."""

    @pytest.mark.asyncio
    async def test_route_to_query(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(return_value='{"category": "query", "confidence": 0.9, "reasoning": "factual request"}')
        agent = SupervisorAgent(llm=llm)
        result = await agent.route("How does auth work?")
        assert result.category == "query"
        assert result.confidence == 0.9

    @pytest.mark.asyncio
    async def test_route_to_conflict(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(return_value='{"category": "conflict", "confidence": 0.95, "reasoning": "contradiction found"}')
        agent = SupervisorAgent(llm=llm)
        result = await agent.route("These two docs contradict")
        assert result.category == "conflict"
        assert result.confidence == 0.95

    @pytest.mark.asyncio
    async def test_route_fallback(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(return_value='{"category": "unknown_category", "confidence": 0.9, "reasoning": "fallback"}')
        agent = SupervisorAgent(llm=llm)
        result = await agent.route("Something")
        assert result.category == "query"

    @pytest.mark.asyncio
    async def test_dispatch_returns_agent_name(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(return_value='{"category": "decision", "confidence": 0.9, "reasoning": "decision capture request"}')
        agent = SupervisorAgent(llm=llm)
        result = await agent.dispatch("What was decided?", organization_id=uuid4())
        assert result["agent"] == "decision"
        assert result["confidence"] == 0.9

    @pytest.mark.asyncio
    async def test_dispatch_stream_no_db(self) -> None:
        """dispatch_stream yields a route event + db-missing result when db is None."""
        llm = AsyncMock()
        llm.invoke = AsyncMock(return_value='{"category": "conflict", "confidence": 0.8, "reasoning": "checking conflicts"}')
        agent = SupervisorAgent(llm=llm)
        stream_results = []
        async for chunk in agent.dispatch_stream("Are there conflicts?", organization_id=uuid4()):
            stream_results.append(chunk)
        # First event is always the routing decision
        assert len(stream_results) == 2
        assert stream_results[0]["type"] == "route"
        assert stream_results[1]["type"] == "result"
        assert "database" in stream_results[1]["data"].lower()


class TestConsolidationAgent:
    """Tests for ConsolidationAgent."""

    @pytest.mark.asyncio
    async def test_run_consolidation_returns_status(self) -> None:
        builder = AsyncMock()
        builder.nightly_consolidation = AsyncMock(return_value={"summary": "done"})
        agent = ConsolidationAgent(graph_builder=builder)
        result = await agent.run_consolidation(org_id=uuid4())
        assert result["status"] == "completed"

    @pytest.mark.asyncio
    async def test_run_consolidation_handles_error(self) -> None:
        builder = AsyncMock()
        builder.nightly_consolidation = AsyncMock(side_effect=ValueError("test error"))
        agent = ConsolidationAgent(graph_builder=builder)
        result = await agent.run_consolidation(org_id=uuid4())
        assert result["status"] == "error"


class TestStalenessAgent:
    """Tests for StalenessAgent."""

    @pytest.mark.asyncio
    async def test_check_org_empty(self) -> None:
        doc_repo = AsyncMock()
        doc_repo.get_stale_documents = AsyncMock(return_value=[])
        review_repo = AsyncMock()
        review_repo.create = AsyncMock()
        agent = StalenessAgent(
            document_repo=doc_repo,
            review_repo=review_repo,
            db_session=None,
        )
        result = await agent.check_org(org_id=uuid4())
        assert result["stale_docs_found"] == 0
        assert result["reviews_created"] == 0

    @pytest.mark.asyncio
    async def test_check_org_creates_reviews(self) -> None:
        from datetime import UTC, datetime, timedelta

        doc_repo = AsyncMock()
        doc_repo.get_stale_documents = AsyncMock(
            return_value=[
                {
                    "id": uuid4(),
                    "updated_at": datetime.now(UTC) - timedelta(days=300),
                }
            ]
        )
        review_repo = AsyncMock()
        review_repo.create = AsyncMock()

        agent = StalenessAgent(
            document_repo=doc_repo,
            review_repo=review_repo,
            db_session=None,
        )
        result = await agent.check_org(org_id=uuid4())
        assert result["stale_docs_found"] == 1
        assert result["reviews_created"] == 1


class TestOnboardingAgent:
    """Tests for OnboardingAgent."""

    @pytest.mark.asyncio
    async def test_generate_path_success(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(side_effect=[
            '["Auth", "Database"]',
            '{"role": "engineer", "steps": [{"title": "Auth", "query": "auth", "expected_outcomes": ["auth info"], "relevant_entities": ["AuthService"], "estimated_minutes": 30, "order": 1}], "total_estimated_minutes": 30, "knowledge_domains": ["Auth"]}'
        ])
        db = AsyncMock()
        with patch("app.repositories.entity_repo.search_entities", new=AsyncMock(return_value=([], 0))):
            agent = OnboardingAgent(llm=llm, db_session=db)
            result = await agent.generate_path("engineer", org_id=uuid4())
        assert result.role == "engineer"
        assert len(result.steps) > 0
        assert result.steps[0].title == "Auth"

    @pytest.mark.asyncio
    async def test_ask_returns_answer(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(return_value="Answer. Confidence: 0.95")
        mock_path = MagicMock()
        mock_path.steps = [{"relevant_entities": ["AuthService"]}]
        db = AsyncMock()
        with patch("app.repositories.analytics_repo.get_path", new=AsyncMock(return_value=mock_path)), \
             patch("app.repositories.entity_repo.search_entities", new=AsyncMock(return_value=([], 0))):
            agent = OnboardingAgent(llm=llm, db_session=db)
            result = await agent.ask(uuid4(), "What is the auth method?", org_id=uuid4(), db=db)
        assert "Answer." in result["answer"]
        assert result["confidence"] == 0.95
