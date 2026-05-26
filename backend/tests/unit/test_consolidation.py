"""Tests for the ConsolidationAgent LangGraph pipeline."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4
from datetime import datetime, UTC

import pytest

from app.services.agents.consolidation import ConsolidationAgent, compute_staleness_score
from app.services.knowledge_graph.extractor import ExtractionResult, ExtractedEntity, ExtractedRelationship
from app.services.knowledge_graph.resolver import ResolutionResult
from app.db.models.document import UnifiedDocument
from app.db.models.entity import GraphEntity

class DummyDbSession:
    def __init__(self) -> None:
        self.execute = AsyncMock()
        self.get = AsyncMock()
        self.scalar = AsyncMock()
        self.add = MagicMock()
        self.flush = AsyncMock()

@pytest.fixture
def mock_db() -> DummyDbSession:
    return DummyDbSession()

@pytest.fixture
def mock_builder() -> MagicMock:
    builder = MagicMock()
    builder._batch_size = 5
    return builder

@pytest.fixture
def mock_llm() -> AsyncMock:
    llm = AsyncMock()
    llm.invoke = AsyncMock(return_value="Synthesized summary for entity.")
    return llm

@pytest.mark.asyncio
async def test_consolidation_full_pipeline(mock_db: DummyDbSession, mock_builder: MagicMock, mock_llm: AsyncMock) -> None:
    org_id = uuid4()
    doc_id = uuid4()
    
    # 1. Setup mock document returned by fetch_unindexed_documents
    mock_doc = UnifiedDocument(
        id=doc_id,
        organization_id=org_id,
        title="Test Document",
        content="Test content about ACME Corp and John Doe.",
        is_indexed=False,
        source_updated_at=datetime.now(UTC),
    )
    
    # Mock DB execution for fetching unindexed documents
    mock_result = MagicMock()
    mock_result.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[mock_doc])))
    mock_result.scalar_one_or_none = MagicMock(return_value=None)
    mock_db.execute = AsyncMock(return_value=mock_result)
    mock_db.scalar = AsyncMock(return_value=0)
    
    # Mock DB get to return the document
    mock_db.get = AsyncMock(return_value=mock_doc)
    
    # 2. Setup EntityExtractor mock
    mock_extractor = AsyncMock()
    mock_extractor.chunker = MagicMock()
    mock_extractor.chunker.chunk = MagicMock(return_value=["Chunk 1"])
    
    extracted_entity = ExtractedEntity(
        entity_type="customer",
        name="ACME Corp",
        description="A test organization",
        confidence=0.9,
        source_quotes=["ACME Corp"],
    )
    extracted_relationship = ExtractedRelationship(
        source_entity_name="John Doe",
        target_entity_name="ACME Corp",
        relationship_type="works_on",
        confidence=0.85,
        source_quote="John Doe works at ACME Corp.",
    )
    
    mock_extractor.extract_with_retry = AsyncMock(
        return_value=ExtractionResult(
            entities=[extracted_entity],
            relationships=[extracted_relationship],
        )
    )
    mock_builder.extractor = mock_extractor
    
    # 3. Setup EntityResolver mock
    mock_resolver = AsyncMock()
    # Resolve entity as create_new
    mock_resolver.resolve = AsyncMock(
        return_value=ResolutionResult(action="create_new", confidence=0.95)
    )
    mock_builder.resolver = mock_resolver
    
    # 4. Mock entity repo calls
    mock_entity = MagicMock(spec=GraphEntity)
    mock_entity.id = uuid4()
    mock_entity.name = "ACME Corp"
    mock_entity.entity_type = "customer"
    mock_entity.description = "A test organization"
    mock_entity.valid_from = datetime.now(UTC)
    
    mock_builder.entity_repo = AsyncMock()
    mock_builder.entity_repo.create_entity = AsyncMock(return_value=mock_entity)
    mock_builder.entity_repo.get_current_entity_by_id = AsyncMock(return_value=mock_entity)
    mock_builder.entity_repo.get_aliases_for_entity = AsyncMock(return_value=[])
    mock_builder.entity_repo.get_entity_versions = AsyncMock(return_value=[mock_entity])
    
    # 5. Mock ConflictDetectionAgent result
    mock_conflict_res = {"conflict_ids": [uuid4()]}
    
    # 6. Instantiate agent
    agent = ConsolidationAgent(graph_builder=mock_builder, db_session=mock_db, llm=mock_llm)
    
    # Patch ConflictDetectionAgent.run and WebhookDispatcher.dispatch
    with patch("app.services.agents.conflict_detection.ConflictDetectionAgent.run", new=AsyncMock(return_value=mock_conflict_res)), \
         patch("app.services.webhook_dispatcher.WebhookDispatcher.dispatch", new=AsyncMock()) as mock_dispatch:
        
        result = await agent.run_consolidation(org_id)
        
        assert result["status"] == "completed"
        assert result["result"]["documents_processed"] == 1
        assert result["result"]["entities_resolved"] == 1
        assert result["result"]["new_conflicts_created"] == 1
        
        # Verify webhook was dispatched
        mock_dispatch.assert_called_once()
        args, kwargs = mock_dispatch.call_args
        assert args[0] == "knowledge.graph.updated"
        assert kwargs["organization_id"] == org_id
        
        # Verify doc marked as indexed
        assert mock_doc.is_indexed is True
        assert mock_doc.last_indexed_at is not None
