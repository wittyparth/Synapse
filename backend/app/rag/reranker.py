"""Reranker implementations for improving RAG retrieval quality.

This module provides reranking functionality to improve the relevance of
search results. It supports both API-based rerankers (Cohere) and local
cross-encoder models (BGE Reranker via sentence-transformers).
"""

import asyncio
import logging
import os
import time
from abc import ABC, abstractmethod

from app.core.metrics import rag_reranker_latency_seconds as METRIC_RERANKER_LATENCY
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

    Uses Cohere's rerank-v4.0-pro model to improve search result relevance.
    Requires COHERE_API_KEY to be set in environment variables.
    """

    def __init__(self, api_key: str, model: str = "rerank-v4.0-pro"):
        """Initialize the Cohere reranker.

        Args:
            api_key: Cohere API key for authentication.
            model: The Cohere reranker model to use (default: rerank-v4.0-pro).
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
                raise ImportError("cohere package not installed. Install with: pip install cohere") from None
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
            logger.info(
                "Calling Cohere API for %d documents, query: '%.50s...', top_k: %d",
                len(documents), query, top_k,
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

        import importlib

        if importlib.util.find_spec("cohere"):
            logger.info("[RERANKER] Cohere reranker configured with model: %s", self.model)
        else:
            logger.warning("[RERANKER] cohere package not installed")


class CrossEncoderReranker(BaseReranker):
    """Local cross-encoder reranker using Sentence Transformers.

    Downloads and runs BGE reranker models (e.g. BAAI/bge-reranker-v2-m3)
    entirely on-device — zero API calls, zero ongoing costs. The model runs
    on Apple Silicon GPU (MPS) when available, falling back to CPU.

    Model is downloaded once via HuggingFace Hub on first use and cached in
    ``~/.cache/huggingface/hub/`` (~1.1 GB for ``bge-reranker-v2-m3``).
    """

    def __init__(
        self,
        model_name: str = "BAAI/bge-reranker-v2-m3",
        device: str | None = None,
        batch_size: int = 32,
    ):
        """Initialize the cross-encoder reranker.

        Args:
            model_name: HuggingFace model ID for a cross-encoder model.
            device: Torch device override (``"mps"``, ``"cpu"``). Auto-detected if None.
            batch_size: Batch size for scoring documents.
        """
        self.model_name = model_name
        self._device_override = device
        self.batch_size = batch_size
        self._model = None

    # ------------------------------------------------------------------
    # Device auto-detection
    # ------------------------------------------------------------------

    @property
    def device(self) -> str:
        """Auto-detect best available device: MPS > CPU."""
        if self._device_override is not None:
            return self._device_override
        import torch

        if torch.backends.mps.is_available():
            return "mps"
        return "cpu"

    # ------------------------------------------------------------------
    # BaseReranker interface
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        return f"CrossEncoderReranker({self.model_name})"

    def warmup(self) -> None:
        """Download (if uncached) and load the cross-encoder model.

        The model is loaded onto the selected device and a tiny forward
        pass is performed to ensure everything is ready for inference.
        """
        logger.info(
            "[RERANKER] Loading cross-encoder model: %s on '%s'",
            self.model_name,
            self.device,
        )
        start = time.time()

        # Propagate HF_TOKEN to os.environ so huggingface_hub picks it up
        from app.core.config import settings as app_settings

        if app_settings.HF_TOKEN and not os.environ.get("HF_TOKEN"):
            os.environ["HF_TOKEN"] = app_settings.HF_TOKEN

        try:
            from sentence_transformers import CrossEncoder
        except ImportError:
            raise ImportError(
                "sentence-transformers is required for CrossEncoderReranker. "
                "Install with: uv add sentence-transformers"
            ) from None

        self._model = CrossEncoder(
            self.model_name,
            device=self.device,
        )

        # Run a tiny forward pass to confirm the model is ready
        _ = self._model.predict(
            [["warmup", "warmup query pass"]],
            batch_size=1,
            apply_activation=True,
            show_progress_bar=False,
        )

        elapsed = time.time() - start
        logger.info("[RERANKER] Cross-encoder model loaded in %.3fs", elapsed)

    async def rerank(
        self,
        query: str,
        results: list[SearchResult],
        top_k: int,
    ) -> list[SearchResult]:
        """Rerank results using the local cross-encoder model.

        Scores each (query, document) pair with the cross-encoder, then
        sorts by descending relevance score.

        Args:
            query: The search query.
            results: Initial results from vector search.
            top_k: Number of top results to return.

        Returns:
            Reranked results sorted by cross-encoder relevance score.
        """
        if not results or self._model is None:
            return results[:top_k] if results else []

        model = self._model  # local ref for pyright type narrowing
        pairs = [[query, result.content] for result in results]

        start = time.time()

        def _predict() -> list[float]:
            scores = model.predict(
                pairs,
                batch_size=self.batch_size,
                apply_activation=True,
                show_progress_bar=False,
            )
            if hasattr(scores, "tolist"):
                return [float(s) for s in scores.tolist()]
            return [float(s) for s in scores]

        loop = asyncio.get_running_loop()
        scores = await loop.run_in_executor(None, _predict)

        elapsed = time.time() - start
        logger.info(
            "[RERANKER] Cross-encoder scored %d docs in %.3fs",
            len(results),
            elapsed,
        )

        # Pair scores with results, sort descending by score
        scored = list(zip(scores, results))
        scored.sort(key=lambda x: x[0], reverse=True)

        # Build reranked SearchResult list (update score to cross-encoder score)
        reranked = [
            SearchResult(
                content=result.content,
                score=float(score),
                metadata=result.metadata,
                parent_doc_id=result.parent_doc_id,
            )
            for score, result in scored[:top_k]
        ]

        return reranked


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

        if config.provider == "cross-encoder":
            self._reranker = CrossEncoderReranker(
                model_name=config.model,
            )
            logger.info("[RERANKER] Using cross-encoder reranker: %s", config.model)
        elif config.provider == "cohere" or config.model == "cohere":
            from app.core.config import settings as app_settings

            self._reranker = CohereReranker(api_key=app_settings.COHERE_API_KEY)
            logger.info("[RERANKER] Using Cohere reranker")

        if self._reranker is None:
            logger.warning(
                "[RERANKER] No reranker configured (provider=%s, model=%s). "
                "Reranking will be skipped.",
                config.provider,
                config.model,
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

        logger.info(
            "Starting reranking with %s, query: '%.50s...', results: %d, top_k: %d",
            self._reranker.name, query, len(results), top_k,
        )

        # Log pre-reranking scores
        for i, r in enumerate(results[:5]):
            logger.debug(
                f"[RERANKER] Pre-rerank #{i + 1}: score={r.score:.4f}, "
                f"content='{r.content[:50]}...'"
            )

        rerank_start = time.perf_counter()
        reranked = await self._reranker.rerank(query, results, top_k)
        rerank_elapsed = time.perf_counter() - rerank_start
        METRIC_RERANKER_LATENCY.labels(provider=self._reranker.name).observe(rerank_elapsed)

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
