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
