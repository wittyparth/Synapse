"""Cross-Encoder service for high-precision text relevance scoring.

Uses sentence-transformers to provide relevance scores between query and document.
Lazy-loads the model to avoid memory overhead if unused.
Executes inference in a thread pool to avoid blocking the event loop.
"""

from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def fuzzy_is_same(name_a: str, name_b: str, *, threshold: int = 3) -> bool:
    """Pre-filter: check if two names are very similar via Levenshtein distance.
    
    Args:
        name_a: First name string
        name_b: Second name string
        threshold: Maximum allowed edit distance (exclusive)
        
    Returns:
        True if the edit distance is strictly less than threshold
    """
    try:
        from rapidfuzz.distance import Levenshtein
        dist = Levenshtein.distance(name_a.lower(), name_b.lower())
        return dist < threshold
    except ImportError:
        logger.warning("rapidfuzz not installed, skipping fuzzy match")
        return False


class CrossEncoderService:
    """Wraps a sentence-transformers CrossEncoder for relevance scoring."""

    def __init__(self, model_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2", *, cache_dir: Path | None = None) -> None:
        self.model_name = model_name
        self.cache_dir = cache_dir
        self._model: Any = None
        # Thread pool for running CPU-bound model predictions
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="cross-encoder")
        
    def _load_model(self) -> Any:
        """Lazy load the model on first use."""
        if self._model is None:
            try:
                from sentence_transformers import CrossEncoder
                logger.info(f"Loading CrossEncoder model: {self.model_name}")
                cache_path = str(self.cache_dir) if self.cache_dir else None
                self._model = CrossEncoder(self.model_name, cache_folder=cache_path)
            except ImportError:
                raise ImportError(
                    "sentence-transformers is not installed. "
                    "Run: pip install sentence-transformers"
                )
        return self._model

    def is_available(self) -> bool:
        """Check if required dependencies are installed."""
        try:
            import sentence_transformers  # noqa: F401
            return True
        except ImportError:
            return False

    def _predict_sync(self, pairs: list[tuple[str, str]]) -> list[float]:
        """Synchronous prediction function (runs in thread pool)."""
        if not pairs:
            return []
        model = self._load_model()
        scores = model.predict(pairs)
        return scores.tolist()

    async def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
        """Return relevance scores (0-1) for each (query, document) pair.
        
        Runs the model prediction in a background thread to prevent blocking 
        the asyncio event loop.
        
        Args:
            pairs: List of (query, document) string tuples.
            
        Returns:
            List of float scores corresponding to each pair.
        """
        if not pairs:
            return []
            
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._pool, self._predict_sync, pairs)
