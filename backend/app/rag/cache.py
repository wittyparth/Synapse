"""RAG caching layer — Redis-backed embedding + search cache, in-memory reranker LRU.

Architecture::

    Embedding Cache (Redis):
      key:  "emb:{provider}:{model}:{md5(text)}"
      ttl:  86400s (24h) — embeddings don't change
      size: 10000 entries LRU via Redis ``maxmemory-policy allkeys-lru``

    Search Cache (Redis):
      key:  "search:{org_id}:{md5(query)}:{mode}:{collection}"
      ttl:  300s (5 min) — short-lived for near-repeated queries

    Reranker Cache (in-memory LRU):
      key:  md5(query) + md5(document)
      ttl:  3600s (1h)
      size: 500 entries
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Sequence
from typing import Any

from app.clients.redis import RedisClient
from app.core.metrics import rag_cache_hit_total as METRIC_CACHE_HIT
from app.core.metrics import rag_cache_miss_total as METRIC_CACHE_MISS
from app.rag.models import SearchResult

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Cache key helpers
# ---------------------------------------------------------------------------

CACHE_PREFIX_EMBEDDING = "rag:emb:"
CACHE_PREFIX_SEARCH = "rag:search:"
CACHE_TTL_EMBEDDING = 86400  # 24h
CACHE_TTL_SEARCH = 300  # 5 min
CACHE_LRU_RERANKER_SIZE = 500
CACHE_TTL_RERANKER = 3600  # 1h


def _md5(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def _embedding_key(provider: str, model: str, text: str) -> str:
    return f"{CACHE_PREFIX_EMBEDDING}{provider}:{model}:{_md5(text)}"


def _search_key(org_id: str, query: str, mode: str, collection: str) -> str:
    return f"{CACHE_PREFIX_SEARCH}{org_id}:{_md5(query)}:{mode}:{collection}"


# ---------------------------------------------------------------------------
# In-memory LRU for reranker scores
# ---------------------------------------------------------------------------


class _LRUCache:
    """Simple dict-based LRU with a max size."""

    def __init__(self, maxsize: int = 500) -> None:
        self._maxsize = maxsize
        self._cache: dict[str, tuple[float, float]] = {}  # key -> (score, timestamp)

    def get(self, key: str, now: float) -> float | None:
        entry = self._cache.get(key)
        if entry is None:
            return None
        score, ts = entry
        if now - ts > CACHE_TTL_RERANKER:
            del self._cache[key]
            return None
        # Move to end (mark as recently used)
        del self._cache[key]
        self._cache[key] = (score, now)
        return score

    def put(self, key: str, score: float, now: float) -> None:
        if len(self._cache) >= self._maxsize:
            # Evict oldest (first inserted)
            oldest = next(iter(self._cache))
            del self._cache[oldest]
        self._cache[key] = (score, now)

    def clear(self) -> None:
        self._cache.clear()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


class RAGCache:
    """Multi-level cache for the RAG pipeline.

    Parameters
    ----------
    redis:
        Connected Redis client.  If *None* the Redis-backed caches are
        silently skipped (degrade gracefully for local/dev setups).
    """

    def __init__(self, redis: RedisClient | None = None) -> None:
        self._redis = redis
        self._reranker_lru = _LRUCache(maxsize=CACHE_LRU_RERANKER_SIZE)

    # -- Embedding cache ---------------------------------------------------

    async def get_embedding(
        self, provider: str, model: str, text: str
    ) -> list[float] | None:
        """Return cached embedding for *text*, or *None*."""
        if not self._redis:
            return None
        key = _embedding_key(provider, model, text)
        raw = await self._redis.get(key)
        if raw is not None:
            METRIC_CACHE_HIT.labels(cache="embedding").inc()
            try:
                return json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                logger.warning("Corrupt embedding cache entry for key %s", key)
                return None
        METRIC_CACHE_MISS.labels(cache="embedding").inc()
        return None

    async def set_embedding(
        self, provider: str, model: str, text: str, embedding: list[float]
    ) -> None:
        """Store *embedding* for *text* in Redis."""
        if not self._redis:
            return
        key = _embedding_key(provider, model, text)
        await self._redis.set(key, json.dumps(embedding), ttl=CACHE_TTL_EMBEDDING)

    # -- Search result cache -----------------------------------------------

    async def get_search_results(
        self, org_id: str, query: str, mode: str, collection: str
    ) -> list[SearchResult] | None:
        """Return cached search results, or *None*."""
        if not self._redis:
            return None
        key = _search_key(org_id, query, mode, collection)
        raw = await self._redis.get(key)
        if raw is not None:
            METRIC_CACHE_HIT.labels(cache="search").inc()
            try:
                data: list[dict[str, Any]] = json.loads(raw)
                return [SearchResult(**item) for item in data]
            except (json.JSONDecodeError, TypeError, ValueError) as exc:
                logger.warning("Corrupt search cache entry for key %s: %s", key, exc)
                return None
        METRIC_CACHE_MISS.labels(cache="search").inc()
        return None

    async def set_search_results(
        self,
        org_id: str,
        query: str,
        mode: str,
        collection: str,
        results: Sequence[SearchResult],
    ) -> None:
        """Store *results* for the given parameters in Redis."""
        if not self._redis:
            return
        key = _search_key(org_id, query, mode, collection)
        raw = json.dumps([r.model_dump() for r in results])
        await self._redis.set(key, raw, ttl=CACHE_TTL_SEARCH)

    # -- Reranker cache (in-memory LRU) ------------------------------------

    def get_reranker_score(self, query: str, document: str) -> float | None:
        """Return cached reranker score for (query, document), or *None*."""
        key = _md5(query) + _md5(document)
        import time

        score = self._reranker_lru.get(key, time.time())
        if score is not None:
            METRIC_CACHE_HIT.labels(cache="reranker").inc()
        else:
            METRIC_CACHE_MISS.labels(cache="reranker").inc()
        return score

    def set_reranker_score(self, query: str, document: str, score: float) -> None:
        """Cache a reranker score for (query, document)."""
        key = _md5(query) + _md5(document)
        import time

        self._reranker_lru.put(key, score, time.time())

    # -- Admin helpers -----------------------------------------------------

    async def clear_embedding_cache(self) -> None:
        """Flush all embedding cache entries from Redis."""
        if not self._redis:
            return
        await self._clear_prefix(CACHE_PREFIX_EMBEDDING)

    async def clear_search_cache(self) -> None:
        """Flush all search cache entries from Redis."""
        if not self._redis:
            return
        await self._clear_prefix(CACHE_PREFIX_SEARCH)

    def clear_reranker_cache(self) -> None:
        """Clear the in-memory reranker LRU."""
        self._reranker_lru.clear()

    async def _clear_prefix(self, prefix: str) -> None:
        """Delete all keys matching *prefix* via SCAN."""
        if not self._redis or not self._redis.client:
            return
        cursor = 0
        while True:
            cursor, keys = await self._redis.client.scan(  # type: ignore[union-attr]
                cursor=cursor, match=f"{prefix}*", count=100
            )
            if keys:
                await self._redis.client.delete(*keys)  # type: ignore[union-attr]
            if cursor == 0:
                break
