"""Tests for knowledge graph entity extraction."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from app.services.knowledge_graph.extractor import (
    EntityExtractor,
    ExtractedEntity,
    ExtractedRelationship,
    ExtractionResult,
    ParagraphGroupChunker,
)


class TestExtractedSchemas:
    """Tests for extraction output Pydantic schemas."""

    def test_extracted_entity_valid(self) -> None:
        entity = ExtractedEntity(
            entity_type="person",
            name="Alice Johnson",
            description="Lead engineer on auth service",
            source_quotes=["Alice Johnson is the lead engineer on the auth service"],
            confidence=0.95,
        )
        assert entity.entity_type == "person"
        assert entity.name == "Alice Johnson"
        assert entity.confidence == 0.95

    def test_extracted_entity_rejects_invalid_type(self) -> None:
        with pytest.raises(ValidationError):
            ExtractedEntity(
                entity_type="invalid_type",
                name="Test",
                source_quotes=["test"],
            )

    def test_extracted_entity_defaults(self) -> None:
        entity = ExtractedEntity(
            entity_type="technology",
            name="Python",
            source_quotes=["Uses Python for backend"],
        )
        assert entity.confidence == 1.0
        assert entity.properties == {}
        assert entity.description is None

    def test_extracted_relationship_valid(self) -> None:
        rel = ExtractedRelationship(
            source_entity_name="Alice",
            target_entity_name="Auth Service",
            relationship_type="works_on",
            source_quote="Alice works on the Auth Service",
        )
        assert rel.relationship_type == "works_on"
        assert rel.confidence == 1.0

    def test_extracted_relationship_rejects_invalid_type(self) -> None:
        with pytest.raises(ValidationError):
            ExtractedRelationship(
                source_entity_name="A",
                target_entity_name="B",
                relationship_type="invalid_rel",
                source_quote="test",
            )

    def test_extraction_result_aggregation(self) -> None:
        entities = [
            ExtractedEntity(
                entity_type="person",
                name="Alice",
                source_quotes=["Alice is here"],
            ),
            ExtractedEntity(
                entity_type="project",
                name="Project X",
                source_quotes=["Project X exists"],
            ),
        ]
        relationships = [
            ExtractedRelationship(
                source_entity_name="Alice",
                target_entity_name="Project X",
                relationship_type="works_on",
                source_quote="Alice works on Project X",
            ),
        ]
        result = ExtractionResult(entities=entities, relationships=relationships)
        assert len(result.entities) == 2
        assert len(result.relationships) == 1

    def test_extraction_result_empty(self) -> None:
        result = ExtractionResult(entities=[], relationships=[])
        assert result.entities == []
        assert result.relationships == []


class TestParagraphGroupChunker:
    """Tests for paragraph group chunking."""

    def test_chunk_simple(self) -> None:
        text = "Para one.\n\nPara two.\n\nPara three.\n\nPara four."
        chunker = ParagraphGroupChunker(max_chunks=5, paragraphs_per_chunk=2)
        chunks = chunker.chunk(text)
        assert len(chunks) == 2
        assert "Para one." in chunks[0]
        assert "Para two." in chunks[0]
        assert "Para three." in chunks[1]

    def test_chunk_respects_max_chunks(self) -> None:
        text = "\n\n".join(f"Paragraph {i}." for i in range(20))
        chunker = ParagraphGroupChunker(max_chunks=3, paragraphs_per_chunk=3)
        chunks = chunker.chunk(text)
        assert len(chunks) <= 3

    def test_chunk_single_paragraph(self) -> None:
        text = "Just one paragraph."
        chunker = ParagraphGroupChunker()
        chunks = chunker.chunk(text)
        assert len(chunks) == 1
        assert chunks[0] == "Just one paragraph."

    def test_chunk_empty_text(self) -> None:
        chunker = ParagraphGroupChunker()
        chunks = chunker.chunk("")
        assert chunks == []

    def test_chunk_strips_whitespace(self) -> None:
        text = "  Para one.  \n\n  Para two.  "
        chunker = ParagraphGroupChunker(paragraphs_per_chunk=1)
        chunks = chunker.chunk(text)
        assert chunks[0] == "Para one."
        assert chunks[1] == "Para two."

    def test_chunk_default_max_chunks(self) -> None:
        chunker = ParagraphGroupChunker()
        assert chunker.max_chunks == 5
        assert chunker.paragraphs_per_chunk == 3


class TestEntityExtractor:
    """Tests for EntityExtractor."""

    def test_init_default_model(self) -> None:
        extractor = EntityExtractor()
        assert extractor.model_name is not None

    def test_init_custom_model(self) -> None:
        extractor = EntityExtractor(model_name="gpt-4o")
        assert extractor.model_name == "gpt-4o"

    def test_extraction_system_prompt_contains_entity_types(self) -> None:
        extractor = EntityExtractor()
        for etype in [
            "person",
            "project",
            "product",
            "decision",
            "technology",
            "team",
            "document",
            "concept",
        ]:
            assert etype in extractor.EXTRACTION_SYSTEM_PROMPT

    def test_extraction_system_prompt_contains_relationship_types(self) -> None:
        extractor = EntityExtractor()
        for rtype in [
            "works_on",
            "leads",
            "decided_by",
            "mentions",
            "uses",
            "depends_on",
            "contradicts",
            "supersedes",
            "related_to",
        ]:
            assert rtype in extractor.EXTRACTION_SYSTEM_PROMPT

    @pytest.mark.asyncio
    async def test_extract_batch_with_mock_llm(self) -> None:
        extractor = EntityExtractor(model_name="gpt-4o-mini")
        mock_llm = AsyncMock()
        mock_choice = MagicMock()
        mock_choice.message.content = (
            '{"entities": [{"entity_type": "person", "name": "Alice", '
            '"description": "An engineer", "properties": {}, '
            '"source_quotes": ["Alice works here"], "confidence": 0.9}], '
            '"relationships": []}'
        )
        mock_response = MagicMock()
        mock_response.choices = [mock_choice]
        mock_llm.chat.completions.create = AsyncMock(return_value=mock_response)

        result = await extractor.extract_batch(
            ["Alice works on the project."],
            mock_llm,
        )
        assert len(result.entities) == 1
        assert result.entities[0].name == "Alice"
        assert len(result.relationships) == 0

    @pytest.mark.asyncio
    async def test_extract_batch_calls_llm_with_correct_params(self) -> None:
        extractor = EntityExtractor(model_name="gpt-4o-mini")
        mock_llm = AsyncMock()
        mock_choice = MagicMock()
        mock_choice.message.content = '{"entities": [], "relationships": []}'
        mock_response = MagicMock()
        mock_response.choices = [mock_choice]
        mock_llm.chat.completions.create = AsyncMock(return_value=mock_response)

        await extractor.extract_batch(["chunk1", "chunk2"], mock_llm)

        mock_llm.chat.completions.create.assert_called_once()
        call_kwargs = mock_llm.chat.completions.create.call_args[1]
        assert call_kwargs["model"] == "gpt-4o-mini"
        assert "response_format" in call_kwargs
        assert call_kwargs["response_format"]["type"] == "json_schema"

    @pytest.mark.asyncio
    async def test_extract_with_retry_succeeds_on_first_try(self) -> None:
        extractor = EntityExtractor()
        mock_llm = AsyncMock()
        mock_choice = MagicMock()
        mock_choice.message.content = '{"entities": [], "relationships": []}'
        mock_response = MagicMock()
        mock_response.choices = [mock_choice]
        mock_llm.chat.completions.create = AsyncMock(return_value=mock_response)

        result = await extractor.extract_with_retry(["test"], mock_llm, max_retries=2)
        assert result is not None
        assert len(result.entities) == 0

    @pytest.mark.asyncio
    async def test_extract_with_retry_raises_after_max_retries(self) -> None:
        extractor = EntityExtractor()
        mock_llm = AsyncMock()
        mock_choice = MagicMock()
        mock_choice.message.content = '{"entities": "invalid"}'
        mock_response = MagicMock()
        mock_response.choices = [mock_choice]
        mock_llm.chat.completions.create = AsyncMock(return_value=mock_response)

        with pytest.raises((ValidationError, ValueError)):
            await extractor.extract_with_retry(["test"], mock_llm, max_retries=0)

    @pytest.mark.asyncio
    async def test_extract_parallel_with_progress_callback(self) -> None:
        extractor = EntityExtractor()
        mock_llm = AsyncMock()
        mock_choice = MagicMock()
        mock_choice.message.content = '{"entities": [], "relationships": []}'
        mock_response = MagicMock()
        mock_response.choices = [mock_choice]
        mock_llm.chat.completions.create = AsyncMock(return_value=mock_response)

        progress_calls = []
        def on_progress(idx: int, total: int, result) -> None:
            progress_calls.append((idx, total, result))

        result = await extractor.extract_parallel(
            ["chunk1", "chunk2"],
            mock_llm,
            on_progress=on_progress
        )
        assert len(progress_calls) == 2
        assert progress_calls[0][0] == 0
        assert progress_calls[0][1] == 2
        assert isinstance(progress_calls[0][2], ExtractionResult)

    @pytest.mark.asyncio
    async def test_extract_parallel_stream(self) -> None:
        extractor = EntityExtractor()
        mock_llm = AsyncMock()
        mock_choice = MagicMock()
        mock_choice.message.content = '{"entities": [], "relationships": []}'
        mock_response = MagicMock()
        mock_response.choices = [mock_choice]
        mock_llm.chat.completions.create = AsyncMock(return_value=mock_response)

        stream_results = []
        async for progress in extractor.extract_parallel_stream(["chunk1", "chunk2"], mock_llm):
            stream_results.append(progress)

        assert len(stream_results) == 2
        assert stream_results[0]["chunk_index"] == 0
        assert stream_results[0]["total_chunks"] == 2
        assert stream_results[0]["status"] == "success"
        assert isinstance(stream_results[0]["result"], ExtractionResult)
