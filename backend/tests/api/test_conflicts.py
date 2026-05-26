"""Tests for conflicts HITL API endpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient

from app.api.deps import get_current_user, resolve_org_id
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


TEST_ORG_ID = UUID("00000000-0000-0000-0000-000000000001")


@pytest.fixture
def mock_user() -> MockUser:
    """Create a mock authenticated user."""
    return MockUser()


@pytest.fixture
def mock_conflict_id() -> UUID:
    return uuid4()


@pytest.fixture
def mock_source_a_id() -> UUID:
    return uuid4()


@pytest.fixture
async def client_with_overrides(
    client: AsyncClient,
    mock_user: MockUser,
    mock_conflict_id: UUID,
    mock_source_a_id: UUID,
    mock_db_session,
) -> AsyncClient:
    """Client with dependencies overridden for conflict testing."""
    # Custom mock execute implementation to handle both org member and conflict query
    async def mock_execute(stmt, *args, **kwargs):
        stmt_str = str(stmt)
        mock_result = MagicMock()
        if "organization_members" in stmt_str.lower() or "organizationmember" in stmt_str.lower():
            mock_member = MagicMock()
            mock_member.role = MagicMock()
            mock_member.role.value = "admin"
            mock_result.scalars.return_value.first.return_value = mock_member
        elif "conflict" in stmt_str.lower():
            mock_conflict = MagicMock()
            mock_conflict.id = mock_conflict_id
            mock_conflict.organization_id = TEST_ORG_ID
            mock_conflict.source_a_id = mock_source_a_id
            mock_conflict.status = "pending_approval"
            mock_result.scalar_one_or_none.return_value = mock_conflict
        return mock_result

    mock_db_session.execute.side_effect = mock_execute
    mock_db_session.scalar.return_value = 0

    app.dependency_overrides[get_current_user] = lambda: mock_user
    app.dependency_overrides[resolve_org_id] = lambda: TEST_ORG_ID
    yield client
    app.dependency_overrides.clear()


@pytest.mark.anyio
@patch("langgraph.checkpoint.postgres.aio.AsyncPostgresSaver.from_conn_string")
@patch("app.services.agents.conflict_detection.ConflictDetectionAgent")
async def test_approve_conflict_success(
    mock_agent_class: MagicMock,
    mock_from_conn_string: MagicMock,
    client_with_overrides: AsyncClient,
    mock_conflict_id: UUID,
    mock_source_a_id: UUID,
) -> None:
    """Test successful approval of a pending conflict."""
    # Setup mocks
    mock_saver = AsyncMock()
    mock_from_conn_string.return_value.__aenter__.return_value = mock_saver

    mock_agent = MagicMock()
    mock_agent.graph = AsyncMock()
    mock_agent.graph.ainvoke = AsyncMock()
    mock_agent_class.return_value = mock_agent

    response = await client_with_overrides.post(
        f"{settings.API_V1_STR}/conflicts/{mock_conflict_id}/approve",
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert "approved" in data["message"]

    # Verify Agent was invoked with Command(resume=True) and correct thread_id
    from langgraph.types import Command
    mock_agent.graph.ainvoke.assert_called_once()
    args, kwargs = mock_agent.graph.ainvoke.call_args
    assert isinstance(args[0], Command)
    assert args[0].resume is True
    assert kwargs["config"]["configurable"]["thread_id"] == str(mock_source_a_id)


@pytest.mark.anyio
@patch("langgraph.checkpoint.postgres.aio.AsyncPostgresSaver.from_conn_string")
@patch("app.services.agents.conflict_detection.ConflictDetectionAgent")
async def test_dismiss_conflict_success(
    mock_agent_class: MagicMock,
    mock_from_conn_string: MagicMock,
    client_with_overrides: AsyncClient,
    mock_conflict_id: UUID,
    mock_source_a_id: UUID,
) -> None:
    """Test successful dismissal of a pending conflict."""
    # Setup mocks
    mock_saver = AsyncMock()
    mock_from_conn_string.return_value.__aenter__.return_value = mock_saver

    mock_agent = MagicMock()
    mock_agent.graph = AsyncMock()
    mock_agent.graph.ainvoke = AsyncMock()
    mock_agent_class.return_value = mock_agent

    response = await client_with_overrides.post(
        f"{settings.API_V1_STR}/conflicts/{mock_conflict_id}/dismiss",
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert "dismissed" in data["message"]

    # Verify Agent was invoked with Command(resume=False) and correct thread_id
    from langgraph.types import Command
    mock_agent.graph.ainvoke.assert_called_once()
    args, kwargs = mock_agent.graph.ainvoke.call_args
    assert isinstance(args[0], Command)
    assert args[0].resume is False
    assert kwargs["config"]["configurable"]["thread_id"] == str(mock_source_a_id)


@pytest.mark.anyio
async def test_check_pending_approval(
    client_with_overrides: AsyncClient,
    mock_conflict_id: UUID,
) -> None:
    """Test check if conflict is pending approval."""
    response = await client_with_overrides.get(
        f"{settings.API_V1_STR}/conflicts/{mock_conflict_id}/pending-approval",
    )

    assert response.status_code == 200
    data = response.json()
    assert data["conflict_id"] == str(mock_conflict_id)
    assert data["status"] == "pending_approval"
    assert data["is_pending"] is True


@pytest.mark.anyio
async def test_conflict_not_found(
    client: AsyncClient,
    mock_user: MockUser,
    mock_db_session,
) -> None:
    """Test 404 returned when conflict does not exist."""
    # Mock membership check to return admin, but conflict query returns None
    async def mock_execute(stmt, *args, **kwargs):
        stmt_str = str(stmt)
        mock_result = MagicMock()
        if "organization_members" in stmt_str.lower() or "organizationmember" in stmt_str.lower():
            mock_member = MagicMock()
            mock_member.role = MagicMock()
            mock_member.role.value = "admin"
            mock_result.scalars.return_value.first.return_value = mock_member
        elif "conflict" in stmt_str.lower():
            mock_result.scalar_one_or_none.return_value = None
        return mock_result

    mock_db_session.execute.side_effect = mock_execute

    app.dependency_overrides[get_current_user] = lambda: mock_user
    app.dependency_overrides[resolve_org_id] = lambda: TEST_ORG_ID

    non_existent_id = uuid4()
    response = await client.post(
        f"{settings.API_V1_STR}/conflicts/{non_existent_id}/approve",
    )

    assert response.status_code == 404
    app.dependency_overrides.clear()
