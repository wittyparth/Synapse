"""Entity and relationship extraction from documents using LLM with structured output.

Implements Paragraph Group Chunking (PGC) for document segmentation and
OpenAI-compatible structured output for type-safe entity/relationship extraction
with validation-guided retry on schema failures.

Enhancements (Phase 3):
- Parallel batch extraction with configurable concurrency
- Additional entity types: meeting, process, system, api_endpoint, repository,
  ticket, customer
- Temporal extraction: valid_from / valid_until on ExtractedEntity
- Quote attribution: source_author on ExtractedEntity

See: docs/features/02-knowledge-graph.md Part 2
"""

from __future__ import annotations

import asyncio
import collections.abc
import logging
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Extraction output schemas — used both for Pydantic validation and as the
# JSON Schema passed to the LLM's structured-output request.
# ---------------------------------------------------------------------------


class ExtractedEntity(BaseModel):
    """An entity extracted from document text by the LLM.

    Fields:
        entity_type: Canonical type label for the entity.
        name: Canonical name (preferred over raw mention surface forms).
        description: Brief description derived from the surrounding context.
        properties: Arbitrary key-value metadata (status, owner, version, …).
        source_quotes: Exact text spans that evidence the entity's presence.
        confidence: Extraction confidence in [0, 1].
        valid_from: ISO-8601 date/datetime when the entity became valid, if
            determinable from the text (e.g. "John joined in Jan 2022").
        valid_until: ISO-8601 date/datetime when the entity ceased to be valid,
            if determinable from the text (e.g. "Jane was CTO until March 2024").
        source_author: Name or identifier of the author/user who made this
            claim, when derivable from document metadata or attribution markers.
    """

    entity_type: Literal[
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
    ]
    name: str = Field(description="Canonical entity name")
    description: str | None = Field(default=None, description="Brief description from context")
    properties: dict[str, Any] = Field(default_factory=dict, description="Key-value properties")
    source_quotes: list[str] = Field(description="Exact text spans that evidence this entity")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    # --- Temporal fields ---
    valid_from: str | None = Field(
        default=None,
        description=(
            "ISO-8601 date or datetime when the entity became valid "
            "(e.g. start date, join date). Only set when the text contains a clear date."
        ),
    )
    valid_until: str | None = Field(
        default=None,
        description=(
            "ISO-8601 date or datetime when the entity ceased to be valid "
            "(e.g. departure date, end of tenure). Only set when the text contains a clear date."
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


class ExtractedRelationship(BaseModel):
    """A relationship extracted from document text by the LLM."""

    source_entity_name: str
    target_entity_name: str
    relationship_type: Literal[
        "works_on",
        "leads",
        "decided_by",
        "mentions",
        "uses",
        "depends_on",
        "contradicts",
        "supersedes",
        "related_to",
        "owns",
        "implements",
        "documents",
        "assigned_to",
        "part_of",
    ]
    description: str | None = None
    source_quote: str = Field(description="Exact text span evidencing this relationship")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class ExtractionResult(BaseModel):
    """The result of entity and relationship extraction from a batch of chunks."""

    entities: list[ExtractedEntity]
    relationships: list[ExtractedRelationship]


# ---------------------------------------------------------------------------
# Paragraph Group Chunker
# ---------------------------------------------------------------------------


class ParagraphGroupChunker:
    """Groups paragraphs by topic before LLM extraction (PGC strategy).

    Best-performing strategy for corpus-level retrieval (nDCG@5 ≈ 0.459).
    Each chunk contains ~*paragraphs_per_chunk* paragraphs, capped at
    *max_chunks* total chunks.

    Reference: arXiv:2603.06976
    """

    def __init__(self, max_chunks: int = 5, paragraphs_per_chunk: int = 3) -> None:
        self.max_chunks: int = max_chunks
        self.paragraphs_per_chunk: int = paragraphs_per_chunk

    def chunk(self, text: str) -> list[str]:
        """Split plain-text document content into paragraph-group chunks.

        Args:
            text: Raw document text.

        Returns:
            List of chunk strings, each containing up to ``paragraphs_per_chunk``
            paragraphs joined by double-newline separators.
        """
        paragraphs: list[str] = [p.strip() for p in text.split("\n\n") if p.strip()]
        groups: list[str] = []
        current_group: list[str] = []

        for para in paragraphs:
            if len(current_group) >= self.paragraphs_per_chunk:
                groups.append("\n\n".join(current_group))
                current_group = []
            current_group.append(para)
            if len(groups) >= self.max_chunks:
                break

        if current_group and len(groups) < self.max_chunks:
            groups.append("\n\n".join(current_group))

        return groups


# ---------------------------------------------------------------------------
# Entity Extractor
# ---------------------------------------------------------------------------

_ENTITY_TYPES = (
    "person, project, product, decision, technology, team, document, concept, "
    "meeting, process, system, api_endpoint, repository, ticket, customer"
)

_RELATIONSHIP_TYPES = (
    "works_on, leads, decided_by, mentions, uses, depends_on, contradicts, "
    "supersedes, related_to, owns, implements, documents, assigned_to, part_of"
)


class EntityExtractor:
    """LLM-based entity and relationship extractor.

    Accepts any OpenAI-compatible client that exposes
    ``chat.completions.create(**kwargs)``.  Uses structured output (JSON Schema)
    to guarantee type-safe, validated extraction results.

    Typical usage::

        extractor = EntityExtractor()
        chunks = extractor.chunker.chunk(document_text)
        result = await extractor.extract_with_retry(chunks, llm)

    For high-throughput pipelines, use ``extract_parallel`` to process many
    individual chunks concurrently with bounded concurrency::

        result = await extractor.extract_parallel(chunks, llm, max_concurrent=3)
    """

    EXTRACTION_SYSTEM_PROMPT: str = f"""You are extracting entities and relationships from organizational documents.

ENTITY TYPES: {_ENTITY_TYPES}
RELATIONSHIP TYPES: {_RELATIONSHIP_TYPES}

RULES:
1. Every entity MUST have at least one source_quote — the exact text that proves it exists.
2. Every relationship MUST have a source_quote — the text that proves the connection.
3. Use canonical names (e.g., "Authentication Service" not "auth service" or "auth svc").
4. Extract properties as key-value pairs (e.g., {{"status": "deprecated", "owner": "Security Team"}}).
5. If confidence is below 0.5, do NOT include the entity/relationship.
6. Do not invent entities — only extract what is in the text.
7. For TEMPORAL claims (e.g., "John was CTO until March 2024", "project started in Q1 2023"),
   set valid_from and/or valid_until as ISO-8601 strings (e.g., "2024-03-01"). Leave null if
   no clear date is given.
8. For AUTHORSHIP, set source_author to the name/identifier of whoever made the claim when it
   is explicitly attributed in the text (e.g., "According to Alice, …" → source_author="Alice").
   Leave null if not attributable.
9. Extract MEETINGS as type "meeting" (e.g., sprint retrospectives, all-hands, design reviews).
10. Extract PROCESSES as type "process" (e.g., "CI pipeline", "code review process").
11. Extract SYSTEMS as type "system" (e.g., "Payment Gateway", "Auth Service").
12. Extract API_ENDPOINTs as type "api_endpoint" (e.g., "/api/v1/users").
13. Extract REPOSITORIES as type "repository" (e.g., "synapse-backend", "frontend-repo").
14. Extract TICKETS as type "ticket" (e.g., "JIRA-1234", "GH-567").
15. Extract CUSTOMERS as type "customer" (e.g., company names that are clients/users)."""

    def __init__(
        self,
        model_name: str | None = None,
        chunker: ParagraphGroupChunker | None = None,
    ) -> None:
        from app.core.config import settings

        self.model_name: str = model_name or settings.AI_MODEL
        self.chunker: ParagraphGroupChunker = chunker or ParagraphGroupChunker()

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
            "Extract the names of known entities (people, projects, technologies, "
            "teams, documents, products, systems, repositories, tickets, customers) "
            "from this query. Return ONLY a JSON array "
            "of strings, nothing else. If no entities are found, return an empty array.\n\n"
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
        import json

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
            model: Override the default model name.  Falls back to
                   the class-level ``model_name``.

        Returns:
            Validated ``ExtractionResult`` with entities and relationships.
        """
        documents_text: str = "\n\n---\n\n".join(
            f"[CHUNK {i}]\n{chunk}" for i, chunk in enumerate(chunks)
        )

        response = await llm.chat.completions.create(
            model=model or self.model_name,
            messages=[
                {"role": "system", "content": self.EXTRACTION_SYSTEM_PROMPT},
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
            max_tokens=4096,
        )

        content: str | None = response.choices[0].message.content
        if content is None:
            raise ValueError("LLM response contained no content")

        logger.info("Extraction complete — %d chars of JSON response", len(content))
        return ExtractionResult.model_validate_json(content)

    async def extract_with_retry(
        self,
        chunks: list[str],
        llm: Any,
        *,
        max_retries: int = 2,
        model: str | None = None,
    ) -> ExtractionResult:
        """Extract with validation retry and error feedback.

        When Pydantic validation fails, the raw LLM output and validation
        errors are appended to the conversation for the retry attempt,
        achieving ~92% error reduction over single-shot extraction.

        Args:
            chunks: Text chunks to extract from.
            llm: OpenAI-compatible client with ``chat.completions.create()``.
            max_retries: Maximum retry attempts (default 2 = 3 total attempts).
            model: Override the default model name.

        Returns:
            Validated ``ExtractionResult``.

        Raises:
            ValidationError: If all attempts (including retries) fail validation.
        """
        documents_text: str = "\n\n---\n\n".join(
            f"[CHUNK {i}]\n{chunk}" for i, chunk in enumerate(chunks)
        )

        messages: list[dict[str, str]] = [
            {"role": "system", "content": self.EXTRACTION_SYSTEM_PROMPT},
            {"role": "user", "content": documents_text},
        ]

        content: str | None = None

        for attempt in range(max_retries + 1):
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
                    max_tokens=4096,
                )

                content = response.choices[0].message.content
                if content is None:
                    raise ValueError("LLM response contained no content")

                result = ExtractionResult.model_validate_json(content)
                logger.info(
                    "Extraction succeeded on attempt %d/%d",
                    attempt + 1,
                    max_retries + 1,
                )
                return result

            except (ValidationError, ValueError) as exc:
                logger.warning(
                    "Extraction attempt %d/%d failed: %s", attempt + 1, max_retries + 1, exc
                )
                if attempt >= max_retries:
                    raise

                # Append the failed response and error feedback for the next attempt,
                # so the LLM can self-correct.
                if content is not None:
                    messages.append({"role": "assistant", "content": content})
                messages.append({"role": "user", "content": f"Fix validation errors: {exc!s}"})

        raise RuntimeError("Unreachable: retry loop should have raised")

    async def extract_parallel(
        self,
        chunks: list[str],
        llm: Any,
        *,
        max_concurrent: int = 3,
        model: str | None = None,
        on_progress: Any | None = None,
    ) -> ExtractionResult:
        """Extract entities from many chunks concurrently with bounded concurrency.

        Each chunk is processed as an individual extraction call (one chunk per
        LLM request), up to ``max_concurrent`` requests at a time.  Successful
        results are merged into a single ``ExtractionResult``; failed chunks are
        logged as warnings and skipped so the pipeline continues.

        This is preferable to ``extract_with_retry`` for large documents where
        sequential batching would be too slow, or when chunks are already
        individually meaningful (e.g. per-paragraph extraction).

        Args:
            chunks: Individual text chunks to extract from, one per LLM call.
            llm: OpenAI-compatible client with ``chat.completions.create()``.
            max_concurrent: Maximum number of simultaneous extraction requests.
                Defaults to 3. Increase for higher throughput at the cost of
                API rate-limit risk.
            model: Override the default model name.
            on_progress: Optional callback (sync or async) called when each chunk
                completes: ``on_progress(chunk_idx, total_chunks, result_or_exception)``.

        Returns:
            Merged ``ExtractionResult`` aggregating all successful per-chunk
            extractions. Entity and relationship lists may contain duplicates
            across chunk boundaries — the builder's resolver handles dedup.
        """
        semaphore = asyncio.Semaphore(max_concurrent)

        async def _extract_one(chunk: str, chunk_idx: int) -> ExtractionResult | Exception:
            """Extract from a single chunk under the semaphore."""
            async with semaphore:
                try:
                    result = await self.extract_with_retry([chunk], llm, model=model)
                    logger.debug(
                        "Parallel extraction chunk %d: %d entities, %d relationships",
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
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Parallel extraction failed for chunk %d: %s (%s)",
                        chunk_idx,
                        exc,
                        type(exc).__name__,
                    )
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
                # gather() return_exceptions=True places exceptions directly
                logger.warning(
                    "Parallel extraction gather exception at chunk %d: %s (%s)",
                    idx,
                    raw,
                    type(raw).__name__,
                )
                failed_count += 1
                continue
            if isinstance(raw, ExtractionResult):
                merged_entities.extend(raw.entities)
                merged_relationships.extend(raw.relationships)
            else:
                # ExtractionResult wrapping an exception from _extract_one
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
        max_concurrent: int = 3,
        model: str | None = None,
    ) -> collections.abc.AsyncIterator[dict[str, Any]]:
        """Extract from chunks in parallel, yielding progress events as they complete.

        Yields:
            Dict containing keys:
                - chunk_index: index of the chunk
                - total_chunks: total number of chunks
                - status: "success" or "failed"
                - result: ExtractionResult if success, or the Exception if failed
        """
        semaphore = asyncio.Semaphore(max_concurrent)
        queue = asyncio.Queue()

        async def _extract_one(chunk: str, chunk_idx: int) -> None:
            async with semaphore:
                try:
                    result = await self.extract_with_retry([chunk], llm, model=model)
                    await queue.put({
                        "chunk_index": chunk_idx,
                        "total_chunks": len(chunks),
                        "status": "success",
                        "result": result,
                    })
                except Exception as exc:  # noqa: BLE001
                    await queue.put({
                        "chunk_index": chunk_idx,
                        "total_chunks": len(chunks),
                        "status": "failed",
                        "result": exc,
                    })

        # Start all tasks in background
        tasks = [
            asyncio.create_task(_extract_one(chunk, idx))
            for idx, chunk in enumerate(chunks)
        ]

        for _ in range(len(chunks)):
            yield await queue.get()

        # Clean up tasks
        await asyncio.gather(*tasks, return_exceptions=True)
