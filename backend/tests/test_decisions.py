"""Tests for decision memory (repositories + service + extractor)."""

from __future__ import annotations

from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.repositories.decision import (
    create,
    get_by_id,
    get_list,
    get_timeline,
    search,
    update,
)
from app.schemas.decision import (
    DecisionCreate,
    DecisionUpdate,
)
from app.services.agents.decision_extractor import DecisionExtractorAgent
from app.services.decision import DecisionService

# ---------------------------------------------------------------------------
# Decision Repository Tests
# ---------------------------------------------------------------------------


class TestDecisionRepo:
    """Tests for decision repository functions."""

    @pytest.mark.asyncio
    async def test_get_by_id_returns_none_for_missing(self) -> None:
        db = AsyncMock(spec=AsyncSession)
        db.get = AsyncMock(return_value=None)
        result = await get_by_id(db, uuid4())
        assert result is None

    @pytest.mark.asyncio
    async def test_create_and_read(self) -> None:
        db = AsyncMock(spec=AsyncSession)
        org_id = uuid4()
        mock_decision = MagicMock()
        mock_decision.id = uuid4()
        mock_decision.title = "Use PostgreSQL"
        mock_decision.organization_id = org_id
        db.add = MagicMock()
        db.flush = AsyncMock()
        db.refresh = AsyncMock()

        with patch("app.repositories.decision.Decision", return_value=mock_decision):
            result = await create(
                db,
                organization_id=org_id,
                title="Use PostgreSQL",
                status="active",
            )
            assert result.title == "Use PostgreSQL"

    @pytest.mark.asyncio
    async def test_get_list_returns_paginated(self) -> None:
        db = AsyncMock(spec=AsyncSession)
        db.scalar = AsyncMock(return_value=2)
        mock_result = MagicMock()
        mock_result.scalars.return_value.all = AsyncMock(return_value=[MagicMock(), MagicMock()])
        db.execute = AsyncMock(return_value=mock_result)

        decisions, total = await get_list(db, uuid4(), skip=0, limit=50)
        assert total == 2
        assert len(decisions) == 2

    @pytest.mark.asyncio
    async def test_update_decision(self) -> None:
        db = AsyncMock(spec=AsyncSession)
        decision = MagicMock()
        decision.status = "active"
        data = DecisionUpdate(status="implemented")
        result = await update(db, decision, data)
        assert result.status == "implemented"

    @pytest.mark.asyncio
    async def test_search_by_query(self) -> None:
        db = AsyncMock(spec=AsyncSession)
        db.scalar = AsyncMock(return_value=1)
        mock_result = MagicMock()
        mock_result.scalars.return_value.all = AsyncMock(return_value=[MagicMock()])
        db.execute = AsyncMock(return_value=mock_result)

        results, total = await search(db, uuid4(), query="postgres", skip=0, limit=50)
        assert total == 1
        assert len(results) == 1

    @pytest.mark.asyncio
    async def test_get_timeline(self) -> None:
        db = AsyncMock(spec=AsyncSession)
        mock_row = MagicMock()
        mock_row.id = uuid4()
        mock_row.title = "Test Decision"
        mock_row.decision_type = "architectural"
        mock_row.decided_at = date(2026, 1, 15)
        mock_row.status = "active"
        mock_row.chosen_option = "PostgreSQL"
        mock_result = MagicMock()
        mock_result.fetchall.return_value = [mock_row]
        db.execute = AsyncMock(return_value=mock_result)

        timeline = await get_timeline(db, uuid4())
        assert len(timeline) == 1
        assert timeline[0]["title"] == "Test Decision"
        assert timeline[0]["chosen_option"] == "PostgreSQL"


# ---------------------------------------------------------------------------
# Decision Service Tests
# ---------------------------------------------------------------------------


class TestDecisionService:
    """Tests for DecisionService."""

    @pytest.mark.asyncio
    async def test_get_raises_not_found(self) -> None:
        db = AsyncMock(spec=AsyncSession)
        db.get = AsyncMock(return_value=None)
        service = DecisionService(db)
        with pytest.raises(NotFoundError):
            await service.get(uuid4())

    @pytest.mark.asyncio
    async def test_create_decision(self) -> None:
        db = AsyncMock(spec=AsyncSession)
        db.add = MagicMock()
        db.flush = AsyncMock()
        db.refresh = AsyncMock()
        service = DecisionService(db)
        org_id = uuid4()
        data = DecisionCreate(
            organization_id=org_id,
            title="Use PostgreSQL",
            status="active",
        )
        with patch("app.repositories.decision.Decision") as mock_cls:
            mock_decision = MagicMock()
            mock_decision.id = uuid4()
            mock_decision.title = "Use PostgreSQL"
            mock_decision.organization_id = org_id
            mock_cls.return_value = mock_decision

            result = await service.create(data, user_id=uuid4())
            assert result.title == "Use PostgreSQL"

    @pytest.mark.asyncio
    async def test_delete_decision(self) -> None:
        db = AsyncMock(spec=AsyncSession)
        mock_decision = MagicMock()
        db.get = AsyncMock(return_value=mock_decision)
        db.delete = AsyncMock()
        db.flush = AsyncMock()
        service = DecisionService(db)

        await service.delete(uuid4())
        db.delete.assert_called_once_with(mock_decision)

    @pytest.mark.asyncio
    async def test_search_decisions(self) -> None:
        db = AsyncMock(spec=AsyncSession)
        db.scalar = AsyncMock(return_value=0)
        mock_result = MagicMock()
        mock_result.scalars.return_value.all = AsyncMock(return_value=[])
        db.execute = AsyncMock(return_value=mock_result)
        service = DecisionService(db)

        results, total = await service.search(uuid4(), query="test")
        assert total == 0
        assert results == []


# ---------------------------------------------------------------------------
# Decision Extractor Agent Tests
# ---------------------------------------------------------------------------


class TestDecisionExtractorAgent:
    """Tests for DecisionExtractorAgent."""

    @pytest.mark.asyncio
    async def test_extract_returns_decisions(self) -> None:
        mock_llm = AsyncMock()
        mock_llm.invoke = AsyncMock(
            return_value='[{"title": "Use PostgreSQL", "description": "Switch to PostgreSQL"}]'
        )
        agent = DecisionExtractorAgent(llm=mock_llm)
        doc_id = uuid4()
        decisions = await agent.extract("Some text about a decision", doc_id)
        assert len(decisions) == 1
        assert decisions[0]["title"] == "Use PostgreSQL"
        assert decisions[0]["source_document_ids"] == [str(doc_id)]

    @pytest.mark.asyncio
    async def test_extract_handles_invalid_json(self) -> None:
        mock_llm = AsyncMock()
        mock_llm.invoke = AsyncMock(return_value="not json at all")
        agent = DecisionExtractorAgent(llm=mock_llm)
        decisions = await agent.extract("text", uuid4())
        assert decisions == []

    @pytest.mark.asyncio
    async def test_extract_truncates_long_content(self) -> None:
        mock_llm = AsyncMock()
        mock_llm.invoke = AsyncMock(return_value='[{"title": "Test"}]')
        agent = DecisionExtractorAgent(llm=mock_llm)
        long_text = "x" * 10000
        await agent.extract(long_text, uuid4())
        # Should have called with truncated text (6000 chars)
        call_prompt = mock_llm.invoke.call_args[0][0]
        assert "x" * 6000 in call_prompt
        assert "x" * 6001 not in call_prompt


# ---------------------------------------------------------------------------
# Conflict Repository Tests
# ---------------------------------------------------------------------------


class TestConflictRepo:
    """Tests for conflict repository functions."""

    @pytest.mark.asyncio
    async def test_create_conflict(self) -> None:
        db = AsyncMock(spec=AsyncSession)
        org_id = uuid4()
        mock_conflict = MagicMock()
        mock_conflict.id = uuid4()
        mock_conflict.severity = "high"
        mock_conflict.status = "open"
        db.add = MagicMock()
        db.flush = AsyncMock()
        db.refresh = AsyncMock()

        with patch("app.repositories.conflict.Conflict") as mock_cls:
            mock_cls.return_value = mock_conflict
            from app.repositories.conflict import create as create_conflict

            result = await create_conflict(
                db,
                organization_id=org_id,
                title="Test conflict",
                severity="high",
            )
            assert result.severity == "high"

    @pytest.mark.asyncio
    async def test_get_dashboard(self) -> None:
        db = AsyncMock(spec=AsyncSession)
        db.scalar = AsyncMock(side_effect=[10, 3, 1])
        from app.repositories.conflict import get_dashboard

        stats = await get_dashboard(db, uuid4())
        assert stats["total"] == 10
        assert stats["open"] == 3
        assert stats["critical"] == 1
