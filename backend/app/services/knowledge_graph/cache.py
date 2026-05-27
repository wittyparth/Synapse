"""Graph query result cache — Redis-backed with no-op fallback.

Provides optional caching for expensive graph queries (subgraph, entity detail).
When Redis is unavailable or caching is disabled, all methods return None.
"""

from __future__ import annotations

import json
import logging
from typing import Any
from uuid import UUID

from app.clients.redis import RedisClient
from app.core.config import settings

logger = logging.getLogger(__name__)


class GraphQueryCache:
    """Redis-backed cache for graph query results.

    Usage::

        cache = GraphQueryCache(redis)
        subgraph = await cache.get_subgraph(org_id, entity_id, depth=2)
        if subgraph is None:
            subgraph = await querier.get_entity_subgraph(...)
            await cache.set_subgraph(org_id, entity_id, depth=2, subgraph)
    """

    def __init__(self, redis: RedisClient | None) -> None:
        self.redis = redis
        self._enabled: bool = (
            redis is not None and bool(settings.KG_QUERIER_ENABLE_CACHE)
        )

    # ------------------------------------------------------------------
    # Subgraph cache
    # ------------------------------------------------------------------

    def _subgraph_key(self, org_id: UUID, entity_id: UUID, depth: int) -> str:
        return f"kg:subgraph:{org_id}:{entity_id}:d{depth}"

    async def get_subgraph(
        self,
        org_id: UUID,
        entity_id: UUID,
        depth: int,
    ) -> dict[str, Any] | None:
        """Get cached subgraph or None on miss/disabled."""
        if not self._enabled:
            return None
        redis = self.redis
        if redis is None:
            return None
        key = self._subgraph_key(org_id, entity_id, depth)
        try:
            data = await redis.get(key)
            if data:
                logger.debug("Subgraph cache HIT: %s", key)
                return json.loads(data)
        except Exception:
            logger.exception("Subgraph cache get failed for key: %s", key)
        return None

    async def set_subgraph(
        self,
        org_id: UUID,
        entity_id: UUID,
        depth: int,
        subgraph: dict[str, Any],
    ) -> None:
        """Store subgraph in cache with configured TTL."""
        if not self._enabled:
            return
        redis = self.redis
        if redis is None:
            return
        key = self._subgraph_key(org_id, entity_id, depth)
        try:
            await redis.set(
                key,
                json.dumps(subgraph, default=str),
                ttl=settings.KG_QUERIER_CACHE_TTL_SUBGRAPH,
            )
        except Exception:
            logger.exception("Subgraph cache set failed for key: %s", key)

    # ------------------------------------------------------------------
    # Entity detail cache
    # ------------------------------------------------------------------

    def _entity_key(self, org_id: UUID, entity_id: UUID) -> str:
        return f"kg:entity:{org_id}:{entity_id}"

    async def get_entity(
        self, org_id: UUID, entity_id: UUID
    ) -> dict[str, Any] | None:
        """Get cached entity or None on miss/disabled."""
        if not self._enabled:
            return None
        redis = self.redis
        if redis is None:
            return None
        key = self._entity_key(org_id, entity_id)
        try:
            data = await redis.get(key)
            if data:
                return json.loads(data)
        except Exception:
            logger.exception("Entity cache get failed for key: %s", key)
        return None

    async def set_entity(
        self, org_id: UUID, entity_id: UUID, entity: dict[str, Any]
    ) -> None:
        """Store entity in cache with configured TTL."""
        if not self._enabled:
            return
        redis = self.redis
        if redis is None:
            return
        key = self._entity_key(org_id, entity_id)
        try:
            await redis.set(
                key,
                json.dumps(entity, default=str),
                ttl=settings.KG_QUERIER_CACHE_TTL_ENTITY,
            )
        except Exception:
            logger.exception("Entity cache set failed for key: %s", key)

    async def invalidate_entity(self, org_id: UUID, entity_id: UUID) -> None:
        """Invalidate cached entity (e.g. on update/version change)."""
        if not self._enabled:
            return
        redis = self.redis
        if redis is None:
            return
        key = self._entity_key(org_id, entity_id)
        try:
            await redis.delete(key)
        except Exception:
            logger.exception("Entity cache invalidate failed for key: %s", key)
