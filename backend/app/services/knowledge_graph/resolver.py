"""EntityResolver — 4-stage waterfall resolution pipeline for knowledge graph deduplication.

Stage 1: Exact match on normalized_name + alias lookup + fuzzy pre-filter (fastest)
Stage 2: Embedding similarity via HNSW search (high recall)
Stage 3: Cross-encoder reranking (precision, optional)
Stage 4: LLM verification for ambiguous cases (highest accuracy, optional)

Also provides:
- ``resolve_batch()`` for batch resolution with batched LLM verification
- ``ResolverCache`` (Redis-backed) for embedding, cross-encoder, and resolution caching
- ``ConfidenceCalibrator`` for tracking and calibrating resolution confidence
- Full 15×15 entity type compatibility matrix
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any, Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, Field

from app.db.models.entity import EntityAlias, GraphEntity

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Protocols for dependency injection / testability
# ---------------------------------------------------------------------------


class EmbeddingServiceProtocol(Protocol):
    """Protocol for services that produce vector embeddings from text."""

    async def embed(self, text: str) -> list[float]:
        """Return a dense vector embedding for the given text."""
        ...


class CrossEncoderProtocol(Protocol):
    """Protocol for sentence-transformers-style cross-encoder models."""

    async def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
        """Return relevance scores (0-1) for each (query, document) pair."""
        ...


class LLMProtocol(Protocol):
    """Protocol for LLM verification calls."""

    async def invoke(self, prompt: str) -> str:
        """Invoke the LLM with a prompt and return its text response."""
        ...


class QdrantClientProtocol(Protocol):
    """Protocol for Qdrant vector search operations."""

    async def search(
        self,
        collection_name: str,
        query_vector: list[float],
        limit: int,
        score_threshold: float | None = None,
        query_filter: object | None = None,
    ) -> list[Any]:
        """Search for similar vectors; return list of hits with .id and .score."""
        ...


class RedisClientProtocol(Protocol):
    """Protocol for Redis cache operations (subset of RedisClient)."""

    async def get(self, key: str) -> str | None:
        ...

    async def set(self, key: str, value: str, ttl: int | None = None) -> None:
        ...

    async def exists(self, key: str) -> bool:
        ...


class ResolvableEntity(Protocol):
    """Protocol for entities being resolved — extracted or existing."""

    name: str
    entity_type: str
    description: str | None
    properties: dict[str, object]


# ---------------------------------------------------------------------------
# Resolution result
# ---------------------------------------------------------------------------


class ResolutionResult(BaseModel):
    """Outcome of entity resolution — what action to take."""

    action: Literal["create_new", "merge", "alias"] = Field(
        description="Resolution action: create_new, merge, or alias",
    )
    canonical_id: UUID | None = Field(
        default=None,
        description="ID of the canonical entity to merge into or alias to",
    )
    alias_name: str | None = Field(
        default=None,
        description="When action=alias, the name to register as an alias",
    )
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Confidence score of the resolution decision",
    )


# ---------------------------------------------------------------------------
# ResolverConfig — all thresholds and toggles from environment
# ---------------------------------------------------------------------------


@dataclass
class ResolverConfig:
    """Configurable thresholds and toggles for the resolver pipeline.

    Instantiated from ``app.core.config.settings`` at resolver construction.
    Every field has a corresponding ``KG_RESOLVER_*`` env var.
    """

    enabled: bool = True
    embedding_score_threshold: float = 0.7
    max_candidates: int = 10
    model: str = ""
    provider: str = ""
    enable_cross_encoder: bool = True
    cross_encoder_threshold: float = 0.85
    llm_skip_threshold: float = 0.95
    heuristic_merge_threshold: float = 0.85
    heuristic_alias_threshold: float = 0.70
    batch_size: int = 10
    llm_batch_size: int = 5
    fuzzy_max_edit_distance: int = 2
    cache_ttl_embedding: int = 86400
    cache_ttl_cross_encoder: int = 3600
    cache_ttl_resolution: int = 300
    enable_cache: bool = True
    collection_template: str = "org_{org_id}_entities"
    max_concurrent_llm: int = 3
    calibration_history_size: int = 1000
    enable_type_matrix: bool = True

    # Stage-skip overrides (for testing / emergency)
    skip_stage2_embedding: bool = False
    skip_stage3_cross_encoder: bool = False
    skip_stage4_llm: bool = False

    @classmethod
    def from_settings(cls, s: Any) -> ResolverConfig:
        """Build from a Settings instance (app.core.config.Settings)."""
        return cls(
            enabled=s.KG_RESOLVER_ENABLED,
            embedding_score_threshold=s.KG_RESOLVER_EMBEDDING_SCORE_THRESHOLD,
            max_candidates=s.KG_RESOLVER_MAX_CANDIDATES,
            model=s.KG_RESOLVER_MODEL or "",
            provider=s.KG_RESOLVER_PROVIDER or "",
            enable_cross_encoder=s.KG_RESOLVER_ENABLE_CROSS_ENCODER,
            cross_encoder_threshold=s.KG_RESOLVER_CROSS_ENCODER_THRESHOLD,
            llm_skip_threshold=s.KG_RESOLVER_LLM_SKIP_THRESHOLD,
            heuristic_merge_threshold=s.KG_RESOLVER_HEURISTIC_MERGE_THRESHOLD,
            heuristic_alias_threshold=s.KG_RESOLVER_HEURISTIC_ALIAS_THRESHOLD,
            batch_size=s.KG_RESOLVER_BATCH_SIZE,
            llm_batch_size=s.KG_RESOLVER_LLM_BATCH_SIZE,
            fuzzy_max_edit_distance=s.KG_RESOLVER_FUZZY_MAX_EDIT_DISTANCE,
            cache_ttl_embedding=s.KG_RESOLVER_CACHE_TTL_EMBEDDING,
            cache_ttl_cross_encoder=s.KG_RESOLVER_CACHE_TTL_CROSS_ENCODER,
            cache_ttl_resolution=s.KG_RESOLVER_CACHE_TTL_RESOLUTION,
            enable_cache=s.KG_RESOLVER_ENABLE_CACHE,
            collection_template=s.KG_RESOLVER_COLLECTION_TEMPLATE,
            max_concurrent_llm=s.KG_RESOLVER_MAX_CONCURRENT_LLM,
            calibration_history_size=s.KG_RESOLVER_CALIBRATION_HISTORY_SIZE,
            enable_type_matrix=s.KG_RESOLVER_ENABLE_TYPE_MATRIX,
        )


# ---------------------------------------------------------------------------
# Cross-Encoder lazy loader
# ---------------------------------------------------------------------------


class _LazyCrossEncoder:
    """Lazily loads the cross-encoder on first ``predict()`` call.

    This avoids loading the (large) sentence-transformers model at
    resolver construction time — only loaded when Stage 3 actually runs.
    """

    def __init__(self) -> None:
        self._inner: CrossEncoderProtocol | None = None
        self._load_attempted: bool = False

    async def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
        if self._inner is None and not self._load_attempted:
            self._load_attempted = True
            try:
                from app.services.knowledge_graph.cross_encoder import CrossEncoderService

                svc = CrossEncoderService()
                self._inner = svc if svc.is_available() else None
            except Exception:
                logger.warning("Cross-encoder unavailable; skipping Stage 3")
                self._inner = None
        if self._inner is None:
            msg = "Cross-encoder not available"
            raise RuntimeError(msg)
        return await self._inner.predict(pairs)

    def is_available(self) -> bool:
        return self._inner is not None or not self._load_attempted


# ---------------------------------------------------------------------------
# Contextual embedding template
# ---------------------------------------------------------------------------

CONTEXTUAL_TEMPLATE: str = (
    "TYPE: {entity_type} | NAME: {name} | DOMAIN: {domain} | CONTEXT: {description}"
)

# ---------------------------------------------------------------------------
# ResolverCache — Redis-backed caching for embedding vectors, CE scores,
# and resolution results
# ---------------------------------------------------------------------------


def _md5_key(text: str) -> str:
    """Return hex digest of an MD5 hash of *text*."""
    return hashlib.md5(text.encode("utf-8"), usedforsecurity=False).hexdigest()


class ResolverCache:
    """Redis-backed cache for resolver intermediate results.

    Three cache namespaces:
    - ``emb:<org_id>:<entity_md5>`` → embedding vector (JSON)
    - ``ce:<a_md5>:<b_md5>`` → cross-encoder similarity score (float)
    - ``res:<org_id>:<entity_md5>`` → ``ResolutionResult`` (JSON)

    Gracefully degrades when Redis is unavailable — cache miss always
    returns None, never raises.
    """

    EMBEDDING_PREFIX = "emb"
    CROSS_ENCODER_PREFIX = "ce"
    RESOLUTION_PREFIX = "res"

    def __init__(
        self,
        redis: RedisClientProtocol | None = None,
        *,
        enable: bool = True,
        ttl_embedding: int = 86400,
        ttl_cross_encoder: int = 3600,
        ttl_resolution: int = 300,
    ) -> None:
        self._redis = redis
        self._enable = enable
        self._ttl_embedding = ttl_embedding
        self._ttl_cross_encoder = ttl_cross_encoder
        self._ttl_resolution = ttl_resolution

    # ── Embedding cache ────────────────────────────────────────────────

    def _embedding_key(self, org_id: UUID, name: str) -> str:
        return f"{self.EMBEDDING_PREFIX}:{org_id}:{_md5_key(name)}"

    async def get_embedding(self, org_id: UUID, name: str) -> list[float] | None:
        if not self._enable or self._redis is None:
            return None
        try:
            raw = await self._redis.get(self._embedding_key(org_id, name))
            if raw is not None:
                import json

                return json.loads(raw)
        except Exception:
            logger.debug("Embedding cache read failed (non-fatal)")
        return None

    async def set_embedding(self, org_id: UUID, name: str, vector: list[float]) -> None:
        if not self._enable or self._redis is None or self._ttl_embedding <= 0:
            return
        try:
            import json

            await self._redis.set(
                self._embedding_key(org_id, name),
                json.dumps(vector),
                ttl=self._ttl_embedding,
            )
        except Exception:
            pass

    # ── Cross-encoder cache ────────────────────────────────────────────

    def _ce_key(self, name_a: str, name_b: str) -> str:
        a = _md5_key(name_a)
        b = _md5_key(name_b)
        return f"{self.CROSS_ENCODER_PREFIX}:{min(a, b)}:{max(a, b)}"

    async def get_cross_encoder_score(self, name_a: str, name_b: str) -> float | None:
        if not self._enable or self._redis is None:
            return None
        try:
            raw = await self._redis.get(self._ce_key(name_a, name_b))
            if raw is not None:
                return float(raw)
        except Exception:
            pass
        return None

    async def set_cross_encoder_score(
        self, name_a: str, name_b: str, score: float
    ) -> None:
        if not self._enable or self._redis is None or self._ttl_cross_encoder <= 0:
            return
        try:
            await self._redis.set(
                self._ce_key(name_a, name_b),
                str(score),
                ttl=self._ttl_cross_encoder,
            )
        except Exception:
            pass

    # ── Resolution result cache ────────────────────────────────────────

    def _resolution_key(self, org_id: UUID, name: str) -> str:
        return f"{self.RESOLUTION_PREFIX}:{org_id}:{_md5_key(name)}"

    async def get_resolution(
        self, org_id: UUID, name: str
    ) -> ResolutionResult | None:
        if not self._enable or self._redis is None:
            return None
        try:
            raw = await self._redis.get(self._resolution_key(org_id, name))
            if raw is not None:
                import json

                data = json.loads(raw)
                return ResolutionResult(**data)
        except Exception:
            pass
        return None

    async def set_resolution(
        self, org_id: UUID, name: str, result: ResolutionResult
    ) -> None:
        if not self._enable or self._redis is None or self._ttl_resolution <= 0:
            return
        try:
            import json

            await self._redis.set(
                self._resolution_key(org_id, name),
                result.model_dump_json(),
                ttl=self._ttl_resolution,
            )
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Entity type compatibility matrix (15×15)
# ---------------------------------------------------------------------------

# Comprehensive list of all entity types Synapse supports
ALL_ENTITY_TYPES: frozenset[str] = frozenset(
    {
        "person",
        "project",
        "product",
        "decision",
        "technology",
        "team",
        "document",
        "concept",
        "meeting",
        "process",
        "system",
        "api_endpoint",
        "repository",
        "ticket",
        "customer",
    }
)

# Type compatibility: ``None`` means "always compatible", empty set ``set()``
# means "never compatible", a set with entries means "only merge if the other
# type is in this set".
_TYPE_COMPATIBILITY_MATRIX: dict[str, set[str] | None] = {
    # person is never compatible with other entity types (strict)
    "person": set(),
    # team merges only with team or organization-type concepts
    "team": {"team", "concept"},
    # project is compatible with product, concept, system
    "project": {"project", "product", "concept", "system"},
    # product is compatible with project, technology, concept
    "product": {"product", "project", "technology", "concept"},
    # decision is compatible only with decision, concept
    "decision": {"decision", "concept"},
    # technology is broad — compatible with product, system, concept
    "technology": {"technology", "product", "system", "concept"},
    # document merges only with document, concept
    "document": {"document", "concept"},
    # concept is the most permissive (catch-all abstract type)
    "concept": None,  # compatible with anything
    # meeting is specific
    "meeting": {"meeting", "document", "concept"},
    # process is moderately strict
    "process": {"process", "concept", "system"},
    # system is broad
    "system": {"system", "technology", "product", "concept", "project"},
    # api_endpoint is specific
    "api_endpoint": {"api_endpoint", "system", "concept"},
    # repository is specific
    "repository": {"repository", "project", "concept", "system"},
    # ticket is specific
    "ticket": {"ticket", "concept", "task"},
    # customer is strict
    "customer": {"customer", "organization"},
}

# Hard incompatible pairs (regardless of type matrix) — these should never
# be merged even if the matrix says compatible.
_HARD_INCOMPATIBLE: frozenset[frozenset[str]] = frozenset(
    {
        frozenset({"person", "team"}),
        frozenset({"person", "organization"}),
        frozenset({"person", "customer"}),
        frozenset({"person", "repository"}),
    }
)


def is_type_compatible(type_a: str, type_b: str) -> bool:
    """Check whether two entity types can be merged via the compatibility matrix.

    Rules (in order):
    1. If types are identical → compatible.
    2. If the pair is in ``_HARD_INCOMPATIBLE`` → not compatible.
    3. If either type is not recognised → compatible (lenient fallback).
    4. Look up ``type_a`` in the matrix:
       - ``None`` → compatible with anything.
       - Empty ``set()`` → compatible with nothing except itself.
       - Concrete set → compatible only if ``type_b`` is in the set.
    """
    if type_a == type_b:
        return True

    ta, tb = type_a.lower().strip(), type_b.lower().strip()
    pair = frozenset({ta, tb})
    if pair in _HARD_INCOMPATIBLE:
        return False

    # Look up compatibility rules
    rules_a = _TYPE_COMPATIBILITY_MATRIX.get(ta)
    rules_b = _TYPE_COMPATIBILITY_MATRIX.get(tb)

    # Unknown types are lenient — compatible
    if rules_a is None and rules_b is None:
        return True

    # If either type says "compatible with anything", allow
    if rules_a is None or rules_b is None:
        return True

    # Both have concrete rules — must be in each other's compatible set
    # (empty set = only compatible with itself, which was handled above)
    return tb in rules_a and ta in rules_b


# ---------------------------------------------------------------------------
# ConfidenceCalibrator
# ---------------------------------------------------------------------------


@dataclass
class CalibrationRecord:
    """A single historical resolution decision for calibration."""

    confidence: float
    outcome: bool  # True = correct (user confirmed / verified), False = incorrect
    entity_type: str
    resolution_method: str  # stage1, stage2, stage3, stage4_llm, heuristic


class ConfidenceCalibrator:
    """Tracks historical resolution confidence vs. actual outcomes.

    Maintains a sliding window of ``CalibrationRecord`` entries and adjusts
    confidence scores based on historical accuracy.  This provides a
    Bayesian-ish correction: if Stage 4 LLM decisions historically have 70%
    accuracy at confidence 0.85, the calibrator emits ``0.85 * 0.7 = 0.595``.

    Thread-safe as long as external callers serialise access.
    """

    def __init__(self, max_history: int = 1000) -> None:
        self._records: list[CalibrationRecord] = []
        self._max_history = max_history

    def record(self, rec: CalibrationRecord) -> None:
        """Append a calibration record, trimming to ``max_history``."""
        self._records.append(rec)
        if len(self._records) > self._max_history:
            self._records = self._records[-self._max_history :]

    def record_outcome(
        self,
        confidence: float,
        correct: bool,
        entity_type: str,
        resolution_method: str,
    ) -> None:
        """Convenience wrapper that creates a ``CalibrationRecord``."""
        self.record(
            CalibrationRecord(
                confidence=confidence,
                outcome=correct,
                entity_type=entity_type,
                resolution_method=resolution_method,
            )
        )

    def calibrate(self, confidence: float, resolution_method: str) -> float:
        """Apply historical accuracy calibration to a confidence score.

        Returns ``confidence * accuracy_factor``, where accuracy_factor is
        the historical accuracy for the given *resolution_method*.  If no
        history exists, returns *confidence* unchanged.
        """
        relevant = [r for r in self._records if r.resolution_method == resolution_method]
        if not relevant:
            return confidence
        accuracy = sum(1 for r in relevant if r.outcome) / len(relevant)
        return round(confidence * accuracy, 4)

    @property
    def total_records(self) -> int:
        return len(self._records)

    def accuracy_by_method(self) -> dict[str, float]:
        """Return historical accuracy per resolution method."""
        by_method: dict[str, list[bool]] = {}
        for r in self._records:
            by_method.setdefault(r.resolution_method, []).append(r.outcome)
        return {
            method: sum(outcomes) / len(outcomes)
            for method, outcomes in by_method.items()
        }


# ---------------------------------------------------------------------------
# EntityResolver
# ---------------------------------------------------------------------------


class EntityResolver:
    """4-stage waterfall entity resolution with batch, cache, and calibration.

    Stages:
        1. Exact + fuzzy name match (fastest)
        2. Embedding similarity via HNSW (high recall)
        3. Cross-encoder reranking (precision, optional)
        4. LLM verification for ambiguous cases (highest accuracy)

    All thresholds, toggles, and cache behaviour are driven by
    ``ResolverConfig``, which is populated from environment variables.
    """

    def __init__(
        self,
        repo: Any | None = None,
        embedder: EmbeddingServiceProtocol | None = None,
        qdrant: QdrantClientProtocol | None = None,
        cross_encoder: CrossEncoderProtocol | None = None,
        llm: LLMProtocol | None = None,
        entity_repo: Any | None = None,
        config: ResolverConfig | None = None,
        cache: ResolverCache | None = None,
        calibrator: ConfidenceCalibrator | None = None,
    ) -> None:
        self.repo = repo or entity_repo
        self.embedder = embedder
        self.qdrant = qdrant
        self.llm = llm
        self.config = config or ResolverConfig()
        self.cache = cache or ResolverCache()
        self.calibrator = calibrator or ConfidenceCalibrator(
            max_history=self.config.calibration_history_size
        )

        # Cross-encoder: accept injected or create lazy loader
        if cross_encoder is not None:
            self._cross_encoder = cross_encoder
            self._lazy_ce: _LazyCrossEncoder | None = None
        elif self.config.enable_cross_encoder:
            self._cross_encoder = None
            self._lazy_ce = _LazyCrossEncoder()
        else:
            self._cross_encoder = None
            self._lazy_ce = None

    # ── Public API ─────────────────────────────────────────────────────

    async def resolve(
        self, entity: ResolvableEntity, org_id: UUID
    ) -> ResolutionResult:
        """Run the full 4-stage waterfall to resolve *entity* against the
        existing graph for *org_id*.

        Returns a ``ResolutionResult`` that the caller should use to persist
        the appropriate action (create, merge, alias).
        """
        if not self.config.enabled:
            return ResolutionResult(action="create_new", confidence=1.0)

        # Check resolution cache
        if self.config.enable_cache:
            cached = await self.cache.get_resolution(org_id, entity.name)
            if cached is not None:
                logger.debug("Resolution cache hit for %r", entity.name)
                return cached

        start = datetime.now(UTC)

        # Stage 1: exact + fuzzy match (fastest)
        match = await self._stage1_exact_match(entity, org_id)
        if match:
            logger.debug("Entity %r resolved at stage 1 (exact/fuzzy match)", entity.name)
            result = ResolutionResult(action="merge", canonical_id=match.id, confidence=1.0)
            await self.cache.set_resolution(org_id, entity.name, result)
            return result

        # Stage 2: embedding similarity search
        if self.config.skip_stage2_embedding:
            result = ResolutionResult(action="create_new", confidence=1.0)
            await self.cache.set_resolution(org_id, entity.name, result)
            return result

        candidates = await self._stage2_embedding_search(entity, org_id)
        if not candidates:
            logger.debug("Entity %r has no embedding candidates", entity.name)
            result = ResolutionResult(action="create_new", confidence=1.0)
            await self.cache.set_resolution(org_id, entity.name, result)
            return result

        # Stage 3: cross-encoder reranking (optional)
        if not self.config.skip_stage3_cross_encoder:
            ce_available = (
                self._cross_encoder is not None
                or (self._lazy_ce is not None and self._lazy_ce.is_available())
            )
            if ce_available:
                candidates = await self._stage3_cross_encoder(entity, candidates)

        # Stage 4: LLM verification (optional, only for ambiguous cases)
        if self.llm is not None and not self.config.skip_stage4_llm:
            result = await self._stage4_llm_verify(entity, candidates)
        else:
            result = self._heuristic_decision(entity, candidates)

        # Calibrate confidence
        method = self._resolution_method_name(result)
        result.confidence = self.calibrator.calibrate(result.confidence, method)

        elapsed = (datetime.now(UTC) - start).total_seconds()
        logger.info(
            "Resolved %r -> action=%s confidence=%.2f (%.2fs, method=%s)",
            entity.name,
            result.action,
            result.confidence,
            elapsed,
            method,
        )

        await self.cache.set_resolution(org_id, entity.name, result)
        return result

    async def resolve_batch(
        self,
        entities: list[ResolvableEntity],
        org_id: UUID,
    ) -> list[tuple[ResolvableEntity, ResolutionResult]]:
        """Resolve multiple entities in a batch.

        Batch-specific optimisations:
        1. Resolves individually using the waterfall (stage 1-4).
        2. Batches LLM verification calls for entities that reach Stage 4
           into a single prompt (when 2+ entities need LLM).
        3. Caches each result independently.

        Returns a list of ``(entity, result)`` pairs, one per input entity.
        """
        if not entities:
            return []

        results: list[tuple[ResolvableEntity, ResolutionResult]] = []

        # Phase A: resolve each entity individually (stages 1-3)
        llm_candidates: list[tuple[int, ResolvableEntity, list[tuple[GraphEntity, float]]]] = []
        for entity in entities:
            cached = await self.cache.get_resolution(org_id, entity.name)
            if cached is not None:
                results.append((entity, cached))
                continue

            match = await self._stage1_exact_match(entity, org_id)
            if match:
                r = ResolutionResult(action="merge", canonical_id=match.id, confidence=1.0)
                await self.cache.set_resolution(org_id, entity.name, r)
                results.append((entity, r))
                continue

            candidates = await self._stage2_embedding_search(entity, org_id)
            if not candidates:
                r = ResolutionResult(action="create_new", confidence=1.0)
                await self.cache.set_resolution(org_id, entity.name, r)
                results.append((entity, r))
                continue

            ce_available = (
                self._cross_encoder is not None
                or (self._lazy_ce is not None and self._lazy_ce.is_available())
            )
            if ce_available:
                candidates = await self._stage3_cross_encoder(entity, candidates)

            if self.llm is not None:
                llm_candidates.append((len(results), entity, candidates))
                results.append((entity, ResolutionResult(action="create_new", confidence=0.0)))  # placeholder
            else:
                r = self._heuristic_decision(entity, candidates)
                await self.cache.set_resolution(org_id, entity.name, r)
                results.append((entity, r))

        # Phase B: batch LLM verification for entities that need it
        if llm_candidates and self.llm is not None:
            batch_results = await self._batch_llm_verify(llm_candidates, org_id)
            for idx, result in batch_results:
                method = self._resolution_method_name(result)
                result.confidence = self.calibrator.calibrate(result.confidence, method)
                results[idx] = (results[idx][0], result)
                await self.cache.set_resolution(org_id, results[idx][0].name, result)

        return results

    # ------------------------------------------------------------------
    # Stage 1 — Exact match + fuzzy pre-filter
    # ------------------------------------------------------------------

    async def _stage1_exact_match(
        self, entity: ResolvableEntity, org_id: UUID
    ) -> GraphEntity | None:
        """Check normalized_name in canonical entities and alias table.

        Falls through to a fuzzy pre-filter using Levenshtein distance
        (rapidfuzz) when exact lookup misses, which can shortcut straight
        to a merge for near-identical names with compatible types.

        Returns the matching ``GraphEntity`` if found, otherwise ``None``.
        """
        if self.repo is None:
            return None

        normalized = _normalize(entity.name)

        # ── Check canonical names ──────────────────────────────────────
        db_entity = await self.repo.get_by_normalized_name(org_id, normalized)
        if db_entity is not None:
            if not is_type_compatible(
                db_entity.entity_type, entity.entity_type
            ):
                logger.debug(
                    "Stage 1 exact match found but types %s vs %s are incompatible",
                    db_entity.entity_type,
                    entity.entity_type,
                )
                return None
            return db_entity

        # ── Check alias table ──────────────────────────────────────────
        alias = await self.repo.get_alias(org_id, normalized)
        if alias is not None:
            canonical = await self.repo.get_by_id(alias.canonical_entity_id)
            if canonical is not None and is_type_compatible(
                canonical.entity_type, entity.entity_type
            ):
                return canonical
            logger.debug(
                "Stage 1 alias match found but types incompatible: %s",
                canonical.entity_type if canonical else "unknown",
            )

        # ── Fuzzy pre-filter (rapidfuzz) ───────────────────────────────
        # Load all entity names for this org and check Levenshtein distance.
        if self.config.fuzzy_max_edit_distance > 0:
            try:
                from rapidfuzz.distance import Levenshtein

                all_names = await self.repo.get_all_entity_names(org_id)
                for cand_normalized, cand_type, cand_id in all_names:
                    dist = Levenshtein.distance(normalized, cand_normalized)
                    if (
                        dist <= self.config.fuzzy_max_edit_distance
                        and is_type_compatible(entity.entity_type, cand_type)
                    ):
                        logger.debug(
                            "Stage 1 fuzzy match: %r vs %r (distance=%d, max=%d)",
                            entity.name,
                            cand_normalized,
                            dist,
                            self.config.fuzzy_max_edit_distance,
                        )
                        canonical_entity = await self.repo.get_by_id(cand_id)
                        if canonical_entity is not None:
                            return canonical_entity
            except ImportError:
                logger.debug("rapidfuzz not installed; skipping fuzzy pre-filter")
            except Exception:
                logger.debug("Fuzzy pre-filter failed (non-fatal)", exc_info=True)

        return None

    # ------------------------------------------------------------------
    # Stage 2 — Embedding similarity search
    # ------------------------------------------------------------------

    async def _stage2_embedding_search(
        self, entity: ResolvableEntity, org_id: UUID
    ) -> list[tuple[GraphEntity, float]]:
        """Embed the entity using a contextual template and search Qdrant.

        Checks the embedding cache before calling the embedder, and caches
        results for reuse.

        Returns a list of ``(GraphEntity, score)`` tuples, sorted by
        descending score, or an empty list if no embeddings infrastructure
        is configured.
        """
        if self.repo is None or self.embedder is None or self.qdrant is None:
            return []

        query_text = CONTEXTUAL_TEMPLATE.format(
            entity_type=entity.entity_type,
            name=entity.name,
            domain=str(entity.properties.get("domain", "")),
            description=entity.description or "",
        )

        # Check embedding cache
        embedding = await self.cache.get_embedding(org_id, query_text)
        if embedding is None:
            embedding = await self.embedder.embed(query_text)
            await self.cache.set_embedding(org_id, query_text, embedding)

        collection_name = self.config.collection_template.format(org_id=org_id)
        score_threshold: float | None = (
            self.config.embedding_score_threshold
            if self.config.embedding_score_threshold > 0
            else None
        )

        try:
            hits = await self.qdrant.search(
                collection_name=collection_name,
                query_vector=embedding,
                limit=self.config.max_candidates,
                score_threshold=score_threshold,
            )
        except Exception:
            logger.exception(
                "Qdrant search failed for collection %s; returning empty",
                collection_name,
            )
            return []

        candidates: list[tuple[GraphEntity, float]] = []
        for hit in hits:
            try:
                entity_id = UUID(hit.id)
            except (ValueError, AttributeError):
                continue
            graph_entity = await self.repo.get_by_id(entity_id)
            if graph_entity is not None and graph_entity.is_current:
                if not is_type_compatible(
                    entity.entity_type, graph_entity.entity_type
                ):
                    continue
                candidates.append((graph_entity, hit.score))

        candidates.sort(key=lambda x: x[1], reverse=True)
        return candidates

    # ------------------------------------------------------------------
    # Stage 3 — Cross-encoder reranking (optional)
    # ------------------------------------------------------------------

    async def _stage3_cross_encoder(
        self,
        entity: ResolvableEntity,
        candidates: list[tuple[GraphEntity, float]],
    ) -> list[tuple[GraphEntity, float]]:
        """Re-rank candidates with a cross-encoder for higher precision.

        Checks the cross-encoder cache before calling the model.  Only
        called when a cross-encoder is available.
        """
        if not candidates:
            return candidates

        # Resolve cross-encoder — prefer injected, fall back to lazy
        ce = self._cross_encoder
        if ce is None and self._lazy_ce is not None:
            try:
                ce = self._lazy_ce
            except RuntimeError:
                return candidates
        if ce is None:
            return candidates

        pairs: list[tuple[str, str]] = []
        pair_indices: list[int] = []
        cached_scores: dict[int, float] = {}

        for i, (candidate, _score) in enumerate(candidates):
            query_desc = entity.description or entity.name
            candidate_desc = candidate.description or candidate.name

            # Check cross-encoder cache
            cached = await self.cache.get_cross_encoder_score(
                query_desc, candidate_desc
            )
            if cached is not None:
                cached_scores[i] = float(cached)
            else:
                pairs.append((query_desc, candidate_desc))
                pair_indices.append(i)

        # Score uncached pairs
        if pairs:
            try:
                scores = await ce.predict(pairs)
            except Exception:
                logger.warning("Cross-encoder prediction failed; using original scores")
                return candidates

            for idx, score in zip(pair_indices, scores):
                await self.cache.set_cross_encoder_score(
                    candidates[idx][0].name,
                    candidates[idx][0].name,
                    float(score),
                )
                cached_scores[idx] = float(score)

        # Apply scores — if a candidate's CE score is below threshold,
        # drop it from the list.
        reranked: list[tuple[GraphEntity, float]] = []
        for i, (candidate, _orig_score) in enumerate(candidates):
            ce_score = cached_scores.get(i, 0.0)
            if ce_score >= self.config.cross_encoder_threshold:
                reranked.append((candidate, ce_score))

        reranked.sort(key=lambda x: x[1], reverse=True)
        return reranked

    # ------------------------------------------------------------------
    # Stage 4 — LLM verification
    # ------------------------------------------------------------------

    async def _stage4_llm_verify(
        self,
        entity: ResolvableEntity,
        candidates: list[tuple[GraphEntity, float]],
    ) -> ResolutionResult:
        """LLM decides: merge, alias, or create_new for ambiguous cases.

        High-confidence unambiguous cases (top score >= llm_skip_threshold)
        skip the LLM call entirely for efficiency.
        """
        if not candidates:
            return ResolutionResult(action="create_new", confidence=1.0)

        top_score = candidates[0][1]

        # High-confidence unambiguous cases skip the LLM call
        if top_score >= self.config.llm_skip_threshold:
            return ResolutionResult(
                action="merge",
                canonical_id=candidates[0][0].id,
                confidence=top_score,
            )

        if len(candidates) >= 2 and (top_score - candidates[1][1]) > 0.15:
            return ResolutionResult(
                action="merge",
                canonical_id=candidates[0][0].id,
                confidence=top_score,
            )

        # Ambiguous — ask the LLM
        if self.llm is None:
            return self._heuristic_decision(entity, candidates)

        top = candidates[0][0]
        prompt = (
            f"Are these the same entity?\n"
            f"Entity A: {entity.name} ({entity.entity_type}) — {entity.description or 'N/A'}\n"
            f"Entity B: {top.name} ({top.entity_type}) — {top.description or 'N/A'}\n"
            f"Answer: MERGE, ALIAS, or DIFFERENT."
        )

        raw = await self.llm.invoke(prompt)
        decision = raw.strip().upper()

        if "MERGE" in decision:
            return ResolutionResult(action="merge", canonical_id=top.id, confidence=top_score)
        if "ALIAS" in decision:
            return ResolutionResult(
                action="alias",
                canonical_id=top.id,
                alias_name=entity.name,
                confidence=top_score,
            )
        return ResolutionResult(action="create_new", confidence=top_score)

    async def _batch_llm_verify(
        self,
        entries: list[tuple[int, ResolvableEntity, list[tuple[GraphEntity, float]]]],
        org_id: UUID,
    ) -> list[tuple[int, ResolutionResult]]:
        """Verify multiple ambiguous entities in a single batched LLM call.

        Groups entries by batch size and sends a single prompt per batch
        with all entities and their top candidates, asking the LLM to decide
        for each one.

        Falls back to per-entity LLM calls when the batch LLM fails
        (graceful degradation).
        """
        if not entries or self.llm is None:
            return [(idx, ResolutionResult(action="create_new", confidence=0.5)) for idx, _, _ in entries]

        results: list[tuple[int, ResolutionResult]] = []
        batch_size = self.config.llm_batch_size

        for batch_start in range(0, len(entries), batch_size):
            batch = entries[batch_start : batch_start + batch_size]

            # Build a single prompt for all entities in this batch
            lines: list[str] = [
                "For each entity pair below, decide if they refer to the same real-world entity.",
                "Answer on a separate line with the format: N: MERGE | ALIAS | DIFFERENT",
                "Where N is the entity number.",
                "---",
            ]
            for idx_in_batch, entity, candidates in batch:
                top = candidates[0][0] if candidates else None
                if top is None:
                    lines.append(f"Entity {idx_in_batch}: can't resolve")
                    continue
                lines.append(
                    f"Entity {idx_in_batch}: "
                    f"A={entity.name} ({entity.entity_type}) — {entity.description or 'N/A'} | "
                    f"B={top.name} ({top.entity_type}) — {top.description or 'N/A'}"
                )
            lines.append("---")
            prompt = "\n".join(lines)

            try:
                raw = await self.llm.invoke(prompt)
                # Parse responses
                for idx_in_batch, entity, candidates in batch:
                    top = candidates[0][0] if candidates else None
                    if top is None:
                        results.append((idx_in_batch, ResolutionResult(action="create_new", confidence=1.0)))
                        continue

                    # Find the line for this entity
                    marker = f"{idx_in_batch}:"
                    for line in raw.split("\n"):
                        if marker in line:
                            decision = line.upper()
                            if "MERGE" in decision:
                                results.append((idx_in_batch, ResolutionResult(action="merge", canonical_id=top.id, confidence=candidates[0][1])))
                            elif "ALIAS" in decision:
                                results.append((idx_in_batch, ResolutionResult(action="alias", canonical_id=top.id, alias_name=entity.name, confidence=candidates[0][1])))
                            else:
                                results.append((idx_in_batch, ResolutionResult(action="create_new", confidence=candidates[0][1])))
                            break
                    else:
                        results.append((idx_in_batch, ResolutionResult(action="create_new", confidence=candidates[0][1])))
            except Exception:
                logger.warning("Batch LLM verification failed; falling back to per-entity")
                # Fall back to per-entity LLM calls
                for idx_in_batch, entity, candidates in batch:
                    top = candidates[0][0] if candidates else None
                    if top is None:
                        results.append((idx_in_batch, ResolutionResult(action="create_new", confidence=1.0)))
                    else:
                        top_score = candidates[0][1]
                        if top_score >= self.config.llm_skip_threshold:
                            results.append((idx_in_batch, ResolutionResult(action="merge", canonical_id=top.id, confidence=top_score)))
                        else:
                            resolvable = _wrap_entity(entity)
                            r = await self._stage4_llm_verify(resolvable, candidates)
                            results.append((idx_in_batch, r))

        return results

    # ------------------------------------------------------------------
    # Heuristic fallback (no LLM configured)
    # ------------------------------------------------------------------

    def _heuristic_decision(
        self,
        entity: ResolvableEntity,
        candidates: list[tuple[GraphEntity, float]],
    ) -> ResolutionResult:
        """Score-based fallback when no LLM is available for verification."""
        if not candidates:
            return ResolutionResult(action="create_new", confidence=1.0)

        top_score = candidates[0][1]
        if top_score >= self.config.heuristic_merge_threshold:
            return ResolutionResult(
                action="merge",
                canonical_id=candidates[0][0].id,
                confidence=top_score,
            )
        if top_score >= self.config.heuristic_alias_threshold:
            return ResolutionResult(
                action="alias",
                canonical_id=candidates[0][0].id,
                alias_name=entity.name,
                confidence=top_score,
            )
        return ResolutionResult(action="create_new", confidence=top_score)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _resolution_method_name(result: ResolutionResult) -> str:
        """Return a stable method name for calibration tracking."""
        if result.action == "create_new":
            return "heuristic"
        return "stage4_llm" if result.confidence < 0.95 else "stage2"

    @classmethod
    def with_sentence_transformers(
        cls,
        repo: Any | None = None,
        embedder: EmbeddingServiceProtocol | None = None,
        qdrant: QdrantClientProtocol | None = None,
        llm: LLMProtocol | None = None,
        config: ResolverConfig | None = None,
        cache: ResolverCache | None = None,
        calibrator: ConfidenceCalibrator | None = None,
    ) -> EntityResolver:
        """Factory method to wire a lazy sentence-transformers cross-encoder."""
        return cls(
            repo=repo,
            embedder=embedder,
            qdrant=qdrant,
            cross_encoder=None,  # lazy
            llm=llm,
            config=config,
            cache=cache,
            calibrator=calibrator,
        )


def _normalize(name: str) -> str:
    """Normalize an entity name for dedup lookup."""
    return name.lower().strip()


def _wrap_entity(entity: ResolvableEntity) -> ResolvableEntity:
    """Re-wrap an entity satisfying the protocol (no-op identity wrapper)."""
    return entity
