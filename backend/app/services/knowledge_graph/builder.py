"""GraphBuilder — orchestrates the full knowledge graph construction pipeline.

Pipeline: documents → chunk → extract → resolve → merge/store → relationships.
Also provides nightly consolidation for cross-document relationship discovery.

Features:
- Phase 1: Configurable batch size, paginated relationship queries, safe
  ``last_kg_processed_at`` tracking, deep property comparison
- Phase 2: Parallel entity resolution (``resolve_batch``), small-doc shortcut
  (single-batch extraction), parallel DB writes
- Phase 3: Content hash tracking (skip unchanged), idempotency keys
- Phase 4: Per-document ``BuildProgress`` step tracking, Prometheus metrics

See: ``docs/plans/05-kg-builder.md``
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.document import UnifiedDocument
from app.db.models.entity import GraphEntity
from app.db.models.relationship import GraphRelationship
from app.repositories.protocols import EntityRepoProtocol
from app.services.knowledge_graph.extractor import (
    EntityExtractor,
    ExtractedEntity,
    ExtractedRelationship,
    ExtractionResult,
)
from app.services.knowledge_graph.resolver import EntityResolver, ResolutionResult, ResolvableEntity

logger = logging.getLogger(__name__)

# ── Prometheus metrics (imported lazily for test isolation) ──────────────

try:
    from app.core.metrics import (
        kg_builder_step_duration_seconds as _metric_step_duration,
        kg_builder_extractions_total as _metric_extractions,
        kg_builder_entities_stored_total as _metric_entities_stored,
        kg_builder_skipped_unchanged_total as _metric_skipped,
        kg_builder_duration_seconds as _metric_duration,
    )
except ImportError:
    _metric_step_duration = None
    _metric_extractions = None
    _metric_entities_stored = None
    _metric_skipped = None
    _metric_duration = None


# ---------------------------------------------------------------------------
# Protocols for dependency injection / testability
# ---------------------------------------------------------------------------


class DocumentLoaderProtocol(Protocol):
    """Protocol for loading document content by ID during processing."""

    async def get_by_id(self, document_id: UUID) -> UnifiedDocument | None:
        ...

    async def get_unprocessed(self, org_id: UUID) -> list[UnifiedDocument]:
        ...


class LLMProtocol(Protocol):
    """Protocol for an OpenAI-compatible LLM client used in extraction."""

    chat: Any  # exposes chat.completions.create(**kwargs)

    async def invoke(self, prompt: str) -> str:
        """Invoke the LLM with a text prompt and return the response text."""
        ...


# ---------------------------------------------------------------------------
# BuilderConfig — all thresholds and toggles from environment
# ---------------------------------------------------------------------------


@dataclass
class BuilderConfig:
    """Configurable thresholds and toggles for the builder pipeline.

    Instantiated from ``app.core.config.settings`` at builder construction.
    Every field has a corresponding ``KG_BUILDER_*`` env var.
    """

    batch_size: int = 5
    max_concurrent_extractions: int = 3
    max_concurrent_resolution: int = 5
    hitl_enabled: bool = True
    content_hash_skip: bool = True
    relationship_page_size: int = 500
    relationship_max_pages: int = 10
    small_doc_paragraph_threshold: int = 6
    idempotency_ttl: int = 86400
    extraction_model: str = ""
    extraction_provider: str = ""
    progress_tracking: bool = True

    @classmethod
    def from_settings(cls, s: Any) -> BuilderConfig:
        """Build from a Settings instance (app.core.config.Settings)."""
        return cls(
            batch_size=getattr(s, "KG_BUILDER_BATCH_SIZE", 5),
            max_concurrent_extractions=getattr(s, "KG_BUILDER_MAX_CONCURRENT_EXTRACTIONS", 3),
            max_concurrent_resolution=getattr(s, "KG_BUILDER_MAX_CONCURRENT_RESOLUTION", 5),
            hitl_enabled=getattr(s, "KG_BUILDER_HITL_ENABLED", True),
            content_hash_skip=getattr(s, "KG_BUILDER_CONTENT_HASH_SKIP", True),
            relationship_page_size=getattr(s, "KG_BUILDER_RELATIONSHIP_PAGE_SIZE", 500),
            relationship_max_pages=getattr(s, "KG_BUILDER_RELATIONSHIP_MAX_PAGES", 10),
            small_doc_paragraph_threshold=getattr(
                s, "KG_BUILDER_SMALL_DOC_PARAGRAPH_THRESHOLD", 6
            ),
            idempotency_ttl=getattr(s, "KG_BUILDER_IDEMPOTENCY_TTL", 86400),
            extraction_model=getattr(s, "KG_BUILDER_EXTRACTION_MODEL", ""),
            extraction_provider=getattr(s, "KG_BUILDER_EXTRACTION_PROVIDER", ""),
            progress_tracking=getattr(s, "KG_BUILDER_PROGRESS_TRACKING", True),
        )


# ---------------------------------------------------------------------------
# BuildProgress — per-document step-level tracking
# ---------------------------------------------------------------------------


@dataclass
class BuildStep:
    """A single pipeline step with timing."""

    name: str
    start: float
    end: float | None = None
    result: dict[str, Any] | None = None

    @property
    def duration(self) -> float:
        if self.end is not None:
            return self.end - self.start
        return time.monotonic() - self.start


class BuildProgress:
    """Per-document step-level progress tracker.

    Records start/end times for each pipeline step and emits Prometheus
    histogram observations for each completed step.

    Usage::

        progress = BuildProgress(doc_id)
        progress.step_start("extraction")
        ...
        progress.step_end({"entities": 5})
    """

    def __init__(self, doc_id: UUID) -> None:
        self.doc_id = doc_id
        self.steps: list[BuildStep] = []
        self._current: BuildStep | None = None
        self._start = time.monotonic()

    def step_start(self, name: str) -> None:
        """Mark the beginning of a pipeline step."""
        self._current = BuildStep(name=name, start=time.monotonic())

    def step_end(self, result: dict[str, Any] | None = None) -> None:
        """Mark the end of the current step and optionally record metrics."""
        if self._current is None:
            return
        self._current.end = time.monotonic()
        self._current.result = result
        duration = self._current.duration
        self.steps.append(self._current)
        self._current = None

        # Emit Prometheus metric
        if _metric_step_duration is not None:
            _metric_step_duration.labels(step=self.steps[-1].name).observe(duration)

    @property
    def total_duration(self) -> float:
        """Return total wall-clock time since creation."""
        return time.monotonic() - self._start


# ---------------------------------------------------------------------------
# GraphBuilder
# ---------------------------------------------------------------------------


class GraphBuilder:
    """Orchestrates the full KG construction pipeline.

    Accepts all dependencies via constructor for testability:

    - **extractor**: ``EntityExtractor`` — LLM-based entity extraction
    - **resolver**: ``EntityResolver`` — waterfall entity resolution (supports
      ``resolve_batch`` for parallel processing)
    - **entity_repo**: Module or protocol providing entity/relationship/alias CRUD
    - **db_session**: Async database session
    - **document_loader**: Optional — for loading document content by ID
    - **llm**: Optional — OpenAI-compatible client for extraction calls
    - **config**: Optional — ``BuilderConfig`` (defaults from ``Settings``)
    """

    __slots__ = (
        "_batch_size",
        "_config",
        "db",
        "document_loader",
        "entity_repo",
        "extractor",
        "llm",
        "resolver",
    )

    def __init__(
        self,
        extractor: EntityExtractor,
        resolver: EntityResolver,
        entity_repo: EntityRepoProtocol,
        db_session: AsyncSession,
        *,
        document_loader: DocumentLoaderProtocol | None = None,
        llm: LLMProtocol | None = None,
        batch_size: int | None = None,
        config: BuilderConfig | None = None,
    ) -> None:
        self.extractor: EntityExtractor = extractor
        self.resolver: EntityResolver = resolver
        self.entity_repo: EntityRepoProtocol = entity_repo
        self.db: AsyncSession = db_session
        self.document_loader: DocumentLoaderProtocol | None = document_loader
        self.llm: LLMProtocol | None = llm
        self._config = config or BuilderConfig()
        self._batch_size = batch_size if batch_size is not None else self._config.batch_size

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def build_from_document(
        self,
        document_id: UUID,
        org_id: UUID,
        *,
        content: str | None = None,
        llm: LLMProtocol | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Run the full pipeline on a single document.

        1. Load document content (or use provided *content*)
        2. Content hash check — skip if unchanged since last extraction
        3. Idempotency key check — skip if already processed
        4. Chunk with Paragraph Group Chunking
        5. Extract entities/relationships (single batch for small docs,
           batched sequential for large docs)
        6. Resolve each entity via ``resolve_batch`` (parallel)
        7. Create / merge / alias entities in the DB (parallel writes)
        8. Create relationships (resolving names → IDs)
        9. Description synthesis for newly created entities

        Per-step errors are collected and do **not** halt the pipeline.

        Args:
            document_id: UUID of the ``UnifiedDocument`` to process.
            org_id: Organization that owns the document.
            content: Optional — raw text content (bypasses document loading).
            llm: Optional — OpenAI-compatible client (overrides constructor).
            idempotency_key: Optional — if provided, skips processing when
                this key has been seen before (prevents duplicates on retry).

        Returns:
            Stats dict with pipeline results.  Includes ``"skipped": True``
            when the document content is unchanged.
        """
        # ── (0) Set up progress tracking ──────────────────────────────
        progress = BuildProgress(document_id) if self._config.progress_tracking else None

        def _progress(name: str) -> None:
            if progress is not None:
                progress.step_end()
                progress.step_start(name)

        start = datetime.now(UTC)
        llm_client = llm or self.llm

        if llm_client is None:
            raise ValueError(
                "An LLM client is required for extraction. "
                "Pass one to the constructor or to build_from_document()."
            )

        # ── (1) Load / resolve document content ──────────────────────
        if progress is not None:
            progress.step_start("load_document")

        doc: UnifiedDocument | None = None
        doc_content: str

        if content is not None:
            doc_content = content
        else:
            if self.document_loader is not None:
                doc = await self.document_loader.get_by_id(document_id)
            if doc is None:
                doc = await self.db.get(UnifiedDocument, document_id)
            if doc is None:
                raise ValueError(f"Document {document_id} not found")
            if doc.content is None:
                raise ValueError(f"Document {document_id} has no content")
            doc_content = doc.content

        # ── (2) Content hash check — skip unchanged docs ──────────────
        if self._config.content_hash_skip and doc is not None:
            current_hash = hashlib.sha256(doc_content.encode("utf-8")).hexdigest()
            if (
                doc.content_hash == current_hash
                and doc.last_kg_processed_at is not None
            ):
                logger.info(
                    "Document %s unchanged since last extraction; skipping build pipeline",
                    document_id,
                )
                if _metric_skipped is not None:
                    _metric_skipped.inc()
                if progress is not None:
                    progress.step_end()
                return {
                    "document_id": str(document_id),
                    "skipped": True,
                    "reason": "content_unchanged",
                }
            doc.content_hash = current_hash

        # ── (3) Idempotency key check ─────────────────────────────────
        if idempotency_key is not None:
            already_processed = await self._check_idempotency(
                org_id, idempotency_key
            )
            if already_processed is not None:
                logger.info(
                    "Idempotency key %r already processed for org %s; returning cached result",
                    idempotency_key,
                    org_id,
                )
                if progress is not None:
                    progress.step_end()
                return already_processed

        errors: list[dict[str, Any]] = []

        # ── (4) Chunk content ─────────────────────────────────────────
        chunks: list[str] = self.extractor.chunker.chunk(doc_content)
        logger.info("Document %s chunked into %d chunks", document_id, len(chunks))

        _progress("extraction")

        doc_text_for_small = doc_content.replace("\n", " ").strip()
        paragraph_count = len(doc_text_for_small.split(". ")) + 1

        all_entities: list[ExtractedEntity] = []
        all_relationships: list[ExtractedRelationship] = []

        model_override = self._config.extraction_model or None

        if paragraph_count <= self._config.small_doc_paragraph_threshold:
            # Small doc: single batch LLM call (cheaper)
            logger.debug(
                "Document %s has <=%d paragraphs; using single-batch extraction",
                document_id,
                self._config.small_doc_paragraph_threshold,
            )
            try:
                result = await self.extractor.extract_batch(
                    chunks, llm_client, model=model_override
                )
                all_entities.extend(result.entities)
                all_relationships.extend(result.relationships)
            except Exception as exc:
                logger.warning(
                    "Single-batch extraction failed for doc %s: %s",
                    document_id,
                    exc,
                )
                errors.append({
                    "phase": "extraction",
                    "error": str(exc),
                    "error_type": type(exc).__name__,
                })
        else:
            # Large doc: batched sequential extraction with concurrency
            total_batches = (
                len(chunks) + self._batch_size - 1
            ) // self._batch_size if chunks else 0
            for batch_num, i in enumerate(
                range(0, len(chunks), self._batch_size), start=1
            ):
                batch = chunks[i : i + self._batch_size]
                try:
                    result = await self.extractor.extract_with_retry(
                        batch, llm_client
                    )
                    all_entities.extend(result.entities)
                    all_relationships.extend(result.relationships)
                    logger.debug(
                        "Batch %d/%d: %d entities, %d relationships extracted",
                        batch_num,
                        total_batches,
                        len(result.entities),
                        len(result.relationships),
                    )
                except Exception as exc:
                    logger.warning(
                        "Batch %d extraction failed for document %s: %s",
                        batch_num,
                        document_id,
                        exc,
                    )
                    errors.append({
                        "batch": batch_num,
                        "chunks_count": len(batch),
                        "error": str(exc),
                        "error_type": type(exc).__name__,
                    })

        if _metric_extractions is not None:
            _metric_extractions.labels(
                status="success" if not errors else "partial"
            ).inc()

        _progress("resolution")

        if all_entities:
            resolution_map = await self._resolve_and_store_batch(
                all_entities, org_id, document_id, errors
            )
        else:
            resolution_map = {}

        # Extract stats from resolution map
        stats_created = sum(
            1 for v in resolution_map.values() if v.action == "create_new"
        )
        stats_merged = sum(
            1 for v in resolution_map.values() if v.action == "merge"
        )
        stats_aliased = sum(
            1 for v in resolution_map.values() if v.action == "alias"
        )

        # Build name → ID map from resolution results and DB lookups
        name_to_id: dict[str, UUID] = {}
        newly_created_entity_ids: list[UUID] = []

        for entity in all_entities:
            ent_name = entity.name
            entry = resolution_map.get(ent_name)
            if entry is not None:
                resolved = entry.resolution
                if resolved.action == "create_new":
                    eid = await self._get_entity_id_for_name(ent_name, org_id)
                    if eid is not None:
                        name_to_id[ent_name] = eid
                        if not entity.description:
                            newly_created_entity_ids.append(eid)
                elif resolved.action in ("merge", "alias"):
                    if resolved.canonical_id is not None:
                        name_to_id[ent_name] = resolved.canonical_id

        # ── (7) Create relationships ──────────────────────────────────
        _progress("relationships")

        stats_relationships = 0
        for rel in all_relationships:
            source_id = name_to_id.get(rel.source_entity_name)
            target_id = name_to_id.get(rel.target_entity_name)
            if source_id is None or target_id is None:
                logger.debug(
                    "Skipping relationship %s → %s: missing entity ID(s)",
                    rel.source_entity_name,
                    rel.target_entity_name,
                )
                continue
            try:
                stmt = select(GraphRelationship).where(
                    GraphRelationship.organization_id == org_id,
                    GraphRelationship.source_entity_id == source_id,
                    GraphRelationship.target_entity_id == target_id,
                    GraphRelationship.relationship_type == rel.relationship_type,
                    GraphRelationship.is_current == True,
                )
                res = await self.db.execute(stmt)
                existing_rel = res.scalar_one_or_none()

                if existing_rel:
                    await self.entity_repo.update_relationship(
                        self.db,
                        existing_rel,
                        source_document_ids=[str(document_id)],
                    )
                else:
                    await self.entity_repo.create_relationship(
                        self.db,
                        organization_id=org_id,
                        source_entity_id=source_id,
                        target_entity_id=target_id,
                        relationship_type=rel.relationship_type,
                        description=rel.description,
                        properties={"source_quote": rel.source_quote},
                        source_document_ids=[str(document_id)],
                        extraction_confidence=rel.confidence,
                    )
                stats_relationships += 1
            except Exception as exc:
                logger.warning(
                    "Failed to create relationship %s-%s in document %s: %s",
                    rel.source_entity_name,
                    rel.target_entity_name,
                    document_id,
                    exc,
                )
                errors.append({
                    "source_entity": rel.source_entity_name,
                    "target_entity": rel.target_entity_name,
                    "relationship_type": rel.relationship_type,
                    "error": str(exc),
                    "error_type": type(exc).__name__,
                })

        _progress("synthesis")

        if newly_created_entity_ids and (llm_client):
            for ent_id in newly_created_entity_ids:
                try:
                    await self._synthesize_entity_description(
                        ent_id, org_id, llm_client
                    )
                except Exception as exc:
                    logger.warning(
                        "Failed description synthesis for entity %s: %s",
                        ent_id,
                        exc,
                    )

        # ── (9) Finalise ──────────────────────────────────────────────
        if progress is not None:
            progress.step_end()

        elapsed = (datetime.now(UTC) - start).total_seconds()

        if _metric_entities_stored is not None:
            _metric_entities_stored.labels(action="created").inc(stats_created)
            _metric_entities_stored.labels(action="merged").inc(stats_merged)
            _metric_entities_stored.labels(action="aliased").inc(stats_aliased)

        if _metric_duration is not None:
            _metric_duration.observe(elapsed)

        # Update content_hash on the persisted document if it was loaded from DB
        if doc is not None and doc.content_hash is None:
            doc.content_hash = hashlib.sha256(
                doc_content.encode("utf-8")
            ).hexdigest()
            self.db.add(doc)

        logger.info(
            "Document %s processed in %.2fs: created=%d merged=%d aliased=%d "
            "rels=%d errors=%d",
            document_id,
            elapsed,
            stats_created,
            stats_merged,
            stats_aliased,
            stats_relationships,
            len(errors),
        )

        result = {
            "document_id": str(document_id),
            "entities_created": stats_created,
            "entities_merged": stats_merged,
            "entities_aliased": stats_aliased,
            "relationships_created": stats_relationships,
            "errors": errors,
            "elapsed_seconds": round(elapsed, 3),
        }

        # Cache idempotency result
        if idempotency_key is not None:
            await self._mark_idempotent(org_id, idempotency_key, result)

        return result

    async def nightly_consolidation(
        self,
        org_id: UUID,
        *,
        use_celery: bool = False,
        idempotency_prefix: str | None = None,
    ) -> dict[str, Any]:
        """Nightly consolidation run for an organization.

        Processes unindexed documents and discovers cross-document
        relationships between existing entities.

        Args:
            org_id: Organization whose documents to process.
            use_celery: If True, dispatches Celery tasks instead of
                processing in-process.
            idempotency_prefix: Optional — each document gets an
                idempotency key ``{prefix}:{doc_id}``.

        Returns:
            Consolidated stats across all documents processed.
        """
        start = datetime.now(UTC)
        consolidated: dict[str, Any] = {
            "org_id": str(org_id),
            "documents_processed": 0,
            "documents_failed": 0,
            "entities_created": 0,
            "entities_merged": 0,
            "entities_aliased": 0,
            "relationships_created": 0,
            "errors": [],
            "elapsed_seconds": 0.0,
        }

        if self.document_loader is None:
            logger.warning("No document_loader configured; nightly consolidation skipped")
            return consolidated

        unprocessed = await self.document_loader.get_unprocessed(org_id)

        docs_to_process = []
        for doc in unprocessed:
            if getattr(doc, "last_kg_processed_at", None) and doc.source_updated_at:
                if doc.source_updated_at <= doc.last_kg_processed_at:
                    logger.info(
                        "Skipping document %s: already processed (incremental).",
                        doc.id,
                    )
                    continue
            docs_to_process.append(doc)

        if not docs_to_process:
            logger.info("No documents to process for org %s", org_id)
            consolidated["elapsed_seconds"] = round(
                (datetime.now(UTC) - start).total_seconds(), 3
            )
            return consolidated

        if use_celery:
            from app.worker.tasks.kg_tasks import process_document_kg

            for doc in docs_to_process:
                process_document_kg.delay(str(doc.id), str(org_id))
                consolidated["documents_processed"] += 1
        else:
            # Process each document; track failures separately
            success_count = 0
            fail_count = 0

            for doc in docs_to_process:
                try:
                    key = (
                        f"{idempotency_prefix}:{doc.id}"
                        if idempotency_prefix
                        else None
                    )
                    doc_result = await self.build_from_document(
                        doc.id, org_id, idempotency_key=key
                    )
                    if doc_result.get("skipped"):
                        success_count += 1
                        continue
                    consolidated["entities_created"] += doc_result.get(
                        "entities_created", 0
                    )
                    consolidated["entities_merged"] += doc_result.get(
                        "entities_merged", 0
                    )
                    consolidated["entities_aliased"] += doc_result.get(
                        "entities_aliased", 0
                    )
                    consolidated["relationships_created"] += doc_result.get(
                        "relationships_created", 0
                    )
                    if doc_result.get("errors"):
                        consolidated["errors"].extend(
                            {
                                "document_id": str(doc.id),
                                **e,
                            }
                            for e in doc_result["errors"]
                        )
                    success_count += 1
                except Exception as exc:
                    logger.error(
                        "Failed to process document %s: %s", doc.id, exc
                    )
                    consolidated["errors"].append({
                        "document_id": str(doc.id),
                        "error": str(exc),
                        "error_type": type(exc).__name__,
                    })
                    fail_count += 1

            consolidated["documents_processed"] = success_count
            consolidated["documents_failed"] = fail_count

            # Phase 1.3: Only update last_kg_processed_at when ALL docs succeed
            if fail_count == 0 and success_count > 0:
                for doc in docs_to_process:
                    doc.last_kg_processed_at = datetime.now(UTC)
                    self.db.add(doc)
                await self.db.flush()
                logger.info(
                    "Updated last_kg_processed_at for %d documents",
                    success_count,
                )

        elapsed = (datetime.now(UTC) - start).total_seconds()
        consolidated["elapsed_seconds"] = round(elapsed, 3)
        logger.info(
            "Nightly consolidation for org %s complete: %d processed, %d failed (%.2fs)",
            org_id,
            consolidated["documents_processed"],
            consolidated["documents_failed"],
            elapsed,
        )
        return consolidated

    # ------------------------------------------------------------------
    # Batch resolution & storage (Phase 2)
    # ------------------------------------------------------------------

    async def _resolve_and_store_batch(
        self,
        entities: list[ExtractedEntity],
        org_id: UUID,
        document_id: UUID,
        errors: list[dict[str, Any]],
    ) -> dict[str, "_ResolutionEntry"]:
        """Resolve multiple entities via ``resolve_batch`` and persist results.

        Uses the resolver's ``resolve_batch`` for parallel LLM verification,
        then persists each entity with ``asyncio.gather`` for parallel DB I/O.

        Returns a mapping of entity name → ``_ResolutionEntry`` with the
        resolution result and optional stored entity ID.
        """
        from app.db.models.entity import GraphEntity

        if not entities:
            return {}

        resolvables: list[ResolvableEntity] = [
            _ResolvableWrapper(e) for e in entities
        ]

        batch_results = await self.resolver.resolve_batch(resolvables, org_id)

        resolution_map: dict[str, "_ResolutionEntry"] = {}

        async def _store_one(
            entity: ExtractedEntity, result: ResolutionResult
        ) -> tuple[str, _ResolutionEntry | None]:
            ent_name = entity.name
            try:
                entry = await self._persist_resolution(
                    entity, result, org_id, str(document_id)
                )
                return ent_name, entry
            except Exception as exc:
                logger.warning(
                    "Failed to persist entity %r: %s", ent_name, exc
                )
                errors.append({
                    "entity_name": ent_name,
                    "entity_type": entity.entity_type,
                    "error": str(exc),
                    "error_type": type(exc).__name__,
                })
                return ent_name, None

        # Parallel DB writes — zip with original entities for correct type
        tasks = [_store_one(e, r) for e, (_, r) in zip(entities, batch_results)]
        store_results = await asyncio.gather(*tasks)

        for ent_name, entry in store_results:
            if entry is not None:
                resolution_map[ent_name] = entry

        return resolution_map

    async def _persist_resolution(
        self,
        entity: ExtractedEntity,
        resolution: ResolutionResult,
        org_id: UUID,
        doc_id_str: str,
    ) -> _ResolutionEntry | None:
        """Persist a single resolution result to the database.

        Returns a ``_ResolutionEntry`` with the action and entity ID, or
        ``None`` if the persistence failed.
        """
        from app.db.models.entity import GraphEntity

        normalized = entity.name.lower().strip()

        if resolution.action == "create_new":
            created = await self.entity_repo.create_entity(
                self.db,
                organization_id=org_id,
                entity_type=entity.entity_type,
                name=entity.name,
                normalized_name=normalized,
                description=entity.description,
                properties=entity.properties,
                source_document_ids=[doc_id_str],
                extraction_confidence=entity.confidence,
            )
            entity_id = created.id if hasattr(created, "id") else None
            return _ResolutionEntry(
                resolution=resolution,
                entity_id=entity_id,
                action="create_new",
            )

        elif resolution.action == "merge":
            if resolution.canonical_id is None:
                raise ValueError(
                    f"Resolution returned action=merge but canonical_id is None "
                    f"for {entity.name!r}"
                )
            await self._merge_entity(
                entity, resolution, org_id, doc_id_str
            )
            return _ResolutionEntry(
                resolution=resolution,
                entity_id=resolution.canonical_id,
                action="merge",
            )

        elif resolution.action == "alias":
            if resolution.canonical_id is None:
                raise ValueError(
                    f"Resolution returned action=alias but canonical_id is None "
                    f"for {entity.name!r}"
                )
            await self.entity_repo.create_alias(
                self.db,
                organization_id=org_id,
                canonical_entity_id=resolution.canonical_id,
                alias_name=entity.name,
                normalized_alias=normalized,
                resolution_method="llm_verified",
                resolution_confidence=resolution.confidence,
            )
            return _ResolutionEntry(
                resolution=resolution,
                entity_id=resolution.canonical_id,
                action="alias",
            )

        return None

    async def _merge_entity(
        self,
        entity: ExtractedEntity,
        resolution: ResolutionResult,
        org_id: UUID,
        doc_id_str: str,
    ) -> None:
        """Merge an extracted entity into an existing canonical entity.

        Handles SCD-2 versioning when description or properties have changed,
        using deep equality comparison (``json.dumps(sort_keys=True)``).

        Registers the extracted name as an alias when it differs from the
        canonical name.
        """
        from app.db.models.entity import GraphEntity

        if resolution.canonical_id is None:
            raise ValueError("Merge requires canonical_id")

        canonical = await self.db.get(GraphEntity, resolution.canonical_id)
        if canonical is None:
            raise ValueError(
                f"Canonical entity {resolution.canonical_id} not found "
                f"for merge of {entity.name!r}"
            )

        desc_changed = False
        if entity.description:
            desc_changed = entity.description != canonical.description

        props_changed = self._deep_props_changed(
            canonical.properties, entity.properties
        )

        if desc_changed or props_changed:
            logger.info(
                "Triggering SCD-2 version update for entity %s (%s) "
                "due to content change",
                canonical.name,
                canonical.id,
            )
            await self.entity_repo.version_entity(
                self.db,
                canonical.id,
                description=entity.description or canonical.description,
                properties=entity.properties,
                source_document_ids=[doc_id_str],
                extraction_confidence=max(
                    entity.confidence,
                    canonical.extraction_confidence or 0.0,
                ),
            )
        else:
            await self.entity_repo.update_entity(
                self.db,
                canonical,
                source_document_ids=[doc_id_str],
                extraction_confidence=max(
                    entity.confidence,
                    canonical.extraction_confidence or 0.0,
                ),
            )

        # Register alias when names differ (case-insensitive)
        normalized = entity.name.lower().strip()
        if canonical.normalized_name != normalized:
            await self.entity_repo.create_alias(
                self.db,
                organization_id=org_id,
                canonical_entity_id=resolution.canonical_id,
                alias_name=entity.name,
                normalized_alias=normalized,
                resolution_method="llm_verified",
                resolution_confidence=resolution.confidence,
            )

    # ------------------------------------------------------------------
    # Idempotency helpers (Phase 3)
    # ------------------------------------------------------------------

    async def _check_idempotency(
        self, org_id: UUID, key: str
    ) -> dict[str, Any] | None:
        """Check if an idempotency key has already been processed.

        Returns the cached result dict if found, ``None`` otherwise.
        """
        try:
            from app.clients.redis import RedisClient

            redis = RedisClient()
            await redis.connect()
            try:
                cache_key = f"idempotency:{org_id}:{key}"
                raw = await redis.get(cache_key)
                if raw is not None:
                    return json.loads(raw)
            finally:
                await redis.close()
        except Exception:
            logger.debug("Idempotency check failed (non-fatal)")
        return None

    async def _mark_idempotent(
        self, org_id: UUID, key: str, result: dict[str, Any]
    ) -> None:
        """Mark an idempotency key as processed with its result.

        The cached result is returned on subsequent ``_check_idempotency``
        calls within the TTL window.
        """
        if self._config.idempotency_ttl <= 0:
            return
        try:
            from app.clients.redis import RedisClient

            redis = RedisClient()
            await redis.connect()
            try:
                cache_key = f"idempotency:{org_id}:{key}"
                await redis.set(
                    cache_key,
                    json.dumps(result, default=str),
                    ttl=self._config.idempotency_ttl,
                )
            finally:
                await redis.close()
        except Exception:
            logger.debug("Idempotency mark failed (non-fatal)")

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _load_document_content(self, document_id: UUID) -> str:
        """Load document text content by ID.

        Tries the injected ``document_loader`` first; falls back to a
        direct DB query on ``UnifiedDocument``.
        """
        if self.document_loader is not None:
            doc = await self.document_loader.get_by_id(document_id)
            if doc is not None and doc.content is not None:
                return doc.content

        doc = await self.db.get(UnifiedDocument, document_id)
        if doc is None:
            raise ValueError(f"Document {document_id} not found")
        if doc.content is None:
            raise ValueError(f"Document {document_id} has no content")
        return doc.content

    async def _resolve_and_store(
        self,
        entity: ExtractedEntity,
        org_id: UUID,
        doc_id_str: str,
    ) -> ResolutionResult:
        """Resolve a single extracted entity and persist the action.

        This is the sequential (non-batch) path, kept for backward
        compatibility.  Prefer ``_resolve_and_store_batch`` for new code.

        - ``create_new`` → create a new entity
        - ``merge`` → update the existing canonical entity
        - ``alias`` → register an alias pointing at the canonical entity
        """
        resolvable = _ResolvableWrapper(entity)
        resolution = await self.resolver.resolve(resolvable, org_id)

        normalized = entity.name.lower().strip()

        if resolution.action == "create_new":
            await self.entity_repo.create_entity(
                self.db,
                organization_id=org_id,
                entity_type=entity.entity_type,
                name=entity.name,
                normalized_name=normalized,
                description=entity.description,
                properties=entity.properties,
                source_document_ids=[doc_id_str],
                extraction_confidence=entity.confidence,
            )

        elif resolution.action == "merge":
            if resolution.canonical_id is None:
                raise ValueError(
                    f"Resolution returned action=merge but canonical_id is None "
                    f"for {entity.name!r}"
                )
            await self._merge_entity(entity, resolution, org_id, doc_id_str)

        elif resolution.action == "alias":
            if resolution.canonical_id is None:
                raise ValueError(
                    f"Resolution returned action=alias but canonical_id is None "
                    f"for {entity.name!r}"
                )
            await self.entity_repo.create_alias(
                self.db,
                organization_id=org_id,
                canonical_entity_id=resolution.canonical_id,
                alias_name=entity.name,
                normalized_alias=normalized,
                resolution_method="llm_verified",
                resolution_confidence=resolution.confidence,
            )

        return resolution

    async def _get_entity_id_for_name(
        self, name: str, org_id: UUID
    ) -> UUID | None:
        """Look up a canonical entity UUID by name (post-resolution).

        Used during relationship creation to map extracted entity names to
        concrete IDs.  Entities must have already been flushed to the DB.
        """
        normalized = name.lower().strip()
        db_entity = await self.entity_repo.get_entity_by_normalized_name(
            self.db, org_id, normalized
        )
        if db_entity is None:
            return None
        raw_id = getattr(db_entity, "id", None)
        if isinstance(raw_id, UUID):
            return raw_id
        return None

    async def _synthesize_entity_description(
        self,
        entity_id: UUID,
        org_id: UUID,
        llm: LLMProtocol,
    ) -> None:
        """Fetch source quotes from relationships and synthesize a description.

        Uses paginated relationship queries (Phase 1.2) to avoid loading
        10k+ relationships for hub entities.
        """
        from app.db.models.entity import GraphEntity

        entity = await self.db.get(GraphEntity, entity_id)
        if not entity:
            return

        # Paginated relationship fetch
        page_size = self._config.relationship_page_size
        max_pages = self._config.relationship_max_pages
        all_rels: list[GraphRelationship] = []
        offset = 0

        for page_num in range(max_pages):
            batch = await self.entity_repo.get_relationships_for_entity(
                self.db,
                entity_id,
                limit=page_size,
                skip=offset,
            )
            if not batch:
                break
            all_rels.extend(batch)
            offset += page_size

        if not all_rels:
            return

        # Extract source quotes from relationship properties
        quotes: list[str] = []
        for rel in all_rels:
            try:
                props = rel.properties
                if isinstance(props, str):
                    props = json.loads(props)
                quote = props.get("source_quote") if isinstance(props, dict) else None
                if quote and isinstance(quote, str) and quote.strip():
                    quotes.append(quote.strip())
            except Exception:
                pass

        if not quotes:
            return

        prompt = (
            f"Write a comprehensive, professional description for the entity "
            f"named '{entity.name}' ({entity.entity_type}) based on the "
            f"following context quotes extracted from source documents:\n\n"
            + "\n".join(f"- {q}" for q in set(quotes))
            + "\n\nKeep the description factual, concise, and focused on "
            "the entity's role/meaning in the organization. "
            "Write only the description text without any prefixes or wrappers."
        )

        try:
            description = await llm.invoke(prompt)
            if description and len(description.strip()) > 5:
                entity.description = description.strip()
                self.db.add(entity)
                await self.db.flush()
                logger.info(
                    "Synthesized description for entity %s (%s): %.50s",
                    entity.name,
                    entity_id,
                    entity.description or "",
                )
        except Exception as e:
            logger.warning(
                "Failed to synthesize description for entity %s: %s",
                entity.name,
                e,
            )

    # ------------------------------------------------------------------
    # Static helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _deep_props_changed(
        old_props: Any, new_props: dict[str, Any]
    ) -> bool:
        """Deep comparison of entity properties using JSON serialisation.

        Handles nested dicts, different types, and None values correctly.
        This is the Phase 1.4 fix — replaces the broken ``!=`` iteration
        that missed structural differences in nested dicts.
        """
        # Deserialise old_props if it's a JSON string
        if isinstance(old_props, str):
            try:
                old_props = json.loads(old_props)
            except (json.JSONDecodeError, TypeError):
                old_props = {}
        if not isinstance(old_props, dict):
            old_props = {}

        # Both None / empty
        if not old_props and not new_props:
            return False

        # One is None/empty but the other has content
        if not old_props or not new_props:
            return True

        old_json = json.dumps(old_props, sort_keys=True, default=str)
        new_json = json.dumps(new_props, sort_keys=True, default=str)
        return old_json != new_json


# ---------------------------------------------------------------------------
# Resolution entry — tracks outcome of persisting a resolved entity
# ---------------------------------------------------------------------------


@dataclass
class _ResolutionEntry:
    """Tracks the result of persisting a resolved entity."""

    resolution: ResolutionResult
    entity_id: UUID | None
    action: str


# ---------------------------------------------------------------------------
# Internal helper — adapts ExtractedEntity to ResolvableEntity protocol
# ---------------------------------------------------------------------------


class _ResolvableWrapper:
    """Wraps an ``ExtractedEntity`` to satisfy the ``ResolvableEntity``
    protocol expected by ``EntityResolver.resolve()``.

    Uses plain attributes rather than properties to satisfy pyright's
    protocol invariance checks.
    """

    __slots__ = ("description", "entity_type", "name", "properties")

    def __init__(self, entity: ExtractedEntity) -> None:
        self.name: str = entity.name
        self.entity_type: str = entity.entity_type
        self.description: str | None = entity.description
        self.properties: dict[str, object] = entity.properties
