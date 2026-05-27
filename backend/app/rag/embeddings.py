"""Embedding providers and orchestration.

Supports three backends — OpenAI, Google Gemini, and Ollama (local) — switched
via the ``EMBEDDING_PROVIDER`` env var:

  .. code-block:: ini

     EMBEDDING_PROVIDER=openai    # OpenAI API (text-embedding-3-small/3-large)
     EMBEDDING_PROVIDER=gemini    # Google Gemini API (text-embedding-004)
     EMBEDDING_PROVIDER=ollama    # Local Ollama (qwen3-embedding, nomic-embed-text, etc.)
"""

from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from openai import AsyncOpenAI

from app.core.config import settings as app_settings
from app.rag.config import RAGSettings

if TYPE_CHECKING:
    from app.rag.cache import RAGCache
    from app.rag.models import Document

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Provider names (match EMBEDDING_PROVIDER values)
# ---------------------------------------------------------------------------

PROVIDER_OPENAI = "openai"
PROVIDER_GEMINI = "gemini"
PROVIDER_OLLAMA = "ollama"

# ---------------------------------------------------------------------------
# Abstract base
# ---------------------------------------------------------------------------


class BaseEmbeddingProvider(ABC):
    """Abstract base class for embedding providers."""

    def __init__(self, model: str) -> None:
        self.model = model

    @abstractmethod
    def embed_queries(self, texts: list[str]) -> list[list[float]]:
        """Embed a list of query texts (sync)."""

    @abstractmethod
    def embed_document(self, document: Document) -> list[list[float]]:
        """Embed all chunks of a document (sync)."""

    async def aembed_queries(self, texts: list[str]) -> list[list[float]]:
        """Async embed queries — default: run sync in executor."""
        return await asyncio.to_thread(self.embed_queries, texts)

    async def aembed_document(self, document: Document) -> list[list[float]]:
        """Async embed document — default: run sync in executor."""
        return await asyncio.to_thread(self.embed_document, document)

    def warmup(self) -> None:
        """Ensures the model is loaded and ready for inference. No-op by default."""
        return


# ---------------------------------------------------------------------------
# OpenAI
# ---------------------------------------------------------------------------


class OpenAIEmbeddingProvider(BaseEmbeddingProvider):

    def __init__(self, model: str) -> None:
        super().__init__(model)
        self.client = AsyncOpenAI()

    def embed_queries(self, texts: list[str]) -> list[list[float]]:
        response = self.client.embeddings.create(model=self.model, input=texts)
        return [data.embedding for data in response.data]

    async def aembed_queries(self, texts: list[str]) -> list[list[float]]:
        response = await self.client.embeddings.create(model=self.model, input=texts)
        return [data.embedding for data in response.data]

    def embed_document(self, document: Document) -> list[list[float]]:
        texts = [
            doc.chunk_content if doc.chunk_content else "" for doc in (document.chunked_pages or [])
        ]
        return self.embed_queries(texts)

    async def aembed_document(self, document: Document) -> list[list[float]]:
        texts = [
            doc.chunk_content if doc.chunk_content else "" for doc in (document.chunked_pages or [])
        ]
        return await self.aembed_queries(texts)


# ---------------------------------------------------------------------------
# Google Gemini
# ---------------------------------------------------------------------------


class GeminiEmbeddingProvider(BaseEmbeddingProvider):
    """Google Gemini embedding provider.

    Requires ``GEMINI_API_KEY`` to be set in ``.env``.
    """

    def __init__(self, model: str) -> None:
        from google import genai

        super().__init__(model)
        api_key = app_settings.GEMINI_API_KEY
        if not api_key:
            logger.warning("GEMINI_API_KEY is not configured — Gemini embeddings will fail.")
        self.client = genai.Client(api_key=api_key or None)

    def embed_queries(self, texts: list[str]) -> list[list[float]]:
        response = self.client.models.embed_content(
            model=self.model,
            contents=texts,  # pyright: ignore[reportArgumentType]
        )
        if not response.embeddings:
            logger.warning("Gemini embed_content returned no embeddings for %d texts", len(texts))
            return []
        return [e.values or [] for e in response.embeddings]

    async def aembed_queries(self, texts: list[str]) -> list[list[float]]:
        return await asyncio.to_thread(self.embed_queries, texts)

    def embed_document(self, document: Document) -> list[list[float]]:
        texts = [
            doc.chunk_content if doc.chunk_content else "" for doc in (document.chunked_pages or [])
        ]
        return self.embed_queries(texts)

    async def aembed_document(self, document: Document) -> list[list[float]]:
        return await asyncio.to_thread(self.embed_document, document)


# ---------------------------------------------------------------------------
# Ollama (local)
# ---------------------------------------------------------------------------


class OllamaEmbeddingProvider(BaseEmbeddingProvider):
    """Local Ollama embedding provider.

    Requires the Ollama server to be running (default ``http://localhost:11434``)
    and the target model to be pulled, e.g.::

      ollama pull qwen3-embedding
      ollama pull nomic-embed-text
    """

    def __init__(self, model: str) -> None:
        import ollama

        super().__init__(model)
        self.client = ollama

    def embed_queries(self, texts: list[str]) -> list[list[float]]:
        response = self.client.embed(model=self.model, input=texts)
        return [list(e) for e in (response.embeddings or [])]

    async def aembed_queries(self, texts: list[str]) -> list[list[float]]:
        return await asyncio.to_thread(self.embed_queries, texts)

    def embed_document(self, document: Document) -> list[list[float]]:
        texts = [
            doc.chunk_content if doc.chunk_content else "" for doc in (document.chunked_pages or [])
        ]
        return self.embed_queries(texts)

    async def aembed_document(self, document: Document) -> list[list[float]]:
        return await asyncio.to_thread(self.embed_document, document)

    def warmup(self) -> None:
        import ollama
        try:
            ollama.show(self.model)
            logger.info("Ollama model %r is available", self.model)
        except ollama.ResponseError as e:
            if e.status_code == 404:
                logger.warning("Ollama model %r not found. Pull it with: ollama pull %s", self.model, self.model)
            else:
                logger.warning("Ollama error checking model %r: %s", self.model, e)
        except Exception as e:
            logger.warning("Ollama server unreachable. Model=%r error=%s", self.model, e)


# ---------------------------------------------------------------------------
# Provider resolution  (uses explicit EMBEDDING_PROVIDER setting)
# ---------------------------------------------------------------------------

PROVIDER_REGISTRY: dict[str, type[BaseEmbeddingProvider]] = {
    PROVIDER_OPENAI: OpenAIEmbeddingProvider,
    PROVIDER_GEMINI: GeminiEmbeddingProvider,
    PROVIDER_OLLAMA: OllamaEmbeddingProvider,
}


def _select_provider(provider: str, model: str) -> BaseEmbeddingProvider:
    """Return the provider class matching *provider*, or raise."""
    cls = PROVIDER_REGISTRY.get(provider)
    if cls is None:
        msg = (
            f"Unknown embedding provider: {provider!r}. "
            f"Supported: {', '.join(sorted(PROVIDER_REGISTRY))}. "
            f"Set EMBEDDING_PROVIDER in .env."
        )
        raise ValueError(msg)
    return cls(model=model)


# ---------------------------------------------------------------------------
# Embedding orchestrator
# ---------------------------------------------------------------------------


class EmbeddingService:
    """Service for managing text embeddings.

    Provider is selected based on the ``provider`` field in
    ``EmbeddingsConfig`` (set via the ``EMBEDDING_PROVIDER`` env var).
    """

    def __init__(self, settings: RAGSettings, cache: RAGCache | None = None) -> None:
        config = settings.embeddings_config
        self.expected_dim = config.dim
        self.provider = _select_provider(provider=config.provider, model=config.model)
        self.cache = cache
        self._enable_cache = settings.enable_embedding_cache
        logger.info(
            "EmbeddingService: provider=%s model=%s dim=%d cache=%s",
            config.provider,
            config.model,
            config.dim,
            self._enable_cache,
        )

    def embed_query(self, query: str) -> list[float]:
        result = self.provider.embed_queries([query])[0]
        if len(result) != self.expected_dim:
            raise ValueError(
                f"Embedding dimension mismatch: expected {self.expected_dim}, "
                f"got {len(result)}. Check your embedding model configuration."
            )
        return result

    async def aembed_query(self, query: str) -> list[float]:
        # Check embedding cache first
        if self.cache and self._enable_cache:
            cached = await self.cache.get_embedding(
                provider=self.provider.__class__.__name__,
                model=self.provider.model,
                text=query,
            )
            if cached is not None:
                return cached

        # Fall through to the provider
        results = await self.provider.aembed_queries([query])
        if not results:
            raise ValueError("Embedding provider returned empty result for query")
        result = results[0]
        if len(result) != self.expected_dim:
            raise ValueError(
                f"Embedding dimension mismatch: expected {self.expected_dim}, "
                f"got {len(result)}. Check your embedding model configuration."
            )
        # Cache the result
        if self.cache and self._enable_cache:
            await self.cache.set_embedding(
                provider=self.provider.__class__.__name__,
                model=self.provider.model,
                text=query,
                embedding=result,
            )
        return result

    def embed_document(self, document: Document) -> list[list[float]]:
        results = self.provider.embed_document(document)
        if results and len(results[0]) != self.expected_dim:
            raise ValueError(
                f"Embedding dimension mismatch: expected {self.expected_dim}, "
                f"got {len(results[0])}. Check your embedding model configuration."
            )
        return results

    async def aembed_document(self, document: Document) -> list[list[float]]:
        # Per-chunk caching: check cache for each chunk, only embed uncached ones
        chunks = document.chunked_pages or []
        if not chunks:
            return []

        results: list[list[float] | None] = [None] * len(chunks)
        uncached_indices: list[int] = []
        uncached_texts: list[str] = []

        if self.cache and self._enable_cache:
            for i, chunk in enumerate(chunks):
                text = chunk.chunk_content if chunk.chunk_content else ""
                if not text:
                    results[i] = [0.0] * self.expected_dim
                    continue
                cached = await self.cache.get_embedding(
                    provider=self.provider.__class__.__name__,
                    model=self.provider.model,
                    text=text,
                )
                if cached is not None:
                    results[i] = cached
                else:
                    uncached_indices.append(i)
                    uncached_texts.append(text)
        else:
            uncached_indices = list(range(len(chunks)))
            uncached_texts = [c.chunk_content or "" for c in chunks]

        # Embed any uncached chunks in one batch call
        if uncached_texts:
            batch_results = await self.provider.aembed_queries(uncached_texts)
            for idx, emb in zip(uncached_indices, batch_results, strict=False):
                results[idx] = emb
                # Cache each newly-computed embedding
                if self.cache and self._enable_cache:
                    text = chunks[idx].chunk_content or ""
                    await self.cache.set_embedding(
                        provider=self.provider.__class__.__name__,
                        model=self.provider.model,
                        text=text,
                        embedding=emb,
                    )

        # Validate dimensions
        final: list[list[float]] = []
        for emb in results:
            if emb is None:
                continue
            if len(emb) != self.expected_dim:
                raise ValueError(
                    f"Embedding dimension mismatch: expected {self.expected_dim}, "
                    f"got {len(emb)}. Check your embedding model configuration."
                )
            final.append(emb)
        return final

    def warmup(self) -> None:
        self.provider.warmup()
