from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from app.rag.models import SearchResult
from app.rag.retrieval import RetrievalService
from app.rag.config import RAGSettings

@pytest.mark.asyncio
async def test_compress_documents_success():
    # Setup mock LLM that returns a specific summary/extracted info
    mock_llm = AsyncMock()
    mock_llm.invoke = AsyncMock(return_value="Extracted: Synapse uses AES-128-CBC encryption.")

    # Setup retrieval service with mock vector store
    mock_store = AsyncMock()
    settings = RAGSettings(enable_hybrid_search=False)
    service = RetrievalService(vector_store=mock_store, settings=settings)

    original_results = [
        SearchResult(
            content="This is some unrelated text. Synapse uses AES-128-CBC encryption to secure tokens at rest.",
            score=0.9,
            metadata={"title": "Security doc"},
            parent_doc_id="doc-1"
        )
    ]

    compressed = await service.compress_documents("encryption standard", original_results, llm=mock_llm)

    assert len(compressed) == 1
    assert compressed[0].content == "Extracted: Synapse uses AES-128-CBC encryption."
    assert compressed[0].score == 0.9
    assert compressed[0].metadata["original_content"] == original_results[0].content


@pytest.mark.asyncio
async def test_compress_documents_no_relevant_info():
    mock_llm = AsyncMock()
    mock_llm.invoke = AsyncMock(return_value="NO_RELEVANT_INFO")

    mock_store = AsyncMock()
    settings = RAGSettings(enable_hybrid_search=False)
    service = RetrievalService(vector_store=mock_store, settings=settings)

    original_results = [
        SearchResult(
            content="This is some unrelated text.",
            score=0.9,
            metadata={"title": "Security doc"},
            parent_doc_id="doc-1"
        )
    ]

    # If all results are filtered out, it should fall back to original results
    compressed = await service.compress_documents("encryption standard", original_results, llm=mock_llm)
    assert len(compressed) == 1
    assert compressed[0].content == original_results[0].content


@pytest.mark.asyncio
async def test_compress_documents_mixed():
    mock_llm = AsyncMock()
    # First call returns relevant info, second call returns NO_RELEVANT_INFO
    mock_llm.invoke.side_effect = [
        "Relevant encryption details here.",
        "NO_RELEVANT_INFO"
    ]

    mock_store = AsyncMock()
    settings = RAGSettings(enable_hybrid_search=False)
    service = RetrievalService(vector_store=mock_store, settings=settings)

    original_results = [
        SearchResult(
            content="Contains encryption.",
            score=0.9,
            metadata={"title": "Security doc"},
            parent_doc_id="doc-1"
        ),
        SearchResult(
            content="Contains completely unrelated text.",
            score=0.8,
            metadata={"title": "Random doc"},
            parent_doc_id="doc-2"
        )
    ]

    compressed = await service.compress_documents("encryption", original_results, llm=mock_llm)
    assert len(compressed) == 1
    assert compressed[0].content == "Relevant encryption details here."
    assert compressed[0].metadata["original_content"] == "Contains encryption."


@pytest.mark.asyncio
async def test_retrieve_with_compression_enabled():
    mock_store = AsyncMock()
    mock_store.search = AsyncMock(return_value=[
        SearchResult(
            content="Original content.",
            score=0.9,
            metadata={"title": "doc"},
            parent_doc_id="doc-1"
        )
    ])

    settings = RAGSettings(enable_hybrid_search=False)
    service = RetrievalService(vector_store=mock_store, settings=settings)

    # Temporarily monkeypatch compress_documents to verify it is called
    with patch.object(service, "compress_documents", AsyncMock(return_value=[
        SearchResult(content="Mocked compressed content", score=0.9, metadata={}, parent_doc_id="doc-1")
    ])) as mock_compress:
        results = await service.retrieve(
            query="test query",
            collection_name="test_col",
            use_compression=True
        )
        mock_compress.assert_called_once()
        assert results[0].content == "Mocked compressed content"
