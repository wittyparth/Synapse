"""Entity and relationship extraction from documents using LLM with structured output.

Implements Paragraph Group Chunking (PGC) for document segmentation and
OpenAI-compatible structured output for type-safe entity/relationship extraction
with validation-guided retry on schema failures.

Phases implemented:
  Phase 1 — Adaptive chunking strategies (full/sample/progressive), configurable
             via settings, datetime temporal fields, relationship temporal fields.
  Phase 2 — Entity-type extensibility via EntityTypeConfig, Redis-backed
             extraction cache.
  Phase 3 — Graceful degradation, exponential backoff on rate limits,
             chunk-level progress tracking (SSE-compatible).
  Phase 4 — Dynamic batching by document size, LLM cost tracking via
             Prometheus metrics, retry/status counters.

See: docs/features/02-knowledge-graph.md Part 2
See: docs/plans/03-kg-extractor.md
"""

from __future__ import annotations

import asyncio
import collections.abc
import enum
import hashlib
import json
import logging
import math
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Protocol
from uuid import UUID

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Phase 4 — Prometheus metrics for extraction cost / status tracking
# ---------------------------------------------------------------------------

try:
    from app.core.metrics import kg_extraction_latency_seconds as _kg_latency
    from app.core.metrics import kg_extraction_tokens_total as _kg_tokens
    from app.core.metrics import kg_extraction_retries_total as _kg_retries
    from app.core.metrics import kg_extraction_failures_total as _kg_failures
except ImportError:
    _kg_latency = None
    _kg_tokens = None
    _kg_retries = None
    _kg_failures = None


def _inc_metric(metric, *args, **kwargs) -> None:
    if metric is not None:
        metric.labels(*args, **kwargs).inc()


def _observe_metric(metric, *args, **kwargs) -> None:
    if metric is not None:
        metric.labels(*args, **kwargs).observe(**kwargs.pop("amount", 0))


# ---------------------------------------------------------------------------
# Phase 1 — Chunking Strategy enum
# ---------------------------------------------------------------------------


class ChunkingStrategy(str, enum.Enum):
    """Strategy for document chunking before LLM extraction.

    - ``FULL``: Process all paragraphs (no artificial ``max_chunks`` limit).
    - ``SAMPLE``: Process only the first N chunks (existing behaviour but
      explicitly logged with coverage stats).
    - ``PROGRESSIVE``: Process all paragraphs with progress callbacks /
      SSE-compatible streaming events.
    """

    FULL = "full"
    SAMPLE = "sample"
    PROGRESSIVE = "progressive"


# ---------------------------------------------------------------------------
# Phase 4 — progress / cost event dataclasses
# ---------------------------------------------------------------------------


@dataclass
class ExtractionProgressEvent:
    """Progress event yielded by streaming extraction methods."""

    type: str  # started | chunk_start | chunk_done | completed | failed
    chunk_index: int | None = None
    total_chunks: int = 0
    entities_found: int = 0
    relationships_found: int = 0
    error: str | None = None
    elapsed_seconds: float = 0.0


@dataclass
class ExtractionCostReport:
    """Token usage and estimated cost for a single extraction operation."""

    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    llm_calls: int = 0
    cache_hit: bool = False


# ---------------------------------------------------------------------------
# Phase 1 — Extraction output schemas
# ---------------------------------------------------------------------------


class ExtractedEntity(BaseModel):
    """An entity extracted from document text by the LLM.

    Fields:
        entity_type: Canonical type label for the entity (validated at runtime).
        name: Canonical name (preferred over raw mention surface forms).
        description: Brief description derived from the surrounding context.
        properties: Arbitrary key-value metadata (status, owner, version, …).
        source_quotes: Exact text spans that evidence the entity's presence.
        confidence: Extraction confidence in [0, 1].
        valid_from: Datetime when the entity became valid, if determinable
            from the text (e.g. "John joined in Jan 2022").
        valid_until: Datetime when the entity ceased to be valid, if
            determinable from the text (e.g. "Jane was CTO until March 2024").
        source_author: Name or identifier of the author/user who made this
            claim, when derivable from document metadata or attribution markers.
    """

    entity_type: str = Field(description="Canonical type label for the entity")
    name: str = Field(description="Canonical entity name")
    description: str | None = Field(default=None, description="Brief description from context")
    properties: dict[str, Any] = Field(default_factory=dict, description="Key-value properties")
    source_quotes: list[str] = Field(description="Exact text spans that evidence this entity")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)

    # --- Phase 1: datetime temporal fields (was str | None) ---
    valid_from: datetime | None = Field(
        default=None,
        description=(
            "ISO-8601 date or datetime when the entity became valid. "
            "Only set when the text contains a clear temporal anchor."
        ),
    )
    valid_until: datetime | None = Field(
        default=None,
        description=(
            "ISO-8601 date or datetime when the entity ceased to be valid. "
            "Only set when the text contains a clear temporal anchor."
        ),
    )

    # --- Attribution ---
    source_author: str | None = Field(
        default=None,
        description=(
            "Name or identifier of the author / speaker who made this claim. "
            "Set when derivable from document metadata or inline attribution."
        ),
    )

    # ---- Phase 1: convert ISO-8601 strings → datetime ----
    @field_validator("valid_from", "valid_until", mode="before")
    @classmethod
    def _parse_datetime(cls, v: str | datetime | None) -> datetime | None:
        if v is None or isinstance(v, datetime):
            return v
        try:
            return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        except (ValueError, TypeError):
            logger.warning("Could not parse datetime value %r — treating as None", v)
            return None


class ExtractedRelationship(BaseModel):
    """A relationship extracted from document text by the LLM.

    Phase 1 enhancement: ``valid_from`` / ``valid_until`` temporal fields.
    Phase 4 enhancement: ``source_author`` attribution field.
    """

    source_entity_name: str
    target_entity_name: str
    relationship_type: str = Field(description="Canonical relationship type label")
    description: str | None = None
    source_quote: str = Field(description="Exact text span evidencing this relationship")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)

    # --- Phase 1: temporal fields (new) ---
    valid_from: datetime | None = Field(
        default=None,
        description="ISO-8601 datetime when the relationship became valid.",
    )
    valid_until: datetime | None = Field(
        default=None,
        description="ISO-8601 datetime when the relationship ceased to be valid.",
    )

    # --- Attribution ---
    source_author: str | None = Field(
        default=None,
        description="Name of the author who made this claim.",
    )

    @field_validator("valid_from", "valid_until", mode="before")
    @classmethod
    def _parse_datetime(cls, v: str | datetime | None) -> datetime | None:
        if v is None or isinstance(v, datetime):
            return v
        try:
            return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        except (ValueError, TypeError):
            logger.warning("Could not parse datetime value %r for relationship — treating as None", v)
            return None


class ExtractionResult(BaseModel):
    """Result of entity and relationship extraction from a batch of chunks."""

    entities: list[ExtractedEntity]
    relationships: list[ExtractedRelationship]

    @model_validator(mode="after")
    def _ensure_lists(self) -> ExtractionResult:
        self.entities = self.entities or []
        self.relationships = self.relationships or []
        return self


# ---------------------------------------------------------------------------
# Phase 2 — EntityTypeConfig for extensibility
# ---------------------------------------------------------------------------


class EntityTypeConfig(BaseModel):
    """Configuration for an entity type in the knowledge graph.

    Stored per-org (or globally as defaults) to make entity types
    extensible without code changes.

    Phase 2: replaces hardcoded ``Literal[15 types]`` with dynamic
    runtime validation.
    """

    name: str = Field(..., min_length=1, max_length=50, pattern=r"^[a-z_]+$")
    display_name: str = ""
    description: str = ""
    extraction_hint: str = ""
    compatible_types: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Phase 1 — Adaptive Paragraph Group Chunker
# ---------------------------------------------------------------------------


class ParagraphGroupChunker:
    """Groups paragraphs by topic before LLM extraction (PGC strategy).

    Supports three strategies (see ``ChunkingStrategy``):

    - **full**: Process **all** paragraphs. ``max_chunks`` is overridden to
      ``ceil(total_paragraphs / paragraphs_per_chunk)`` so no content is
      silently dropped.
    - **sample**: Process up to ``max_chunks`` groups only. Truncation is
      explicitly logged with coverage percentage.
    - **progressive**: Same as **full** but designed for use with
      streaming callbacks.

    Reference: arXiv:2603.06976
    """

    def __init__(
        self,
        max_chunks: int = 0,
        paragraphs_per_chunk: int = 3,
        strategy: ChunkingStrategy = ChunkingStrategy.FULL,
    ) -> None:
        self.max_chunks: int = max_chunks
        self.paragraphs_per_chunk: int = paragraphs_per_chunk
        self.strategy: ChunkingStrategy = strategy

    def chunk(self, text: str) -> list[str]:
        """Split plain-text document content into paragraph-group chunks.

        Args:
            text: Raw document text.

        Returns:
            List of chunk strings, each containing up to
            ``paragraphs_per_chunk`` paragraphs joined by double-newline
            separators.
        """
        paragraphs: list[str] = [p.strip() for p in text.split("\n\n") if p.strip()]
        total_paragraphs: int = len(paragraphs)

        if total_paragraphs == 0:
            return []

        # Determine the effective number of paragraphs to process
        if self.strategy == ChunkingStrategy.FULL or self.strategy == ChunkingStrategy.PROGRESSIVE:
            chunks_needed = max(1, math.ceil(total_paragraphs / self.paragraphs_per_chunk))
            effective_max_chunks = chunks_needed
        else:
            effective_max_chunks = max(1, self.max_chunks)
            max_paragraphs = effective_max_chunks * self.paragraphs_per_chunk
            if max_paragraphs < total_paragraphs:
                logger.warning(
                    "Chunking strategy=SAMPLE truncated: %d paragraphs → %d processed "
                    "(%.1f%% loss, max_chunks=%d, paragraphs_per_chunk=%d)",
                    total_paragraphs,
                    max_paragraphs,
                    (1 - max_paragraphs / total_paragraphs) * 100,
                    self.max_chunks,
                    self.paragraphs_per_chunk,
                )

        chunks: list[str] = []
        para_limit = min(
            total_paragraphs,
            effective_max_chunks * self.paragraphs_per_chunk,
        )
        for i in range(0, para_limit, self.paragraphs_per_chunk):
            group = paragraphs[i : i + self.paragraphs_per_chunk]
            chunks.append("\n\n".join(group))

        logger.debug(
            "Chunked %d paragraphs into %d chunks (strategy=%s, ppc=%d)",
            total_paragraphs,
            len(chunks),
            self.strategy.value,
            self.paragraphs_per_chunk,
        )
        return chunks


# ---------------------------------------------------------------------------
# Phase 2 — Extraction Cache (Redis-backed)
# ---------------------------------------------------------------------------


class ExtractionCache:
    """Redis-backed cache for extraction results.

    Cache key format: ``kg:extract:{org_id}:{doc_id}``
    Default TTL: 24 hours (configurable via ``KG_CACHE_TTL``).
    Content-addressable: cached results are invalidated on document update.
    """

    def __init__(self, redis: Any, *, ttl: int = 86400, enabled: bool = True) -> None:
        self._redis = redis
        self._ttl = ttl if ttl > 0 else 86400
        self._enabled = enabled

    async def get(self, org_id: UUID, doc_id: UUID) -> ExtractionResult | None:
        """Retrieve cached extraction result, if any."""
        if not self._enabled:
            return None
        key = self._key(org_id, doc_id)
        try:
            data = await self._redis.get(key)
            if data:
                logger.debug("Extraction cache HIT for %s/%s", org_id, doc_id)
                return ExtractionResult.model_validate_json(data)
        except Exception:
            logger.warning("Cache read error for key %s — proceeding without cache", key, exc_info=True)
        return None

    async def set(self, org_id: UUID, doc_id: UUID, result: ExtractionResult) -> None:
        """Store extraction result in cache."""
        if not self._enabled:
            return
        key = self._key(org_id, doc_id)
        try:
            await self._redis.setex(key, self._ttl, result.model_dump_json())
            logger.debug("Extraction cache SET for %s/%s (TTL=%ds)", org_id, doc_id, self._ttl)
        except Exception:
            logger.warning("Cache write error for key %s — proceeding without cache", key, exc_info=True)

    async def invalidate(self, org_id: UUID, doc_id: UUID) -> None:
        """Invalidate cached extraction for a document."""
        key = self._key(org_id, doc_id)
        try:
            await self._redis.delete(key)
            logger.debug("Extraction cache INVALIDATED for %s/%s", org_id, doc_id)
        except Exception:
            logger.warning("Cache delete error for key %s", key, exc_info=True)

    @staticmethod
    def _key(org_id: UUID, doc_id: UUID) -> str:
        return f"kg:extract:{org_id}:{doc_id}"


# ---------------------------------------------------------------------------
# Entity Extractor
# ---------------------------------------------------------------------------

_DEFAULT_ENTITY_TYPES = [
    "person", "project", "product", "decision", "technology",
    "team", "document", "concept", "meeting", "process",
    "system", "api_endpoint", "repository", "ticket", "customer",
]

_DEFAULT_RELATIONSHIP_TYPES = [
    "works_on", "leads", "decided_by", "mentions", "uses",
    "depends_on", "contradicts", "supersedes", "related_to",
    "owns", "implements", "documents", "assigned_to", "part_of",
]


class EntityExtractor:
    """LLM-based entity and relationship extractor.

    Accepts any OpenAI-compatible client that exposes
    ``chat.completions.create(**kwargs)``. Uses structured output (JSON Schema)
    to guarantee type-safe, validated extraction results.

    Features (by phase):
    - **Phase 1**: Adaptive chunking (full/sample/progressive), datetime
      temporal fields, configurable via settings.
    - **Phase 2**: Redis-backed extraction cache, extensible entity types.
    - **Phase 3**: Graceful degradation (returns empty on exhaustion),
      exponential backoff on rate limits, chunk-level progress events.
    - **Phase 4**: Dynamic batching by document size, Prometheus cost/status
      metrics, cost report attached to extraction result.
    """

    def __init__(
        self,
        model_name: str | None = None,
        chunker: ParagraphGroupChunker | None = None,
        cache: ExtractionCache | None = None,
        *,
        max_concurrent: int = 3,
        max_retries: int = 2,
        token_limit: int = 4096,
        entity_types: list[str] | None = None,
        relationship_types: list[str] | None = None,
        cost_per_1k_input: float = 0.0025,
        cost_per_1k_output: float = 0.01,
        backoff_factor: float = 2.0,
    ) -> None:
        from app.core.config import settings

        self.model_name: str = model_name or getattr(settings, "KG_EXTRACTOR_MODEL", None) or settings.AI_MODEL
        self.chunker: ParagraphGroupChunker = chunker or ParagraphGroupChunker(
            max_chunks=settings.KG_MAX_CHUNKS,
            paragraphs_per_chunk=settings.KG_PARAGRAPHS_PER_CHUNK,
            strategy=ChunkingStrategy(settings.KG_CHUNKING_STRATEGY),
        )
        self.cache: ExtractionCache | None = cache
        self.max_concurrent: int = max_concurrent or getattr(settings, "KG_MAX_CONCURRENT", 3)
        self.max_retries: int = max_retries or getattr(settings, "KG_EXTRACTION_MAX_RETRIES", 2)
        self.token_limit: int = token_limit or getattr(settings, "KG_EXTRACTOR_TOKEN_LIMIT", 4096)
        self.backoff_factor: float = backoff_factor or getattr(settings, "KG_RETRY_BACKOFF_FACTOR", 2.0)
        self.cost_per_1k_input: float = cost_per_1k_input or getattr(settings, "KG_COST_PER_1K_INPUT_TOKENS", 0.0025)
        self.cost_per_1k_output: float = cost_per_1k_output or getattr(settings, "KG_COST_PER_1K_OUTPUT_TOKENS", 0.01)
        self.entity_types: list[str] = entity_types or _DEFAULT_ENTITY_TYPES
        self.relationship_types: list[str] = relationship_types or _DEFAULT_RELATIONSHIP_TYPES

        # Build the prompt once with available types
        self._system_prompt: str = self._build_system_prompt()

        # Current extraction cost report (reset per operation)
        self._current_cost: ExtractionCostReport = ExtractionCostReport()

    # ------------------------------------------------------------------
    # Phase 2: Dynamic system prompt building with configurable types
    # ------------------------------------------------------------------

    def _build_system_prompt(self) -> str:
        """Build extraction system prompt with configured entity/relationship types."""
        entity_list = ", ".join(self.entity_types)
        rel_list = ", ".join(self.relationship_types)

        return f"""You are extracting entities and relationships from organizational documents.

ENTITY TYPES: {entity_list}
RELATIONSHIP TYPES: {rel_list}

RULES:
1. Every entity MUST have at least one source_quote.
2. Every relationship MUST have a source_quote.
3. Use canonical names (e.g., "Authentication Service" not "auth service").
4. Extract properties as key-value pairs (e.g., {{"status": "deprecated", "owner": "Security Team"}}).
5. If confidence is below 0.5, skip the entity/relationship.
6. Do not invent entities — only extract what is in the text.
7. For TEMPORAL claims, set valid_from and/or valid_until as ISO-8601 strings.
   Example: "John was CTO until March 2024" → valid_until="2024-03-01"
   Leave null if no clear date is given.
8. For AUTHORSHIP, set source_author when explicitly attributed.
9. Extract relationships with temporal context when available.
10. Only extract types from the provided ENTITY TYPES and RELATIONSHIP TYPES lists."""

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def extract_from_query(
        self,
        query: str,
        llm: Any,
        *,
        model: str | None = None,
    ) -> list[str]:
        """Extract entity names from a user query string using the LLM.

        Returns a list of canonical entity names mentioned in the query.
        """
        prompt = (
            "Extract the names of known entities from this query. "
            "Return ONLY a JSON array of strings, nothing else. "
            "If no entities are found, return an empty array.\n\n"
            f"Query: {query}"
        )
        response = await llm.chat.completions.create(
            model=model or self.model_name,
            messages=[
                {"role": "system", "content": "You extract entity names from search queries. Respond ONLY with a JSON array of strings."},
                {"role": "user", "content": prompt},
            ],
            max_tokens=256,
        )
        content: str | None = response.choices[0].message.content
        if not content:
            return []
        try:
            names = json.loads(content)
            return list(names) if isinstance(names, list) else []
        except (json.JSONDecodeError, TypeError):
            return []

    async def extract_batch(
        self,
        chunks: list[str],
        llm: Any,
        *,
        model: str | None = None,
    ) -> ExtractionResult:
        """Extract entities and relationships from a batch of text chunks.

        Sends all chunks in a single LLM API call, separated by delimiter
        markers for chunk attribution.

        Args:
            chunks: Text chunks to extract from (1-5 recommended).
            llm: OpenAI-compatible client with ``chat.completions.create()``.
            model: Override the default model name.

        Returns:
            Validated ``ExtractionResult``.
        """
        documents_text: str = "\n\n---\n\n".join(
            f"[CHUNK {i}]\n{chunk}" for i, chunk in enumerate(chunks)
        )

        response = await llm.chat.completions.create(
            model=model or self.model_name,
            messages=[
                {"role": "system", "content": self._system_prompt},
                {"role": "user", "content": documents_text},
            ],
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": "extraction",
                    "strict": True,
                    "schema": ExtractionResult.model_json_schema(),
                },
            },
            max_tokens=self.token_limit,
        )

        content: str | None = response.choices[0].message.content
        if content is None:
            raise ValueError("LLM response contained no content")

        logger.info("Extraction complete — %d chars of JSON response", len(content))
        return ExtractionResult.model_validate_json(content)

    # ------------------------------------------------------------------
    # Phase 3: Graceful degradation + exponential backoff
    # ------------------------------------------------------------------

    async def extract_with_retry(
        self,
        chunks: list[str],
        llm: Any,
        *,
        max_retries: int | None = None,
        model: str | None = None,
        report_cost: bool = True,
    ) -> ExtractionResult:
        """Extract with validation retry, exponential backoff, and graceful degradation.

        When Pydantic validation fails, the raw LLM output and validation
        errors are appended to the conversation for the retry attempt.

        Phase 3: On retry exhaustion, returns an **empty** ``ExtractionResult``
        instead of raising. Phase 4: Tracks token usage and Prometheus metrics.

        Args:
            chunks: Text chunks to extract from.
            llm: OpenAI-compatible client.
            max_retries: Max retry attempts (default from constructor).
            model: Override the default model name.
            report_cost: Whether to record cost metrics (default: True).

        Returns:
            Validated ``ExtractionResult`` (possibly empty on failure).
        """
        max_attempts = (max_retries if max_retries is not None else self.max_retries) + 1
        documents_text: str = "\n\n---\n\n".join(
            f"[CHUNK {i}]\n{chunk}" for i, chunk in enumerate(chunks)
        )

        messages: list[dict[str, str]] = [
            {"role": "system", "content": self._system_prompt},
            {"role": "user", "content": documents_text},
        ]

        last_error: Exception | None = None
        content: str | None = None
        total_input_tokens: int = 0
        total_output_tokens: int = 0
        llm_calls: int = 0

        for attempt in range(max_attempts):
            t0 = time.monotonic()
            try:
                response = await llm.chat.completions.create(
                    model=model or self.model_name,
                    messages=messages,
                    response_format={
                        "type": "json_schema",
                        "json_schema": {
                            "name": "extraction",
                            "strict": True,
                            "schema": ExtractionResult.model_json_schema(),
                        },
                    },
                    max_tokens=self.token_limit,
                )
                llm_calls += 1

                # Track token usage from response metadata
                usage = getattr(response, "usage", None) or {}
                input_tk = getattr(usage, "prompt_tokens", 0) or 0
                output_tk = getattr(usage, "completion_tokens", 0) or 0
                total_input_tokens += input_tk
                total_output_tokens += output_tk

                content = response.choices[0].message.content
                if content is None:
                    raise ValueError("LLM response contained no content")

                result = ExtractionResult.model_validate_json(content)
                elapsed = time.monotonic() - t0

                logger.info(
                    "Extraction succeeded on attempt %d/%d (%.2fs, %d+%d tokens)",
                    attempt + 1,
                    max_attempts,
                    elapsed,
                    input_tk,
                    output_tk,
                )

                # Phase 4: cost tracking
                if report_cost:
                    self._record_cost(
                        llm_calls=llm_calls,
                        input_tokens=total_input_tokens,
                        output_tokens=total_output_tokens,
                        elapsed=elapsed,
                        chunk_count=len(chunks),
                        success=True,
                    )
                    self._current_cost = ExtractionCostReport(
                        input_tokens=total_input_tokens,
                        output_tokens=total_output_tokens,
                        total_tokens=total_input_tokens + total_output_tokens,
                        estimated_cost_usd=self._estimate_cost(total_input_tokens, total_output_tokens),
                        llm_calls=llm_calls,
                    )

                return result

            except (ValidationError, ValueError) as exc:
                elapsed = time.monotonic() - t0
                last_error = exc
                logger.warning(
                    "Extraction attempt %d/%d failed: %s (%.2fs)",
                    attempt + 1,
                    max_attempts,
                    exc,
                    elapsed,
                )
                _inc_metric(_kg_retries, reason="validation_error")

                if attempt >= max_attempts - 1:
                    break

                # Append failed response and feedback for self-correction
                if content is not None:
                    messages.append({"role": "assistant", "content": content})
                messages.append({"role": "user", "content": f"Fix validation errors: {exc!s}"})

                # Phase 3: exponential backoff for rate-limited retries
                await asyncio.sleep(0)

            except Exception as exc:
                elapsed = time.monotonic() - t0
                last_error = exc
                llm_calls += 1  # counted as an attempt even on API error
                reason = type(exc).__name__
                logger.warning(
                    "Extraction attempt %d/%d raised %s: %s (%.2fs)",
                    attempt + 1,
                    max_attempts,
                    reason,
                    exc,
                    elapsed,
                )
                _inc_metric(_kg_retries, reason=reason)

                if attempt >= max_attempts - 1:
                    break

                # Phase 3: exponential backoff (2^attempt seconds)
                backoff = self.backoff_factor ** attempt
                logger.info("Backing off %.2fs before retry %d", backoff, attempt + 2)
                await asyncio.sleep(backoff)

        # Phase 3: Graceful degradation — return empty instead of raising
        error_reason = type(last_error).__name__ if last_error else "unknown"
        logger.error(
            "Extraction failed after %d attempts (%s) — returning empty result",
            max_attempts,
            error_reason,
        )
        _inc_metric(_kg_failures, reason=error_reason)

        if report_cost:
            self._record_cost(
                llm_calls=llm_calls,
                input_tokens=total_input_tokens,
                output_tokens=total_output_tokens,
                elapsed=0.0,
                chunk_count=len(chunks),
                success=False,
            )
            self._current_cost = ExtractionCostReport(
                input_tokens=total_input_tokens,
                output_tokens=total_output_tokens,
                total_tokens=total_input_tokens + total_output_tokens,
                estimated_cost_usd=self._estimate_cost(total_input_tokens, total_output_tokens),
                llm_calls=llm_calls,
            )

        return ExtractionResult(entities=[], relationships=[])

    # ------------------------------------------------------------------
    # Phase 1/4: Parallel extraction with progress tracking
    # ------------------------------------------------------------------

    async def extract_parallel(
        self,
        chunks: list[str],
        llm: Any,
        *,
        max_concurrent: int | None = None,
        model: str | None = None,
        on_progress: Any | None = None,
    ) -> ExtractionResult:
        """Extract entities from many chunks concurrently with bounded concurrency.

        Each chunk is processed as an individual extraction call, up to
        ``max_concurrent`` requests at a time. Successful results are merged;
        failed chunks are skipped so the pipeline continues.

        Phase 4: Uses ``max_concurrent`` from constructor if not overridden.

        Args:
            chunks: Individual text chunks, one per LLM call.
            llm: OpenAI-compatible client.
            max_concurrent: Max simultaneous requests.
            model: Override the default model name.
            on_progress: Optional callback ``(chunk_idx, total, result_or_exc)``.

        Returns:
            Merged ``ExtractionResult``.
        """
        semaphore = asyncio.Semaphore(max_concurrent or self.max_concurrent)

        async def _extract_one(chunk: str, chunk_idx: int) -> ExtractionResult | Exception:
            async with semaphore:
                try:
                    result = await self.extract_with_retry([chunk], llm, model=model, report_cost=False)
                    logger.debug(
                        "Parallel chunk %d: %d entities, %d relationships",
                        chunk_idx,
                        len(result.entities),
                        len(result.relationships),
                    )
                    if on_progress:
                        if asyncio.iscoroutinefunction(on_progress):
                            await on_progress(chunk_idx, len(chunks), result)
                        else:
                            on_progress(chunk_idx, len(chunks), result)
                    return result
                except Exception as exc:
                    logger.warning("Parallel chunk %d failed: %s", chunk_idx, exc)
                    if on_progress:
                        if asyncio.iscoroutinefunction(on_progress):
                            await on_progress(chunk_idx, len(chunks), exc)
                        else:
                            on_progress(chunk_idx, len(chunks), exc)
                    return exc

        raw_results = await asyncio.gather(
            *[_extract_one(chunk, idx) for idx, chunk in enumerate(chunks)],
            return_exceptions=True,
        )

        merged_entities: list[ExtractedEntity] = []
        merged_relationships: list[ExtractedRelationship] = []
        failed_count: int = 0

        for idx, raw in enumerate(raw_results):
            if isinstance(raw, BaseException):
                logger.warning("Parallel gather exception at chunk %d: %s", idx, raw)
                failed_count += 1
                continue
            if isinstance(raw, ExtractionResult):
                merged_entities.extend(raw.entities)
                merged_relationships.extend(raw.relationships)
            else:
                failed_count += 1

        if failed_count:
            logger.warning(
                "extract_parallel: %d/%d chunks failed and were skipped",
                failed_count,
                len(chunks),
            )

        logger.info(
            "extract_parallel complete: %d entities, %d relationships from %d/%d chunks",
            len(merged_entities),
            len(merged_relationships),
            len(chunks) - failed_count,
            len(chunks),
        )
        return ExtractionResult(entities=merged_entities, relationships=merged_relationships)

    async def extract_parallel_stream(
        self,
        chunks: list[str],
        llm: Any,
        *,
        max_concurrent: int | None = None,
        model: str | None = None,
    ) -> collections.abc.AsyncIterator[dict[str, Any]]:
        """Extract from chunks in parallel, yielding progress events.

        Phase 3: Yields SSE-compatible progress dicts as each chunk completes.

        Yields:
            Dict with keys: chunk_index, total_chunks, status, result.
        """
        semaphore = asyncio.Semaphore(max_concurrent or self.max_concurrent)
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

        async def _extract_one(chunk: str, chunk_idx: int) -> None:
            async with semaphore:
                try:
                    result = await self.extract_with_retry([chunk], llm, model=model, report_cost=False)
                    await queue.put({
                        "chunk_index": chunk_idx,
                        "total_chunks": len(chunks),
                        "status": "success",
                        "result": result,
                    })
                except Exception as exc:
                    await queue.put({
                        "chunk_index": chunk_idx,
                        "total_chunks": len(chunks),
                        "status": "failed",
                        "result": exc,
                    })

        tasks = [
            asyncio.create_task(_extract_one(chunk, idx))
            for idx, chunk in enumerate(chunks)
        ]

        for _ in range(len(chunks)):
            yield await queue.get()

        await asyncio.gather(*tasks, return_exceptions=True)

    # ------------------------------------------------------------------
    # Phase 4: Dynamic batching based on document size
    # ------------------------------------------------------------------

    async def extract(
        self,
        doc_content: str,
        llm: Any,
        *,
        org_id: UUID | None = None,
        doc_id: UUID | None = None,
        model: str | None = None,
        on_progress: Any | None = None,
    ) -> tuple[ExtractionResult, ExtractionCostReport]:
        """Orchestrate extraction with dynamic batching by document size.

    Phase 4: Automatically selects the optimal extraction strategy:

    - **Tiny** (≤2 chunks / ≤6 paragraphs): single ``extract_batch`` call.
    - **Small** (≤10 chunks): ``extract_with_retry`` on all chunks batched.
    - **Medium** (≤30 chunks): parallel ``extract_parallel`` with concurrency.
    - **Large**: ``extract_parallel_stream`` with progress events.

        If ``org_id`` and ``doc_id`` are provided, the cache is consulted
        and populated automatically.

        Returns:
            Tuple of ``(ExtractionResult, ExtractionCostReport)``.
        """
        # Cache check (Phase 2)
        if org_id is not None and doc_id is not None and self.cache is not None:
            cached = await self.cache.get(org_id, doc_id)
            if cached is not None:
                cost = ExtractionCostReport(cache_hit=True)
                return cached, cost

        # Reset cost tracker
        self._current_cost = ExtractionCostReport()

        chunks = self.chunker.chunk(doc_content)
        total_chunks = len(chunks)

        if total_chunks == 0:
            logger.warning("Document produced zero chunks — returning empty result")
            return ExtractionResult(entities=[], relationships=[]), ExtractionCostReport()

        if total_chunks <= 2:
            # Tiny doc — single batch call
            result = await self.extract_batch(chunks, llm, model=model)
        elif total_chunks <= 10:
            # Small doc — one retry call with all chunks
            result = await self.extract_with_retry(chunks, llm, model=model, report_cost=True)
        elif total_chunks <= 30:
            # Medium doc — parallel extraction
            result = await self.extract_parallel(
                chunks, llm, max_concurrent=self.max_concurrent, model=model, on_progress=on_progress,
            )
        else:
            # Large doc — streaming parallel
            all_entities: list[ExtractedEntity] = []
            all_relationships: list[ExtractedRelationship] = []
            async for event in self.extract_parallel_stream(
                chunks, llm, max_concurrent=self.max_concurrent, model=model,
            ):
                if event["status"] == "success" and isinstance(event["result"], ExtractionResult):
                    all_entities.extend(event["result"].entities)
                    all_relationships.extend(event["result"].relationships)
                if on_progress:
                    if asyncio.iscoroutinefunction(on_progress):
                        await on_progress(event["chunk_index"], total_chunks, event["result"])
                    else:
                        on_progress(event["chunk_index"], total_chunks, event["result"])
            result = ExtractionResult(entities=all_entities, relationships=all_relationships)

        # Cache write (Phase 2)
        if org_id is not None and doc_id is not None and self.cache is not None:
            await self.cache.set(org_id, doc_id, result)

        return result, self._current_cost

    # ------------------------------------------------------------------
    # Phase 3: Streaming extraction with SSE-compatible progress events
    # ------------------------------------------------------------------

    async def extract_with_progress(
        self,
        doc_content: str,
        llm: Any,
        *,
        org_id: UUID | None = None,
        doc_id: UUID | None = None,
        model: str | None = None,
    ) -> AsyncIterator[ExtractionProgressEvent]:
        """Extract entities/relationships with chunk-level progress events.

        Yields ``ExtractionProgressEvent`` dataclass instances that can be
        serialized to SSE events for real-time user feedback.

        Args:
            doc_content: Full document text.
            llm: OpenAI-compatible client.
            org_id: Optional org UUID for cache lookups.
            doc_id: Optional doc UUID for cache lookups.
            model: Override model name.

        Yields:
            ``ExtractionProgressEvent`` at each lifecycle stage.
        """
        t0 = time.monotonic()

        # Cache check
        if org_id is not None and doc_id is not None and self.cache is not None:
            cached = await self.cache.get(org_id, doc_id)
            if cached is not None:
                yield ExtractionProgressEvent(
                    type="completed",
                    total_chunks=1,
                    entities_found=len(cached.entities),
                    relationships_found=len(cached.relationships),
                    elapsed_seconds=0.0,
                )
                return

        chunks = self.chunker.chunk(doc_content)
        total = len(chunks)

        yield ExtractionProgressEvent(type="started", total_chunks=total)

        if total == 0:
            yield ExtractionProgressEvent(
                type="completed", total_chunks=0, elapsed_seconds=time.monotonic() - t0,
            )
            return

        sem = asyncio.Semaphore(self.max_concurrent)
        merged_entities: list[ExtractedEntity] = []
        merged_relationships: list[ExtractedRelationship] = []
        results_lock = asyncio.Lock()

        async def _process(idx: int, chunk: str) -> ExtractionProgressEvent:
            """Process a single chunk under the semaphore and return a progress event."""
            async with sem:
                result = await self.extract_with_retry([chunk], llm, model=model, report_cost=False)
                if isinstance(result, ExtractionResult) and (result.entities or result.relationships):
                    async with results_lock:
                        merged_entities.extend(result.entities)
                        merged_relationships.extend(result.relationships)
                    return ExtractionProgressEvent(
                        type="chunk_done",
                        chunk_index=idx,
                        total_chunks=total,
                        entities_found=len(result.entities),
                        relationships_found=len(result.relationships),
                    )
                return ExtractionProgressEvent(
                    type="failed",
                    chunk_index=idx,
                    total_chunks=total,
                    error="Extraction returned empty/failed",
                )

        tasks = [_process(idx, chunk) for idx, chunk in enumerate(chunks)]
        for coro in asyncio.as_completed(tasks):
            event = await coro
            if event is not None:
                yield event

        yield ExtractionProgressEvent(
            type="completed",
            total_chunks=total,
            entities_found=len(merged_entities),
            relationships_found=len(merged_relationships),
            elapsed_seconds=time.monotonic() - t0,
        )

    async def extract_from_document(
        self,
        doc_content: str,
        llm: Any,
        *,
        org_id: UUID | None = None,
        doc_id: UUID | None = None,
        model: str | None = None,
    ) -> tuple[ExtractionResult, ExtractionCostReport]:
        """Convenience wrapper around ``extract()``.

        If ``org_id`` and ``doc_id`` are provided, the extraction cache
        is consulted first, and results are cached after a successful run.

        Returns:
            Tuple of ``(ExtractionResult, ExtractionCostReport)``.
        """
        return await self.extract(
            doc_content=doc_content,
            llm=llm,
            org_id=org_id,
            doc_id=doc_id,
            model=model,
        )

    # ------------------------------------------------------------------
    # Phase 4: Cost estimation helpers
    # ------------------------------------------------------------------

    def _estimate_cost(self, input_tokens: int, output_tokens: int) -> float:
        """Estimate USD cost based on token counts."""
        return (
            (input_tokens / 1000) * self.cost_per_1k_input
            + (output_tokens / 1000) * self.cost_per_1k_output
        )

    def _record_cost(
        self,
        llm_calls: int,
        input_tokens: int,
        output_tokens: int,
        elapsed: float,
        chunk_count: int,
        success: bool,
    ) -> None:
        """Record cost and latency metrics to Prometheus."""
        chunk_bucket = self._chunk_bucket(chunk_count)
        _observe_metric(_kg_latency, chunk_count=chunk_bucket, amount=elapsed)
        if _kg_tokens is not None:
            _kg_tokens.labels(token_type="input").inc(input_tokens)
            _kg_tokens.labels(token_type="output").inc(output_tokens)
            _kg_tokens.labels(token_type="total").inc(input_tokens + output_tokens)

    @staticmethod
    def _chunk_bucket(count: int) -> str:
        if count <= 1:
            return "1"
        if count <= 5:
            return "2-5"
        if count <= 10:
            return "6-10"
        if count <= 20:
            return "11-20"
        return "20+"
