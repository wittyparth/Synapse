"""Tests for search / query reasoning API endpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient

from app.api.deps import get_current_user, get_llm_client, get_retrieval_service
from app.core.config import settings
from app.db.models.rag_document import RAGDocument
from app.main import app
from app.rag.models import SearchResult


class MockUser:
    """Mock user for testing."""

    def __init__(self) -> None:
        self.id = uuid4()
        self.email = "test@example.com"
        self.full_name = "Test User"
        self.is_active = True
        self.role = "user"
        self.hashed_password = "hashed"
        self.avatar_url = None
        self.created_at = datetime.now(UTC)
        self.updated_at = datetime.now(UTC)


@pytest.fixture
def mock_llm() -> AsyncMock:
    """Mock LLM client."""
    llm = AsyncMock()
    llm.invoke = AsyncMock(return_value="This is a synthesized answer with citations.")

    async def mock_stream(prompt: str):
        for token in ["This", " is", " a", " synthesized", " answer", " with", " citations."]:
            yield token

    llm.stream = mock_stream
    return llm


@pytest.fixture
def mock_search_result() -> SearchResult:
    """Mock a single search result."""
    return SearchResult(
        content="This is a test document content for retrieval.",
        score=0.95,
        metadata={
            "title": "Test Document",
            "filename": "test_doc.pdf",
            "source_type": "manual",
        },
        parent_doc_id=str(uuid4()),
    )


@pytest.fixture
def mock_retrieval(mock_search_result: SearchResult) -> MagicMock:
    """Mock retrieval service."""
    svc = MagicMock()
    svc.retrieve = AsyncMock(return_value=[mock_search_result])
    svc.rerank_service = MagicMock()
    svc.rerank_service.rerank = AsyncMock(return_value=[mock_search_result])
    return svc


@pytest.fixture
def mock_user() -> MockUser:
    """Create a mock authenticated user."""
    return MockUser()


TEST_ORG_ID = UUID("00000000-0000-0000-0000-000000000001")


@pytest.fixture
async def client_with_overrides(
    client: AsyncClient,
    mock_retrieval: MagicMock,
    mock_llm: AsyncMock,
    mock_user: MockUser,
    mock_db_session,
) -> AsyncClient:
    """Client with all search-related dependencies overridden.

    Overrides resolve_org_id so the route handler gets a fixed org_id
    without needing the DB.  Configures the mock DB session to pass the
    org-membership check and return empty entity results.
    """
    from app.api.deps import resolve_org_id

    # Mock the execute() chain used by require_permission / _validate_org_access:
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    
    # Mock for get_user_org_role
    mock_member = MagicMock()
    mock_member.role = MagicMock()
    mock_member.role.value = "admin"
    mock_result.scalars.return_value.first.return_value = mock_member
    
    mock_db_session.execute.return_value = mock_result
    mock_db_session.scalar.return_value = 0

    app.dependency_overrides[get_current_user] = lambda: mock_user
    app.dependency_overrides[get_retrieval_service] = lambda: mock_retrieval
    app.dependency_overrides[get_llm_client] = lambda: mock_llm
    app.dependency_overrides[resolve_org_id] = lambda: TEST_ORG_ID
    yield client
    app.dependency_overrides.clear()


class TestAskEndpoint:
    """Tests for POST /search/ask."""

    @pytest.mark.anyio
    async def test_ask_returns_llm_synthesized_answer(
        self,
        client_with_overrides: AsyncClient,
        mock_retrieval: MagicMock,
        mock_llm: AsyncMock,
    ) -> None:
        """Test that /ask returns LLM-synthesized answer with citations."""
        response = await client_with_overrides.post(
            f"{settings.API_V1_STR}/search/ask",
            json={"query": "How does deployment work?"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["query"] == "How does deployment work?"
        assert "answer" in data
        assert len(data["citations"]) > 0
        assert data["citations"][0]["title"] == "Test Document"
        mock_retrieval.retrieve.assert_called_once()
        assert mock_llm.invoke.call_count == 2

    @pytest.mark.anyio
    async def test_ask_empty_search_results(
        self,
        client_with_overrides: AsyncClient,
        mock_retrieval: MagicMock,
    ) -> None:
        """Test /ask when no documents are found."""
        mock_retrieval.retrieve = AsyncMock(return_value=[])
        response = await client_with_overrides.post(
            f"{settings.API_V1_STR}/search/ask",
            json={"query": "something completely unknown"},
        )
        assert response.status_code == 200
        data = response.json()
        assert "answer" in data
        assert data["citations"] == []

    @pytest.mark.anyio
    async def test_ask_validates_query_length(self, client_with_overrides: AsyncClient) -> None:
        """Test that /ask rejects empty queries."""
        response = await client_with_overrides.post(
            f"{settings.API_V1_STR}/search/ask",
            json={"query": ""},
        )
        assert response.status_code == 422

    @pytest.mark.anyio
    async def test_ask_returns_entities(
        self,
        client_with_overrides: AsyncClient,
    ) -> None:
        """Test that /ask includes knowledge graph entities in response."""
        response = await client_with_overrides.post(
            f"{settings.API_V1_STR}/search/ask",
            json={"query": "auth system"},
        )
        assert response.status_code == 200
        data = response.json()
        # Entities may be empty if no matches in mock DB, but field must exist
        assert "entities" in data
        assert isinstance(data["entities"], list)

    @pytest.mark.anyio
    async def test_ask_without_auth_returns_401(self, client: AsyncClient) -> None:
        """Test that /ask requires authentication."""
        app.dependency_overrides.clear()
        response = await client.post(
            f"{settings.API_V1_STR}/search/ask",
            json={"query": "test"},
        )
        assert response.status_code == 401


class TestSuggestEndpoint:
    """Tests for GET /search/suggest."""

    @pytest.mark.anyio
    async def test_suggest_returns_list(self, client_with_overrides: AsyncClient) -> None:
        """Test that /suggest returns a list of suggestions."""
        response = await client_with_overrides.get(
            f"{settings.API_V1_STR}/search/suggest",
            params={"q": "test"},
        )
        assert response.status_code == 200
        data = response.json()
        assert "suggestions" in data
        assert isinstance(data["suggestions"], list)


class TestRelatedEndpoint:
    """Tests for POST /search/related."""

    @pytest.mark.anyio
    async def test_related_with_invalid_doc_returns_404(
        self,
        client_with_overrides: AsyncClient,
        mock_db_session,
    ) -> None:
        """Test that /related returns 404 for non-existent document."""
        mock_db_session.get.return_value = None
        response = await client_with_overrides.post(
            f"{settings.API_V1_STR}/search/related",
            json={"document_id": str(uuid4()), "limit": 5},
        )
        assert response.status_code == 404

    @pytest.mark.anyio
    async def test_related_validates_limit_range(self, client_with_overrides: AsyncClient) -> None:
        """Test that /related rejects out-of-range limit."""
        response = await client_with_overrides.post(
            f"{settings.API_V1_STR}/search/related",
            json={"document_id": str(uuid4()), "limit": 100},
        )
        assert response.status_code == 422


class TestStreamEndpoint:
    """Tests for POST /search/ask/stream."""

    @pytest.mark.anyio
    async def test_stream_returns_synthesis_stream(self, client_with_overrides: AsyncClient) -> None:
        """Test that /ask/stream returns SSE streaming events."""
        response = await client_with_overrides.post(
            f"{settings.API_V1_STR}/search/ask/stream",
            json={"query": "test"},
        )
        assert response.status_code == 200

        lines = []
        async for line in response.aiter_lines():
            if line.strip():
                lines.append(line)

        # Verify we received tokens and citations events
        assert any("event: token" in l for l in lines)
        assert any("event: citations" in l for l in lines)
        assert any("event: done" in l for l in lines)
