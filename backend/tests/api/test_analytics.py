"""Tests for analytics API endpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient

from app.api.deps import get_current_user
from app.core.config import settings
from app.main import app

class MockUser:
    """Mock user for testing."""

    def __init__(self) -> None:
        self.id = uuid4()
        self.email = "test@example.com"
        self.full_name = "Test User"
        self.is_active = True
        self.role = "user"
        self.created_at = datetime.now(UTC)
        self.updated_at = datetime.now(UTC)

@pytest.fixture
def mock_user() -> MockUser:
    return MockUser()

TEST_ORG_ID = UUID("00000000-0000-0000-0000-000000000001")

@pytest.fixture
async def client_with_overrides(
    client: AsyncClient,
    mock_user: MockUser,
    mock_db_session,
) -> AsyncClient:
    """Setup client overrides for analytics api tests."""
    from app.api.deps import resolve_org_id

    # Mock DB execute chain for permissions / org check
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    
    mock_member = MagicMock()
    mock_member.role = MagicMock()
    mock_member.role.value = "admin"
    mock_result.scalars.return_value.first.return_value = mock_member
    
    mock_db_session.execute.return_value = mock_result
    mock_db_session.scalar.return_value = 0

    app.dependency_overrides[get_current_user] = lambda: mock_user
    app.dependency_overrides[resolve_org_id] = lambda: TEST_ORG_ID
    yield client
    app.dependency_overrides.clear()


@pytest.mark.anyio
async def test_get_dashboard(client_with_overrides: AsyncClient) -> None:
    mock_data = {
        "events_30d": 120,
        "queries_30d": 50,
        "queries_without_answers": 5,
        "popular_queries": [{"query_text": "hello", "count": 10}],
        "zero_result_queries": [],
        "avg_response_time_ms": {"p50": 10.0, "p95": 50.0, "p99": 100.0},
        "knowledge_coverage": 0.85,
        "connector_health": [],
        "conflict_resolution_rate": 0.9,
        "staleness_distribution": {"fresh": 5},
        "entity_growth": [],
        "decision_velocity": [],
    }
    with patch("app.services.analytics_service.AnalyticsService.get_org_dashboard", new=AsyncMock(return_value=mock_data)) as mock_svc:
        response = await client_with_overrides.get(f"{settings.API_V1_STR}/analytics/dashboard")
        assert response.status_code == 200
        data = response.json()
        assert data["events_30d"] == 120
        assert data["queries_30d"] == 50
        mock_svc.assert_called_once_with(TEST_ORG_ID)


@pytest.mark.anyio
async def test_get_knowledge_gaps(client_with_overrides: AsyncClient) -> None:
    mock_data = {
        "total_unanswered_queries": 10,
        "knowledge_gaps": [{"topic": "deployment", "query_count": 5, "suggested_action": "review_existing"}]
    }
    with patch("app.services.analytics_service.AnalyticsService.get_knowledge_gaps", new=AsyncMock(return_value=mock_data)) as mock_svc:
        response = await client_with_overrides.get(f"{settings.API_V1_STR}/analytics/gaps")
        assert response.status_code == 200
        data = response.json()
        assert data["total_unanswered_queries"] == 10
        assert data["knowledge_gaps"][0]["topic"] == "deployment"
        mock_svc.assert_called_once_with(TEST_ORG_ID)


@pytest.mark.anyio
async def test_get_query_logs(client_with_overrides: AsyncClient) -> None:
    mock_data = {
        "items": [{"query_text": "hello", "result_count": 5, "created_at": "2026-05-26T23:33:45Z"}],
        "total": 1
    }
    with patch("app.services.analytics_service.AnalyticsService.get_query_logs", new=AsyncMock(return_value=mock_data)) as mock_svc:
        response = await client_with_overrides.get(f"{settings.API_V1_STR}/analytics/queries?skip=0&limit=10")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["query_text"] == "hello"
        mock_svc.assert_called_once_with(TEST_ORG_ID, skip=0, limit=10)


@pytest.mark.anyio
async def test_track_event(client_with_overrides: AsyncClient) -> None:
    mock_data = {"id": str(uuid4()), "event_type": "button_click"}
    with patch("app.services.analytics_service.AnalyticsService.track_event", new=AsyncMock(return_value=mock_data)) as mock_svc:
        response = await client_with_overrides.post(f"{settings.API_V1_STR}/analytics/events?event_type=button_click")
        assert response.status_code == 200
        data = response.json()
        assert data["event_type"] == "button_click"
        mock_svc.assert_called_once()


@pytest.mark.anyio
async def test_get_search_insights(client_with_overrides: AsyncClient) -> None:
    mock_data = {
        "popular_queries": [],
        "zero_result_rate": 0.1,
        "avg_result_count": 5.2,
        "most_active_users": [],
        "busiest_hours": []
    }
    with patch("app.services.analytics_service.AnalyticsService.get_search_insights", new=AsyncMock(return_value=mock_data)) as mock_svc:
        response = await client_with_overrides.get(f"{settings.API_V1_STR}/analytics/insights")
        assert response.status_code == 200
        data = response.json()
        assert data["zero_result_rate"] == 0.1
        assert data["avg_result_count"] == 5.2
        mock_svc.assert_called_once_with(TEST_ORG_ID)
