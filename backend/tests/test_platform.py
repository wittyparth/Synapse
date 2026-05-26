"""Tests for Phase 5 platform services: staleness, analytics, onboarding, webhook dispatcher."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.services.analytics_service import AnalyticsService
from app.services.onboarding_service import OnboardingService
from app.services.staleness_service import StalenessService, compute_staleness_score
from app.services.webhook_dispatcher import WebhookDispatcher, WebhookEventType


class TestStalenessScoring:
    def test_zero_age_is_low_score(self) -> None:
        score = compute_staleness_score(age_days=0)
        assert score < 0.3

    def test_old_document_is_high_score(self) -> None:
        score = compute_staleness_score(age_days=730)
        assert score > 0.4

    def test_contradiction_increases_score(self) -> None:
        base = compute_staleness_score(age_days=180)
        with_contra = compute_staleness_score(age_days=180, has_contradiction=True)
        assert with_contra > base

    def test_score_is_between_zero_and_one(self) -> None:
        for days in [0, 30, 180, 365, 730, 1095]:
            score = compute_staleness_score(age_days=days)
            assert 0.0 <= score <= 1.0, f"Score {score} out of range for {days} days"


class TestStalenessService:
    @pytest.mark.asyncio
    async def test_get_review_raises_not_found(self) -> None:
        from app.core.exceptions import NotFoundError

        with patch("app.repositories.staleness_repo.get_by_id", new=AsyncMock(return_value=None)):
            svc = StalenessService(db=MagicMock())
            with pytest.raises(NotFoundError):
                await svc.get_review(uuid4())

    @pytest.mark.asyncio
    async def test_list_reviews_returns_empty(self) -> None:
        with patch("app.repositories.staleness_repo.get_list", new=AsyncMock(return_value=([], 0))), \
             patch("app.repositories.staleness_repo.get_dashboard", new=AsyncMock(return_value={})):
            svc = StalenessService(db=MagicMock())
            result = await svc.list_reviews(uuid4())
        assert "items" in result
        assert "total" in result


def _make_mock_obj(**kwargs: object) -> MagicMock:
    """Create a MagicMock with the given attributes set."""
    obj = MagicMock()
    for k, v in kwargs.items():
        setattr(obj, k, v)
    return obj


class TestAnalyticsService:
    @pytest.mark.asyncio
    async def test_log_query_returns_id(self) -> None:
        mock_entry = _make_mock_obj(id=uuid4(), has_answer=True)
        with patch("app.repositories.analytics_repo.log_query", new=AsyncMock(return_value=mock_entry)):
            svc = AnalyticsService(db=MagicMock())
            result = await svc.log_query(uuid4(), "test query", result_count=3)
        assert "id" in result

    @pytest.mark.asyncio
    async def test_get_dashboard_returns_keys(self) -> None:
        with patch("app.repositories.analytics_repo.get_event_counts", new=AsyncMock(return_value={})), \
             patch("app.repositories.analytics_repo.get_query_logs", new=AsyncMock(return_value=([], 0))), \
             patch("app.repositories.analytics_repo.get_popular_queries", new=AsyncMock(return_value=[])), \
             patch("app.repositories.analytics_repo.get_zero_result_queries", new=AsyncMock(return_value=[])), \
             patch("app.repositories.analytics_repo.get_response_time_percentiles", new=AsyncMock(return_value={"p50": 10.0, "p95": 50.0, "p99": 100.0})), \
             patch("app.repositories.analytics_repo.get_knowledge_coverage", new=AsyncMock(return_value=0.8)), \
             patch("app.repositories.analytics_repo.get_connector_health", new=AsyncMock(return_value=[])), \
             patch("app.repositories.analytics_repo.get_conflict_resolution_rate", new=AsyncMock(return_value=0.9)), \
             patch("app.repositories.analytics_repo.get_staleness_distribution", new=AsyncMock(return_value={"fresh": 5})), \
             patch("app.repositories.analytics_repo.get_entity_weekly_growth", new=AsyncMock(return_value=[])), \
             patch("app.repositories.analytics_repo.get_decision_weekly_velocity", new=AsyncMock(return_value=[])):
            svc = AnalyticsService(db=MagicMock())
            result = await svc.get_org_dashboard(uuid4())
        assert "queries_30d" in result
        assert "conflict_resolution_rate" in result
        assert "staleness_distribution" in result

    @pytest.mark.asyncio
    async def test_get_knowledge_gaps_returns_list(self) -> None:
        with patch("app.repositories.analytics_repo.get_zero_result_queries", new=AsyncMock(return_value=[])):
            svc = AnalyticsService(db=MagicMock())
            result = await svc.get_knowledge_gaps(uuid4())
        assert "knowledge_gaps" in result

    @pytest.mark.asyncio
    async def test_get_search_insights_returns_data(self) -> None:
        with patch("app.repositories.analytics_repo.get_popular_queries", new=AsyncMock(return_value=[])), \
             patch("app.repositories.analytics_repo.get_search_aggregate", new=AsyncMock(return_value={"zero_result_rate": 0.1, "avg_result_count": 5.2})), \
             patch("app.repositories.analytics_repo.get_most_active_users", new=AsyncMock(return_value=[])), \
             patch("app.repositories.analytics_repo.get_busiest_hours", new=AsyncMock(return_value=[])):
            svc = AnalyticsService(db=MagicMock())
            result = await svc.get_search_insights(uuid4())
        assert "popular_queries" in result
        assert "zero_result_rate" in result
        assert "avg_result_count" in result
        assert "most_active_users" in result
        assert "busiest_hours" in result

    @pytest.mark.asyncio
    async def test_track_event_returns_event_data(self) -> None:
        mock_event = _make_mock_obj(id=uuid4(), event_type="test.event", organization_id=uuid4())
        with patch("app.repositories.analytics_repo.create_event", new=AsyncMock(return_value=mock_event)), \
             patch("app.repositories.analytics_repo.get_event_counts", new=AsyncMock(return_value=[])):
            svc = AnalyticsService(db=MagicMock())
            result = await svc.track_event(uuid4(), "test.event")
        assert result["event_type"] == "test.event"


class TestOnboardingService:
    @pytest.mark.asyncio
    async def test_get_path_raises_not_found(self) -> None:
        from app.core.exceptions import NotFoundError

        with patch("app.repositories.analytics_repo.get_path", new=AsyncMock(return_value=None)):
            svc = OnboardingService(db=MagicMock())
            with pytest.raises(NotFoundError):
                await svc.get_path(uuid4())

    @pytest.mark.asyncio
    async def test_list_paths_returns_empty(self) -> None:
        with patch("app.repositories.analytics_repo.get_paths", new=AsyncMock(return_value=([], 0))):
            svc = OnboardingService(db=MagicMock())
            result = await svc.list_paths(uuid4())
        assert "items" in result


class TestWebhookDispatcher:
    def test_supported_events_includes_conflict(self) -> None:
        dispatcher = WebhookDispatcher(
            webhook_service=AsyncMock(),
            db_session_factory=MagicMock(),
            redis_client=MagicMock()
        )
        events = dispatcher.get_supported_events()
        assert WebhookEventType.CONFLICT_DETECTED in events

    @pytest.mark.asyncio
    async def test_dispatch_returns_int(self) -> None:
        svc = AsyncMock()
        svc.dispatch_event = AsyncMock()
        
        mock_db = AsyncMock()
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = []
        mock_db.execute = AsyncMock(return_value=mock_result)
        
        db_session_factory = MagicMock()
        db_session_factory.return_value.__aenter__.return_value = mock_db
        
        dispatcher = WebhookDispatcher(
            webhook_service=svc,
            db_session_factory=db_session_factory,
            redis_client=MagicMock()
        )
        result = await dispatcher.dispatch("test.event", {"key": "value"})
        assert isinstance(result, int)
