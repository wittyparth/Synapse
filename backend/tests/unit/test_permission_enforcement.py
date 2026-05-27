"""Tests verifying that onboarding, staleness, and analytics endpoints enforce RBAC permissions correctly."""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4
from datetime import datetime, UTC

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
async def client_with_viewer_role(
    client: AsyncClient,
    mock_user: MockUser,
    mock_db_session,
) -> AsyncClient:
    """Setup client overrides where user has VIEWER role in the organization."""
    from app.api.deps import resolve_org_id

    # Mock DB execute chain for permissions / org check to return "viewer" role
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    
    mock_member = MagicMock()
    mock_member.role = MagicMock()
    mock_member.role.value = "viewer"  # VIEWER role!
    mock_result.scalars.return_value.first.return_value = mock_member
    
    mock_db_session.execute.return_value = mock_result
    mock_db_session.scalar.return_value = 0

    app.dependency_overrides[get_current_user] = lambda: mock_user
    app.dependency_overrides[resolve_org_id] = lambda: TEST_ORG_ID
    yield client
    app.dependency_overrides.clear()


@pytest.mark.anyio
async def test_analytics_endpoints_reject_viewer(client_with_viewer_role: AsyncClient) -> None:
    """Under the new RBAC matrix, viewers cannot read analytics. Endpoints should return 403."""
    endpoints = [
        ("GET", "/analytics/dashboard"),
        ("GET", "/analytics/gaps"),
        ("GET", "/analytics/queries"),
        ("POST", "/analytics/events?event_type=test"),
        ("GET", "/analytics/insights"),
    ]
    for method, path in endpoints:
        if method == "GET":
            response = await client_with_viewer_role.get(f"{settings.API_V1_STR}{path}")
        else:
            response = await client_with_viewer_role.post(f"{settings.API_V1_STR}{path}")
        
        assert response.status_code == 403, f"Expected 403 for {method} {path}, got {response.status_code}"
        assert "does not have permission to read analytics" in response.json()["detail"]


@pytest.mark.anyio
async def test_onboarding_endpoints_reject_viewer(client_with_viewer_role: AsyncClient) -> None:
    """Under the new RBAC matrix, viewers cannot view/generate onboarding paths."""
    # List onboarding paths
    response = await client_with_viewer_role.get(f"{settings.API_V1_STR}/onboarding")
    assert response.status_code == 403
    assert "does not have permission to read onboarding" in response.json()["detail"]

    # Generate onboarding path
    response = await client_with_viewer_role.post(f"{settings.API_V1_STR}/onboarding/generate?role=developer")
    assert response.status_code == 403
    assert "does not have permission to generate onboarding" in response.json()["detail"]


@pytest.mark.anyio
async def test_staleness_scan_rejects_viewer(client_with_viewer_role: AsyncClient) -> None:
    """Viewers cannot trigger a staleness scan (requires update)."""
    response = await client_with_viewer_role.post(f"{settings.API_V1_STR}/staleness/scan")
    assert response.status_code == 403
    assert "does not have permission to update staleness_review" in response.json()["detail"]


@pytest.mark.anyio
async def test_staleness_read_allowed_for_viewer(client_with_viewer_role: AsyncClient) -> None:
    """Viewers are allowed to view staleness reviews and dashboards."""
    # Mock staleness list/dashboard return values
    mock_reviews = {"items": [], "total": 0}
    mock_dashboard = {"fresh": 0, "aging": 0, "stale": 0, "critical": 0}

    with patch("app.services.staleness_service.StalenessService.list_reviews", new=AsyncMock(return_value=mock_reviews)), \
         patch("app.services.staleness_service.StalenessService.dashboard", new=AsyncMock(return_value=mock_dashboard)):
        
        response = await client_with_viewer_role.get(f"{settings.API_V1_STR}/staleness")
        assert response.status_code == 200

        response = await client_with_viewer_role.get(f"{settings.API_V1_STR}/staleness/dashboard")
        assert response.status_code == 200
