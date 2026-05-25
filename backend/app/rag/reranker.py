"""Reranker implementations for improving RAG retrieval quality.

This module provides reranking functionality to improve the relevance of
search results. It supports both API-based rerankers (Cohere) and local
models (Cross Encoder).
"""

import logging
import time
from abc import ABC, abstractmethod

from app.rag.config import RAGSettings
from app.rag.models import SearchResult

logger = logging.getLogger(__name__)


class BaseReranker(ABC):
    """Abstract base class for reranking implementations.

    Defines the interface that all reranker providers must implement.
    Rerankers take an initial set of search results and reorder them
    based on semantic relevance to the query.
    """

    @abstractmethod
    async def rerank(
        self,
        query: str,
        results: list[SearchResult],
        top_k: int,
    ) -> list[SearchResult]:
        """Rerank search results based on query relevance.

        Args:
            query: The original search query.
            results: Initial search results from vector search.
            top_k: Number of top results to return after reranking.

        Returns:
            Reranked list of SearchResult objects, sorted by relevance.
        """
        pass

    @abstractmethod
    def warmup(self) -> None:
        """Ensure the reranker model is loaded and ready for inference.

        For API-based rerankers, this may validate credentials.
        For local models, this triggers model download and loading.
        """
        pass

    @property
    @abstractmethod
    def name(self) -> str:
        """Return the name of the reranker for logging purposes."""
        pass


class CohereReranker(BaseReranker):
    """Cohere reranker implementation using the Cohere Rerank API.

    Uses Cohere's rerank-v3.5 model to improve search result relevance.
    Requires COHERE_API_KEY to be set in environment variables.
    """

    def __init__(self, api_key: str, model: str = "rerank-v3.5"):
        """Initialize the Cohere reranker.

        Args:
            api_key: Cohere API key for authentication.
            model: The Cohere reranker model to use (default: rerank-v3.5).
        """
        self.api_key = api_key
        self.model = model
        self._client = None

    @property
    def client(self):
        """Lazy initialization of Cohere client."""
        if self._client is None:
            try:
                from cohere import AsyncClient

                self._client = AsyncClient(api_key=self.api_key)
            except ImportError:
                raise ImportError("cohere package not installed. Install with: pip install cohere")
        return self._client

    @property
    def name(self) -> str:
        return f"CohereReranker({self.model})"

    async def rerank(
        self,
        query: str,
        results: list[SearchResult],
        top_k: int,
    ) -> list[SearchResult]:
        """Rerank results using Cohere API.

        Args:
            query: The search query.
            results: Initial search results.
            top_k: Number of results to return.

        Returns:
            Reranked results sorted by relevance.
        """
        if not results:
            return []

        if not self.api_key:
            logger.warning("[RERANKER] Cohere API key not set, skipping reranking")
            return results[:top_k]

        # Prepare documents for Cohere rerank API
        documents = [result.content for result in results]

        try:
            print(
                f"[RERANKER] Calling Cohere API for {len(documents)} documents, "
                f"query: '{query[:50]}...', top_k: {top_k}"
            )

            start_time = time.time()

            response = await self.client.rerank(
                query=query,
                documents=documents,
                model=self.model,
                top_n=top_k,
                return_documents=False,
            )

            elapsed = time.time() - start_time
            logger.info(f"[RERANKER] Cohere rerank completed in {elapsed:.3f}s")

            # Map reranked results back to SearchResult objects
            reranked = []
            for item in response.results:
                original_idx = item.index
                original_result = results[original_idx]
                # Create new SearchResult with updated score (Cohere provides relevance 0-1)
                reranked.append(
                    SearchResult(
                        content=original_result.content,
                        score=item.relevance_score,
                        metadata=original_result.metadata,
                        parent_doc_id=original_result.parent_doc_id,
                    )
                )

            logger.debug(f"[RERANKER] Cohere reranked results: {len(reranked)} items")
            return reranked

        except Exception as e:
            logger.error(f"[RERANKER] Cohere reranking failed: {e!s}")
            return results[:top_k]

    def warmup(self) -> None:
        """Validate Cohere API credentials."""
        if not self.api_key:
            logger.warning("[RERANKER] Cohere API key not set, reranker will be disabled")
            return

        # Just verify we can import the client
        try:
            from cohere import AsyncClient

            logger.info(f"[RERANKER] Cohere reranker configured with model: {self.model}")
        except ImportError:
            logger.warning("[RERANKER] cohere package not installed")


class RerankService:
    """Service for managing reranking operations.

    Orchestrates reranking using a configured reranker provider.
    Supports both Cohere API and local Cross Encoder models.
    """

    def __init__(self, settings: RAGSettings):
        """Initialize the rerank service.

        Args:
            settings: RAG configuration settings containing reranker config.
        """
        self.settings = settings
        config = settings.reranker_config  # type: ignore[attr-defined]
        self._reranker: BaseReranker | None = None
        if config.model == "cohere":
            from app.core.config import settings as app_settings

            self._reranker = CohereReranker(api_key=app_settings.COHERE_API_KEY)
            logger.info("[RERANKER] Using Cohere reranker")

        if self._reranker is None:
            logger.warning(
                f"[RERANKER] No reranker configured (model: {config.model}). "
                "Reranking will be skipped."
            )

    @property
    def reranker(self) -> BaseReranker | None:
        """Return the configured reranker, if any."""
        return self._reranker

    @property
    def is_enabled(self) -> bool:
        """Check if reranking is enabled."""
        return self._reranker is not None

    async def rerank(
        self,
        query: str,
        results: list[SearchResult],
        top_k: int,
    ) -> list[SearchResult]:
        """Rerank search results if a reranker is configured.

        Args:
            query: The search query.
            results: Initial search results to rerank.
            top_k: Number of results to return.

        Returns:
            Reranked results if reranker is configured, otherwise original results.
        """
        if not self._reranker:
            logger.debug("[RERANKER] No reranker configured, returning original results")
            return results[:top_k]

        print(
            f"[RERANKER] Starting reranking with {self._reranker.name}, "
            f"query: '{query[:50]}...', results: {len(results)}, top_k: {top_k}"
        )

        # Log pre-reranking scores
        for i, r in enumerate(results[:5]):
            logger.debug(
                f"[RERANKER] Pre-rerank #{i + 1}: score={r.score:.4f}, "
                f"content='{r.content[:50]}...'"
            )

        reranked = await self._reranker.rerank(query, results, top_k)

        # Log post-reranking scores
        for i, r in enumerate(reranked[:5]):
            logger.debug(
                f"[RERANKER] Post-rerank #{i + 1}: score={r.score:.4f}, "
                f"content='{r.content[:50]}...'"
            )

        return reranked

    def warmup(self) -> None:
        """Initialize the reranker model if configured."""
        if self._reranker:
            logger.info(f"[RERANKER] Warming up {self._reranker.name}")
            self._reranker.warmup()
            logger.info(f"[RERANKER] {self._reranker.name} warmup complete")
