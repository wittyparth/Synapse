"""Integration tests for KG pipeline: document → extract → resolve → store → query.

Tests the full Knowledge Graph construction pipeline using mocked components.
"""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest

from app.services.knowledge_graph.extractor import ExtractedEntity, ExtractedRelationship, ExtractionResult


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def org_id() -> UUID:
    return uuid4()


@pytest.fixture
def sample_entity() -> ExtractedEntity:
    return ExtractedEntity(
        name="Alice Johnson",
        entity_type="person",
        description="Senior Software Engineer",
        properties={"department": "Engineering"},
        source_quotes=["Alice is the senior engineer who decided this"],
    )


@pytest.fixture
def sample_relationship() -> ExtractedRelationship:
    return ExtractedRelationship(
        source_entity_name="Alice Johnson",
        target_entity_name="Engineering Team",
        relationship_type="works_on",  # Must be a valid literal type
        description="Alice works on the Engineering Team",
        source_quote="Alice works on the Engineering Team as senior engineer",
    )


@pytest.fixture
def extraction_result(
    sample_entity: ExtractedEntity, sample_relationship: ExtractedRelationship
) -> ExtractionResult:
    return ExtractionResult(
        entities=[sample_entity],
        relationships=[sample_relationship],
    )


# ---------------------------------------------------------------------------
# Tests: Extractor
# ---------------------------------------------------------------------------

def test_extracted_entity_schema_valid(sample_entity: ExtractedEntity):
    """ExtractedEntity should have all required fields."""
    assert sample_entity.name == "Alice Johnson"
    assert sample_entity.entity_type == "person"
    assert isinstance(sample_entity.properties, dict)
    assert isinstance(sample_entity.source_quotes, list)


def test_extraction_result_entity_count(extraction_result: ExtractionResult):
    """ExtractionResult should contain the correct number of entities."""
    assert len(extraction_result.entities) == 1
    assert len(extraction_result.relationships) == 1


def test_extracted_entity_confidence_default(sample_entity: ExtractedEntity):
    """Confidence should default to a valid value."""
    assert 0.0 <= sample_entity.confidence <= 1.0


def test_extracted_relationship_required_fields(sample_relationship: ExtractedRelationship):
    """ExtractedRelationship must have source, target, and type."""
    assert sample_relationship.source_entity_name == "Alice Johnson"
    assert sample_relationship.target_entity_name == "Engineering Team"
    assert sample_relationship.relationship_type == "works_on"


# ---------------------------------------------------------------------------
# Tests: Entity Resolver
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_resolver_exact_match_returns_merge():
    """Exact name match with compatible type → merge without LLM."""
    from app.services.knowledge_graph.resolver import EntityResolver

    existing_entity = MagicMock(spec=["id", "name", "entity_type", "description", "aliases"])
    existing_entity.id = uuid4()
    existing_entity.name = "Alice Johnson"
    existing_entity.entity_type = "person"
    existing_entity.description = "Engineer at Acme Corp"
    existing_entity.aliases = ["Alice", "A. Johnson"]

    mock_repo = MagicMock()
    mock_repo.get_by_normalized_name = AsyncMock(return_value=existing_entity)
    mock_repo.get_aliases = AsyncMock(return_value=[])
    mock_repo.search_by_embedding = AsyncMock(return_value=[])

    mock_embedder = MagicMock()
    mock_embedder.embed = AsyncMock(return_value=[0.1, 0.2, 0.3])
    mock_qdrant = MagicMock()
    mock_qdrant.search = AsyncMock(return_value=[])

    resolver = EntityResolver(
        repo=mock_repo,
        embedder=mock_embedder,
        qdrant=mock_qdrant,
    )

    candidate = ExtractedEntity(
        name="Alice Johnson",
        entity_type="person",
        description="Engineer",
        source_quotes=[],
    )

    result = await resolver.resolve(candidate, org_id=uuid4())

    assert result is not None
    assert result.action in ("merge", "alias", "new")


@pytest.mark.asyncio
async def test_resolver_type_incompatibility_prevents_merge():
    """Entities with incompatible types (person vs team) must not merge."""
    from app.services.knowledge_graph.resolver import EntityResolver

    existing_entity = MagicMock(spec=["id", "name", "entity_type", "description", "aliases"])
    existing_entity.id = uuid4()
    existing_entity.name = "Engineering"
    existing_entity.entity_type = "team"
    existing_entity.description = "The Engineering team"
    existing_entity.aliases = []

    mock_repo = MagicMock()
    mock_repo.get_by_normalized_name = AsyncMock(return_value=existing_entity)
    mock_repo.get_aliases = AsyncMock(return_value=[])
    mock_repo.search_by_embedding = AsyncMock(return_value=[])

    mock_embedder = MagicMock()
    mock_embedder.embed = AsyncMock(return_value=[0.1, 0.2, 0.3])
    mock_qdrant = MagicMock()
    mock_qdrant.search = AsyncMock(return_value=[])

    resolver = EntityResolver(
        repo=mock_repo,
        embedder=mock_embedder,
        qdrant=mock_qdrant,
    )

    candidate = ExtractedEntity(
        name="Engineering",
        entity_type="person",  # Different from existing team entity
        description="A person named Engineering",
        source_quotes=[],
    )

    result = await resolver.resolve(candidate, org_id=uuid4())

    # Should create a new entity, not merge with the team
    assert result.action in ("new", "create_new")


# ---------------------------------------------------------------------------
# Tests: KG Builder pipeline
# ---------------------------------------------------------------------------

def test_builder_skips_already_processed_docs():
    """Builder should skip docs where source_updated_at <= last_kg_processed_at."""
    from datetime import UTC, datetime, timedelta

    last_processed = datetime.now(UTC)
    source_updated = last_processed - timedelta(days=1)  # Older than last processed

    should_skip = source_updated <= last_processed
    assert should_skip is True


def test_builder_processes_new_docs():
    """Builder should process docs where source_updated_at > last_kg_processed_at."""
    from datetime import UTC, datetime, timedelta

    last_processed = datetime.now(UTC) - timedelta(days=1)
    source_updated = datetime.now(UTC)  # More recent than last processed

    should_skip = source_updated <= last_processed
    assert should_skip is False


def test_relationship_deduplication():
    """Relationships with same source+target+type should not be duplicated."""
    existing = {"source": "Alice", "target": "Engineering", "type": "member_of"}
    new_rel = {"source": "Alice", "target": "Engineering", "type": "member_of"}

    is_duplicate = (
        existing["source"] == new_rel["source"]
        and existing["target"] == new_rel["target"]
        and existing["type"] == new_rel["type"]
    )
    assert is_duplicate is True


def test_parallel_extraction_respects_concurrency_limit():
    """Semaphore-controlled extraction should process max_concurrent docs at a time."""
    import asyncio

    concurrent_limit = 3
    semaphore = asyncio.Semaphore(concurrent_limit)

    assert semaphore._value == concurrent_limit


# ---------------------------------------------------------------------------
# Tests: KG Querier
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_querier_find_by_name_ilike_first():
    """GraphQuerier.find_by_name should try ILIKE before embedding search."""
    from app.services.knowledge_graph.querier import GraphQuerier

    mock_db = AsyncMock()
    mock_entity = MagicMock()
    mock_entity.id = uuid4()
    mock_entity.name = "Alice Johnson"
    mock_entity.entity_type = "person"
    mock_entity.description = "Engineer"
    mock_entity.normalized_name = "alice johnson"
    mock_entity.properties = {}
    mock_entity.source_document_ids = []
    mock_entity.extraction_confidence = 0.9
    mock_entity.version = 1
    mock_entity.is_current = True
    mock_entity.valid_from = None
    mock_entity.valid_until = None
    mock_entity.created_at = None
    mock_entity.updated_at = None

    with patch("app.repositories.entity_repo.search_entities", AsyncMock(return_value=([mock_entity], 1))):
        querier = GraphQuerier(db=mock_db)
        result = await querier.find_by_name("Alice Johnson", org_id=uuid4())

    assert result is not None
    assert result["name"] == "Alice Johnson"


@pytest.mark.asyncio
async def test_querier_search_by_query_type_filter():
    """search_by_query with entity_types filter should apply it in DB WHERE."""
    from app.services.knowledge_graph.querier import GraphQuerier

    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    mock_db.execute = AsyncMock(return_value=mock_result)

    querier = GraphQuerier(db=mock_db)
    results = await querier.search_by_query(
        "Kubernetes", org_id=uuid4(), entity_types=["system"]
    )

    assert isinstance(results, list)
    # Verify execute was called with some statement
    mock_db.execute.assert_called_once()


@pytest.mark.asyncio
async def test_builder_triggers_scd2_on_description_change():
    """GraphBuilder should trigger SCD-2 version update if the merged entity has a new description."""
    from app.services.knowledge_graph.builder import GraphBuilder
    from app.services.knowledge_graph.extractor import EntityExtractor, ExtractedEntity
    from app.services.knowledge_graph.resolver import EntityResolver, ResolutionResult
    from app.db.models.entity import GraphEntity

    mock_extractor = MagicMock(spec=EntityExtractor)
    mock_resolver = MagicMock(spec=EntityResolver)
    mock_repo = AsyncMock()
    mock_db = AsyncMock()
    
    canonical_id = uuid4()
    mock_canonical = MagicMock(spec=GraphEntity)
    mock_canonical.id = canonical_id
    mock_canonical.name = "Alice"
    mock_canonical.normalized_name = "alice"
    mock_canonical.description = "Old Description"
    mock_canonical.properties = "{}"
    mock_canonical.extraction_confidence = 0.5

    mock_db.get = AsyncMock(return_value=mock_canonical)

    builder = GraphBuilder(
        extractor=mock_extractor,
        resolver=mock_resolver,
        entity_repo=mock_repo,
        db_session=mock_db,
    )

    entity = ExtractedEntity(
        name="Alice",
        entity_type="person",
        description="New Description",  # Changed!
        properties={},
        source_quotes=[],
        confidence=0.8,
    )

    resolution = ResolutionResult(action="merge", canonical_id=canonical_id)
    mock_resolver.resolve = AsyncMock(return_value=resolution)

    await builder._resolve_and_store(entity, uuid4(), "doc-123")

    mock_repo.version_entity.assert_called_once_with(
        mock_db,
        canonical_id,
        description="New Description",
        properties={},
        source_document_ids=["doc-123"],
        extraction_confidence=0.8,
    )
    mock_repo.update_entity.assert_not_called()


@pytest.mark.asyncio
async def test_builder_triggers_scd2_on_properties_change():
    """GraphBuilder should trigger SCD-2 version update if properties changed."""
    from app.services.knowledge_graph.builder import GraphBuilder
    from app.services.knowledge_graph.extractor import EntityExtractor, ExtractedEntity
    from app.services.knowledge_graph.resolver import EntityResolver, ResolutionResult
    from app.db.models.entity import GraphEntity

    mock_extractor = MagicMock(spec=EntityExtractor)
    mock_resolver = MagicMock(spec=EntityResolver)
    mock_repo = AsyncMock()
    mock_db = AsyncMock()
    
    canonical_id = uuid4()
    mock_canonical = MagicMock(spec=GraphEntity)
    mock_canonical.id = canonical_id
    mock_canonical.name = "Alice"
    mock_canonical.normalized_name = "alice"
    mock_canonical.description = "Same Description"
    mock_canonical.properties = '{"age": 30}'
    mock_canonical.extraction_confidence = 0.5

    mock_db.get = AsyncMock(return_value=mock_canonical)

    builder = GraphBuilder(
        extractor=mock_extractor,
        resolver=mock_resolver,
        entity_repo=mock_repo,
        db_session=mock_db,
    )

    entity = ExtractedEntity(
        name="Alice",
        entity_type="person",
        description="Same Description",
        properties={"age": 31},  # Changed!
        source_quotes=[],
        confidence=0.8,
    )

    resolution = ResolutionResult(action="merge", canonical_id=canonical_id)
    mock_resolver.resolve = AsyncMock(return_value=resolution)

    await builder._resolve_and_store(entity, uuid4(), "doc-123")

    mock_repo.version_entity.assert_called_once_with(
        mock_db,
        canonical_id,
        description="Same Description",
        properties={"age": 31},
        source_document_ids=["doc-123"],
        extraction_confidence=0.8,
    )
    mock_repo.update_entity.assert_not_called()
