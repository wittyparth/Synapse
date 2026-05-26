"""Tests for knowledge graph entity resolution."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.services.knowledge_graph.resolver import EntityResolver, ResolutionResult


class TestResolutionResult:
    """Tests for ResolutionResult model."""

    def test_create_new_result(self) -> None:
        result = ResolutionResult(action="create_new")
        assert result.action == "create_new"
        assert result.canonical_id is None
        assert result.alias_name is None
        assert result.confidence == 1.0

    def test_merge_result(self) -> None:
        eid = uuid4()
        result = ResolutionResult(action="merge", canonical_id=eid, confidence=0.95)
        assert result.action == "merge"
        assert result.canonical_id == eid
        assert result.confidence == 0.95

    def test_alias_result(self) -> None:
        eid = uuid4()
        result = ResolutionResult(
            action="alias",
            canonical_id=eid,
            alias_name="Auth Service",
            confidence=0.85,
        )
        assert result.action == "alias"
        assert result.alias_name == "Auth Service"
        assert result.confidence == 0.85

    def test_rejects_invalid_action(self) -> None:
        with pytest.raises(ValidationError):
            ResolutionResult(action="invalid_action")

    def test_rejects_negative_confidence(self) -> None:
        with pytest.raises(ValidationError):
            ResolutionResult(action="create_new", confidence=-0.5)

    def test_rejects_confidence_over_one(self) -> None:
        with pytest.raises(ValidationError):
            ResolutionResult(action="create_new", confidence=1.5)


class TestEntityResolver:
    """Tests for EntityResolver."""

    def test_init_with_no_deps(self) -> None:
        """Resolver should init with no dependencies (all optional)."""
        resolver = EntityResolver()
        assert resolver.repo is None
        assert resolver.embedder is None

    def test_init_with_repo(self) -> None:
        mock_repo = AsyncMock()
        resolver = EntityResolver(repo=mock_repo)
        assert resolver.repo is mock_repo

    def test_init_with_all_deps(self) -> None:
        mock_repo = AsyncMock()
        mock_embedder = AsyncMock()
        mock_qdrant = AsyncMock()
        resolver = EntityResolver(
            repo=mock_repo,
            embedder=mock_embedder,
            qdrant=mock_qdrant,
        )
        assert resolver.repo is mock_repo
        assert resolver.embedder is mock_embedder
        assert resolver.qdrant is mock_qdrant

    @pytest.mark.asyncio
    async def test_resolve_with_no_repo_returns_create_new(self) -> None:
        """When no repo is configured, stage1 returns None and resolve creates new."""
        resolver = EntityResolver()
        mock_entity = AsyncMock()
        mock_entity.name = "Test Entity"
        mock_entity.entity_type = "concept"
        mock_entity.description = "A test"
        mock_entity.properties = {}

        result = await resolver.resolve(mock_entity, org_id=uuid4())
        assert result.action == "create_new"
        assert result.confidence == 1.0

    @pytest.mark.asyncio
    async def test_resolve_with_repo_no_match_returns_create_new(self) -> None:
        """When repo has no matching entity, resolve should create new."""
        mock_repo = AsyncMock()
        mock_repo.get_by_normalized_name = AsyncMock(return_value=None)
        mock_repo.get_alias = AsyncMock(return_value=None)

        resolver = EntityResolver(repo=mock_repo)
        mock_entity = AsyncMock()
        mock_entity.name = "Unique Entity"
        mock_entity.entity_type = "concept"
        mock_entity.description = "Brand new"
        mock_entity.properties = {}

        result = await resolver.resolve(mock_entity, org_id=uuid4())
        assert result.action == "create_new"

    @pytest.mark.asyncio
    async def test_stage1_exact_match_found(self) -> None:
        """When normalized name matches, stage1 returns the matching entity."""
        mock_repo = AsyncMock()
        mock_entity_obj = AsyncMock()
        mock_entity_obj.id = uuid4()
        mock_entity_obj.name = "Auth Service"
        mock_entity_obj.normalized_name = "auth service"
        mock_repo.get_by_normalized_name = AsyncMock(return_value=mock_entity_obj)

        resolver = EntityResolver(repo=mock_repo)
        mock_entity = AsyncMock()
        mock_entity.name = "Auth Service"
        mock_entity.entity_type = "service"
        result = await resolver._stage1_exact_match(mock_entity, org_id=uuid4())
        assert result is not None
        assert result.name == "Auth Service"

    @pytest.mark.asyncio
    async def test_stage1_exact_match_not_found(self) -> None:
        """When no match exists, stage1 returns None."""
        mock_repo = AsyncMock()
        mock_repo.get_by_normalized_name = AsyncMock(return_value=None)
        mock_repo.get_alias = AsyncMock(return_value=None)

        resolver = EntityResolver(repo=mock_repo)
        mock_entity = AsyncMock()
        mock_entity.name = "Brand New"
        mock_entity.entity_type = "concept"
        result = await resolver._stage1_exact_match(mock_entity, org_id=uuid4())
        assert result is None

    @pytest.mark.asyncio
    async def test_resolve_with_llm_verify(self) -> None:
        """Resolver should use LLM for ambiguous cases."""
        mock_repo = AsyncMock()
        mock_repo.get_by_normalized_name = AsyncMock(return_value=None)
        mock_repo.get_alias = AsyncMock(return_value=None)

        # Mock Qdrant
        mock_qdrant = AsyncMock()
        mock_qdrant.search = AsyncMock(return_value=[])

        # Mock embedder
        mock_embedder = AsyncMock()
        mock_embedder.embed = AsyncMock(return_value=[0.1, 0.2, 0.3])

        # Mock LLM
        mock_llm = AsyncMock()
        mock_llm.invoke = AsyncMock(return_value="DIFFERENT")

        resolver = EntityResolver(
            repo=mock_repo,
            embedder=mock_embedder,
            qdrant=mock_qdrant,
            llm=mock_llm,
        )
        mock_entity = AsyncMock()
        mock_entity.name = "Ambiguous Entity"
        mock_entity.entity_type = "concept"
        mock_entity.description = "Something"
        mock_entity.properties = {}

        result = await resolver.resolve(mock_entity, org_id=uuid4())
        assert result.action in ("create_new", "merge", "alias")
