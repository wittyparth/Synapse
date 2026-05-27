"""Tests verifying the search improvements (semantic suggests, hybrid/KG related documents, and query logging)."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4
from datetime import datetime, UTC

import pytest
from httpx import AsyncClient

from app.api.deps import get_current_user, get_retrieval_service, get_llm_client
from app.core.config import settings
from app.db.models.rag_document import RAGDocument
from app.db.models.analytics import SearchQueryLog
from app.db.models.entity import GraphEntity
from app.main import app


class MockUser:
    """Mock user for testing."""
    def __init__(self) -> None:
        self.id = uuid4()
        self.email = "test@example.com"
        self.full_name = "Test User"
        self.is_active = True
        self.role = "user"


@pytest.fixture
def mock_user() -> MockUser:
    return MockUser()


TEST_ORG_ID = UUID("00000000-0000-0000-0000-000000000001")


class MockQdrantPoint:
    def __init__(self, name: str, doc_id: str | None = None, score: float = 0.9):
        self.payload = {"name": name, "parent_doc_id": doc_id, "metadata": {"filename": name}}
        self.vector = {"dense": [0.1] * 1536}
        self.score = score
        self.id = str(uuid4())


@pytest.fixture
def mock_vector_store() -> MagicMock:
    """Mock Qdrant vector store."""
    mock_client = MagicMock()
    mock_client.search = AsyncMock(return_value=[])
    mock_client.scroll = AsyncMock(return_value=([], None))

    mock_vs = MagicMock()
    mock_vs.client = mock_client
    return mock_vs


@pytest.fixture
async def client_with_search_overrides(
    client: AsyncClient,
    mock_user: MockUser,
    mock_db_session,
    mock_vector_store: MagicMock,
) -> AsyncClient:
    """Setup client overrides for search tests."""
    from app.api.deps import resolve_org_id, get_embedding_service, get_vectorstore

    # Mock DB execute chain for permissions / org check to return "admin" role
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = MagicMock()
    
    mock_member = MagicMock()
    mock_member.role = MagicMock()
    mock_member.role.value = "admin"
    mock_result.scalars.return_value.first.return_value = mock_member
    
    # Empty entities by default
    mock_result.scalars.return_value.all.return_value = []
    
    mock_db_session.execute.return_value = mock_result
    mock_db_session.scalar.return_value = 0
    mock_db_session.add = MagicMock()

    # Mock Embedder
    mock_embedder = MagicMock()
    mock_embedder.embed_query.return_value = [0.1] * 1536

    app.dependency_overrides[get_current_user] = lambda: mock_user
    app.dependency_overrides[resolve_org_id] = lambda: TEST_ORG_ID
    app.dependency_overrides[get_embedding_service] = lambda: mock_embedder
    app.dependency_overrides[get_vectorstore] = lambda: mock_vector_store
    yield client
    app.dependency_overrides.clear()


@pytest.mark.anyio
async def test_suggest_semantic_and_database(
    client_with_search_overrides: AsyncClient,
    mock_db_session,
    mock_vector_store: MagicMock,
) -> None:
    """Suggestions endpoint should query Qdrant for semantic suggestions and merge with DB results."""
    # Mock Qdrant returning one hit
    mock_vector_store.client.search.return_value = [MockQdrantPoint("SemanticSuggestion")]

    # Mock DB execute via statement routing to handle permission check + suggestions query
    mock_member = MagicMock()
    mock_member.role.value = "admin"

    def db_execute_side_effect(stmt, *args, **kwargs):
        stmt_str = str(stmt).lower()
        res = MagicMock()
        if "organization_member" in stmt_str:
            res.scalars.return_value.first.return_value = mock_member
        elif "rag_document" in stmt_str:
            res.scalars.return_value.all.return_value = ["DBSuggestion.pdf"]
        else:
            res.scalars.return_value.all.return_value = []
        return res
    mock_db_session.execute.side_effect = db_execute_side_effect

    response = await client_with_search_overrides.get(
        f"{settings.API_V1_STR}/search/suggest",
        params={"q": "test_query"},
    )
    assert response.status_code == 200
    data = response.json()
    assert "suggestions" in data
    # Should include both semantic and DB keyword matches
    assert "SemanticSuggestion" in data["suggestions"]
    assert "DBSuggestion.pdf" in data["suggestions"]


@pytest.mark.anyio
async def test_related_documents_semantic_and_graph(
    client_with_search_overrides: AsyncClient,
    mock_db_session,
    mock_vector_store: MagicMock,
) -> None:
    """Related documents endpoint should average target doc chunks, query Qdrant, query KG, and fuse results."""
    doc_id = uuid4()
    related_doc_id = uuid4()

    # Mock DB fetching RAGDocument
    target_doc = RAGDocument(id=doc_id, filename="SourceDoc.pdf", filesize=100, filetype="pdf", collection_name="test")
    related_doc = RAGDocument(id=related_doc_id, filename="GraphRelatedDoc.pdf", filesize=200, filetype="pdf", collection_name="test")

    def mock_db_get(model, pk):
        if pk == doc_id:
            return target_doc
        if pk == related_doc_id:
            return related_doc
        return None
    mock_db_session.get.side_effect = mock_db_get

    # 1. Target chunks scrolled from Qdrant
    mock_vector_store.client.scroll.return_value = ([MockQdrantPoint("chunk1", str(doc_id))], None)

    # 2. Similar docs found in Qdrant semantic search
    sem_doc_id = uuid4()
    mock_vector_store.client.search.return_value = [MockQdrantPoint("SemDoc.pdf", str(sem_doc_id), score=0.88)]

    # 3. Mock KG traversal executing queries via statement routing side effect
    mock_member = MagicMock()
    mock_member.role.value = "admin"

    mock_entity = GraphEntity(
        id=uuid4(),
        organization_id=TEST_ORG_ID,
        name="Test Entity",
        entity_type="concept",
        source_document_ids=[str(related_doc_id)],
        is_current=True
    )

    def db_execute_side_effect(stmt, *args, **kwargs):
        stmt_str = str(stmt).lower()
        res = MagicMock()
        if "organization_member" in stmt_str:
            res.scalars.return_value.first.return_value = mock_member
        elif "graph_entities" in stmt_str:
            res.scalars.return_value.all.return_value = [mock_entity]
        elif "graph_relationships" in stmt_str:
            res.scalars.return_value.all.return_value = []
        elif "rag_documents" in stmt_str or "rag_document" in stmt_str:
            res.scalars.return_value.all.return_value = [related_doc]
        else:
            res.scalars.return_value.all.return_value = []
        return res
    mock_db_session.execute.side_effect = db_execute_side_effect

    response = await client_with_search_overrides.post(
        f"{settings.API_V1_STR}/search/related",
        json={"document_id": str(doc_id), "limit": 5},
    )
    assert response.status_code == 200
    data = response.json()
    assert "items" in data
    assert len(data["items"]) > 0
    filenames = [x["title"] for x in data["items"]]
    assert "SemDoc.pdf" in filenames
    assert "GraphRelatedDoc.pdf" in filenames


@pytest.mark.anyio
async def test_ask_logs_query_to_db(client_with_search_overrides: AsyncClient, mock_db_session) -> None:
    """Asking a question should log the query to SearchQueryLog table."""
    # Mock retrieval service
    mock_retrieval = MagicMock()
    mock_retrieval.retrieve = AsyncMock(return_value=[])
    
    # Mock LLM Client
    mock_llm = AsyncMock()
    mock_llm.invoke.return_value = "Factual synthesis"

    from app.api.deps import get_retrieval_service, get_llm_client
    app.dependency_overrides[get_retrieval_service] = lambda: mock_retrieval
    app.dependency_overrides[get_llm_client] = lambda: mock_llm

    response = await client_with_search_overrides.post(
        f"{settings.API_V1_STR}/search/ask",
        json={"query": "test query logging question"},
    )
    assert response.status_code == 200
    
    db_adds = [args[0] for args, kwargs in mock_db_session.add.call_args_list]
    log_entries = [x for x in db_adds if isinstance(x, SearchQueryLog)]
    assert len(log_entries) == 1
    assert log_entries[0].query_text == "test query logging question"
    assert log_entries[0].organization_id == TEST_ORG_ID
