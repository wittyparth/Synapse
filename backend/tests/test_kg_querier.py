"""Tests for knowledge graph query service."""

from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest

from app.core.exceptions import NotFoundError
from app.services.knowledge_graph.querier import GraphQuerier


@pytest.fixture
def mock_db() -> AsyncMock:
    db = AsyncMock()
    from unittest.mock import MagicMock
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    db.execute = AsyncMock(return_value=mock_result)
    return db


@pytest.fixture
def org_id() -> UUID:
    return uuid4()


@pytest.fixture
def entity_id() -> UUID:
    return uuid4()


@pytest.fixture
def querier(mock_db: AsyncMock) -> GraphQuerier:
    return GraphQuerier(mock_db)


class TestGraphQuerier:
    """Tests for GraphQuerier."""

    @pytest.mark.asyncio
    async def test_get_entity_not_found_raises(
        self, querier: GraphQuerier, entity_id: UUID, org_id: UUID
    ) -> None:
        """When entity is not found, raises NotFoundError."""
        with patch("app.services.knowledge_graph.querier.entity_repo") as mock_entity_repo:
            mock_entity_repo.get_current_entity_by_id = AsyncMock(return_value=None)
            with pytest.raises(NotFoundError):
                await querier.get_entity_with_neighbors(entity_id, org_id, depth=2)

    @pytest.mark.asyncio
    async def test_search_by_query_returns_list(self, querier: GraphQuerier, org_id: UUID) -> None:
        """Search returns empty list when no entities match."""
        with patch("app.services.knowledge_graph.querier.entity_repo") as mock_entity_repo:
            mock_entity_repo.search_entities = AsyncMock(return_value=([], 0))
            results = await querier.search_by_query("nonexistent", org_id)
            assert isinstance(results, list)

    @pytest.mark.asyncio
    async def test_search_with_entity_type_filter(
        self, querier: GraphQuerier, org_id: UUID
    ) -> None:
        """Search filters by entity type."""
        with patch("app.services.knowledge_graph.querier.entity_repo") as mock_entity_repo:
            mock_entity_repo.search_entities = AsyncMock(return_value=([], 0))
            results = await querier.search_by_query(
                "test", org_id, entity_types=["decision"], limit=10
            )
            assert isinstance(results, list)

    def test_init_with_db(self, mock_db: AsyncMock) -> None:
        """Querier should accept a db session."""
        q = GraphQuerier(mock_db)
        assert q.db is mock_db

    @pytest.mark.asyncio
    async def test_find_path_returns_none_for_unconnected(
        self, querier: GraphQuerier, org_id: UUID
    ) -> None:
        """find_path returns None when no path exists."""
        source = uuid4()
        target = uuid4()
        with patch("app.services.knowledge_graph.querier.entity_repo") as mock_entity_repo:
            mock_entity_repo.find_shortest_path = AsyncMock(return_value=None)
            result = await querier.find_path(source, target, org_id)
            assert result is None

    @pytest.mark.asyncio
    async def test_get_entity_timeline_not_found(
        self, querier: GraphQuerier, entity_id: UUID, org_id: UUID
    ) -> None:
        """get_entity_timeline raises NotFoundError for unknown entity."""
        with patch("app.services.knowledge_graph.querier.entity_repo") as mock_entity_repo:
            mock_entity_repo.get_entity_versions = AsyncMock(return_value=[])
            with pytest.raises(NotFoundError):
                await querier.get_entity_timeline(entity_id, org_id)

    @pytest.mark.asyncio
    async def test_search_by_query_true_hybrid_rrf(self) -> None:
        """GraphQuerier.search_by_query runs true hybrid search with RRF scoring."""
        from app.services.knowledge_graph.querier import GraphQuerier
        from app.db.models.entity import GraphEntity
        from unittest.mock import MagicMock

        mock_db = AsyncMock()
        
        # Setup mock entity lists
        ent1 = MagicMock(sa_instance_state=None)
        ent1.id = uuid4()
        ent1.name = "Alice Johnson"
        ent1.entity_type = "person"
        ent1.description = "Engineer"
        ent1.normalized_name = "alice johnson"
        ent1.properties = {}
        ent1.source_document_ids = []
        ent1.extraction_confidence = 0.9
        ent1.version = 1
        ent1.is_current = True
        ent1.valid_from = None
        ent1.valid_until = None
        ent1.created_at = None
        ent1.updated_at = None

        ent2 = MagicMock(sa_instance_state=None)
        ent2.id = uuid4()
        ent2.name = "Bob Smith"
        ent2.entity_type = "person"
        ent2.description = "Designer"
        ent2.normalized_name = "bob smith"
        ent2.properties = {}
        ent2.source_document_ids = []
        ent2.extraction_confidence = 0.8
        ent2.version = 1
        ent2.is_current = True
        ent2.valid_from = None
        ent2.valid_until = None
        ent2.created_at = None
        ent2.updated_at = None

        # Mock execute results
        mock_res_keyword = MagicMock()
        mock_res_keyword.scalars.return_value.all.return_value = [ent1]
        
        mock_res_vector = MagicMock()
        mock_res_vector.scalars.return_value.all.return_value = [ent2]
        
        mock_db.execute = AsyncMock(side_effect=[mock_res_keyword, mock_res_vector])

        # Mock Qdrant and Embedder
        mock_qdrant = AsyncMock()
        mock_hit = MagicMock()
        mock_hit.payload = {"id": str(ent2.id)}
        mock_qdrant.search = AsyncMock(return_value=[mock_hit])

        mock_embedder = AsyncMock()
        mock_embedder.embed_query = AsyncMock(return_value=[0.1, 0.2])

        querier = GraphQuerier(mock_db, qdrant_client=mock_qdrant, embedder=mock_embedder)
        
        results = await querier.search_by_query("test", uuid4())
        
        assert len(results) == 2
        names = [r["name"] for r in results]
        assert "Alice Johnson" in names
        assert "Bob Smith" in names
