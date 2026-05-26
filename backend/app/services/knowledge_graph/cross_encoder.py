"""CrossEncoderService — sentence-transformers cross-encoder for entity resolution.

Wraps ``sentence_transformers.CrossEncoder`` with:
- Lazy model loading: the model is downloaded and loaded on the *first*
  ``predict()`` call, not at import time.  This avoids slowing down the
  application startup when the model is not immediately needed.
- Async-safe: ``model.predict()`` is CPU-bound; we run it in the default
  asyncio thread-pool executor so it does not block the event loop.
- Graceful degradation: if ``sentence_transformers`` is not installed,
  ``is_available()`` returns ``False`` and ``predict()`` raises
  ``RuntimeError`` with a clear installation hint.

Default model: ``cross-encoder/ms-marco-MiniLM-L-6-v2``
  - ~22 M parameters, runs on CPU in < 100 ms for ≤ 20 pairs.
  - Scores are raw logits (higher = more relevant); callers should treat them
    as relative ranks rather than calibrated probabilities.

Fuzzy pre-filter
----------------
``fuzzy_is_same(name_a, name_b, threshold)`` uses ``rapidfuzz`` Levenshtein
distance for a fast O(n) pre-screen.  The EntityResolver uses this *before*
invoking the cross-encoder or embedding search to short-circuit obvious
matches (e.g. typos / variant spellings of the same name).
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    pass  # sentence_transformers is imported lazily

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Fuzzy pre-filter
# ---------------------------------------------------------------------------


def fuzzy_is_same(name_a: str, name_b: str, *, threshold: int = 3) -> bool:
    """Return True if *name_a* and *name_b* are likely the same entity name.

    Uses ``rapidfuzz.distance.Levenshtein.distance`` for O(n) edit-distance
    computation.  Returns ``True`` when the edit distance is strictly less than
    *threshold* (default 3 — catches single-char typos and common variants).

    Note: this function only compares the *name* strings.  Callers that also
    have entity-type information should additionally check that the types are
    compatible before acting on a ``True`` result (see
    ``EntityResolver._stage1_exact_match``).

    Args:
        name_a:    First entity name string.
        name_b:    Second entity name string.
        threshold: Maximum edit distance to still consider a match (exclusive).
                   Default 3 (i.e. distance 0, 1, or 2 → same).

    Returns:
        ``True`` if the edit distance < *threshold*.
    """
    try:
        from rapidfuzz.distance import Levenshtein
    except ImportError:
        # rapidfuzz not installed — fall back to exact equality
        logger.debug("rapidfuzz not available; falling back to exact name comparison")
        return name_a.lower().strip() == name_b.lower().strip()

    a = name_a.lower().strip()
    b = name_b.lower().strip()

    # Short-circuit: empty strings are never "same"
    if not a or not b:
        return False

    distance = Levenshtein.distance(a, b)
    return distance < threshold


# ---------------------------------------------------------------------------
# CrossEncoderService
# ---------------------------------------------------------------------------

# Sentinel: model has not been loaded yet
_NOT_LOADED = object()


class CrossEncoderService:
    """Async wrapper around a sentence-transformers CrossEncoder model.

    The model is loaded lazily on the first call to :meth:`predict`.  All
    subsequent calls reuse the already-loaded model.

    This class satisfies the ``CrossEncoderProtocol`` defined in
    ``app.services.knowledge_graph.resolver``.

    Args:
        model_name: HuggingFace model identifier for the cross-encoder.
        cache_dir:  Optional local directory to cache downloaded model files.
                    Useful for air-gapped deployments or Docker layer caching.

    Example::

        ce = CrossEncoderService()
        scores = await ce.predict([("query text", "candidate text")])
        # scores → [0.87]
    """

    def __init__(
        self,
        model_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2",
        *,
        cache_dir: Path | None = None,
    ) -> None:
        self._model_name = model_name
        self._cache_dir = str(cache_dir) if cache_dir is not None else None
        self._model: object = _NOT_LOADED  # populated lazily
        self._load_lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def is_available(self) -> bool:
        """Return True if the ``sentence_transformers`` package is installed.

        Does *not* trigger a model download or load.
        """
        try:
            import sentence_transformers  # noqa: F401
            return True
        except ImportError:
            return False

    async def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
        """Score each (query, document) pair with the cross-encoder.

        Args:
            pairs: List of ``(query, candidate)`` string tuples.  Both strings
                   should be short text excerpts (< 512 tokens combined).

        Returns:
            List of raw relevance scores (one per pair).  Higher is more
            relevant.  Scores are *not* normalised to [0, 1] — use them for
            ranking, not as probabilities.

        Raises:
            RuntimeError: If ``sentence_transformers`` is not installed.
        """
        if not pairs:
            return []

        await self._ensure_loaded()

        loop = asyncio.get_running_loop()
        scores: list[float] = await loop.run_in_executor(
            None,  # use default thread-pool executor
            self._sync_predict,
            pairs,
        )
        return scores

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _ensure_loaded(self) -> None:
        """Load the model once (thread-safe via asyncio.Lock)."""
        if self._model is not _NOT_LOADED:
            return

        async with self._load_lock:
            # Double-checked locking: another coroutine may have loaded while
            # we waited for the lock.
            if self._model is not _NOT_LOADED:
                return

            if not self.is_available():
                raise RuntimeError(
                    "sentence-transformers is not installed. "
                    "Install it with: pip install sentence-transformers"
                )

            logger.info(
                "Loading cross-encoder model %r (first use)…", self._model_name
            )

            loop = asyncio.get_running_loop()
            model = await loop.run_in_executor(None, self._sync_load)
            self._model = model

            logger.info("Cross-encoder model %r loaded successfully", self._model_name)

    def _sync_load(self) -> object:
        """Blocking model load — runs in thread pool."""
        from sentence_transformers import CrossEncoder  # type: ignore[import-untyped]

        kwargs: dict[str, object] = {}
        if self._cache_dir is not None:
            kwargs["cache_folder"] = self._cache_dir

        return CrossEncoder(self._model_name, **kwargs)

    def _sync_predict(self, pairs: list[tuple[str, str]]) -> list[float]:
        """Blocking predict — runs in thread pool."""
        scores = self._model.predict(pairs)  # type: ignore[union-attr]
        # sentence-transformers returns numpy array or list; coerce to list[float]
        try:
            return [float(s) for s in scores]
        except TypeError:
            return [float(scores)]

    # ------------------------------------------------------------------
    # Repr
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        loaded = self._model is not _NOT_LOADED
        return (
            f"CrossEncoderService(model={self._model_name!r}, loaded={loaded})"
        )
