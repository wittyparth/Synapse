"""Tests for Supervisor, Consolidation, Staleness, and Onboarding agents."""

from __future__ import annotations

from unittest.mock import AsyncMock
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
        llm.invoke = AsyncMock(return_value="query")
        agent = SupervisorAgent(llm=llm)
        result = await agent.route("How does auth work?")
        assert result == "query"

    @pytest.mark.asyncio
    async def test_route_to_conflict(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(return_value="conflict")
        agent = SupervisorAgent(llm=llm)
        result = await agent.route("These two docs contradict")
        assert result == "conflict"

    @pytest.mark.asyncio
    async def test_route_fallback(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(return_value="unknown_category")
        agent = SupervisorAgent(llm=llm)
        result = await agent.route("Something")
        assert result == "query"

    @pytest.mark.asyncio
    async def test_dispatch_returns_agent_name(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(return_value="decision")
        agent = SupervisorAgent(llm=llm)
        result = await agent.dispatch("What was decided?", organization_id=uuid4())
        assert result["agent"] == "decision"
        assert "query" in result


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
    async def test_generate_orientation_with_entities(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(return_value="Welcome to the team!")
        querier = AsyncMock()
        querier.search_by_query = AsyncMock(
            return_value=[{"name": "Auth Service", "entity_type": "service"}]
        )
        agent = OnboardingAgent(llm=llm, graph_querier=querier, db_session=None)
        result = await agent.generate_orientation(
            org_id=uuid4(),
            organization_name="TestOrg",
            role="engineer",
        )
        assert result["entity_count"] > 0
        assert "orientation" in result

    @pytest.mark.asyncio
    async def test_generate_orientation_empty_graph(self) -> None:
        llm = AsyncMock()
        querier = AsyncMock()
        querier.search_by_query = AsyncMock(return_value=[])
        agent = OnboardingAgent(llm=llm, graph_querier=querier, db_session=None)
        result = await agent.generate_orientation(org_id=uuid4())
        assert result["entity_count"] == 0
        assert "being built" in result["orientation"]
