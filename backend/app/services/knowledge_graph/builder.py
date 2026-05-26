"""GraphBuilder — orchestrates the full knowledge graph construction pipeline.

Pipeline: documents → chunk → extract → resolve → merge/store → relationships.
Also provides nightly consolidation for cross-document relationship discovery.

See: docs/features/02-knowledge-graph.md Part 5
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.document import UnifiedDocument
from app.services.knowledge_graph.extractor import (
    EntityExtractor,
    ExtractedEntity,
    ExtractedRelationship,
    ExtractionResult,
)
from app.services.knowledge_graph.resolver import EntityResolver, ResolutionResult, ResolvableEntity

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Protocols for dependency injection / testability
# ---------------------------------------------------------------------------


class EntityRepoProtocol(Protocol):
    """Protocol for entity repository write operations used by the builder.

    Mirrors the module-level functions in ``app.repositories.entity_repo``
    so that the builder can be tested with mocks.
    """

    async def create_entity(
        self,
        db: AsyncSession,
        *,
        organization_id: UUID,
        entity_type: str,
        name: str,
        normalized_name: str,
        description: str | None = None,
        properties: dict[str, Any] | None = None,
        source_document_ids: list[str] | None = None,
        extraction_confidence: float = 1.0,
    ) -> object: ...

    async def update_entity(
        self,
        db: AsyncSession,
        entity: object,
        *,
        name: str | None = None,
        description: str | None = None,
        properties: dict[str, Any] | None = None,
        source_document_ids: list[str] | None = None,
        extraction_confidence: float | None = None,
    ) -> object: ...

    async def version_entity(
        self,
        db: AsyncSession,
        entity_id: UUID,
        *,
        description: str | None = None,
        properties: dict[str, Any] | None = None,
        source_document_ids: list[str] | None = None,
        extraction_confidence: float | None = None,
    ) -> object: ...

    async def create_relationship(
        self,
        db: AsyncSession,
        *,
        organization_id: UUID,
        source_entity_id: UUID,
        target_entity_id: UUID,
        relationship_type: str,
        description: str | None = None,
        properties: dict[str, Any] | None = None,
        source_document_ids: list[str] | None = None,
        extraction_confidence: float = 1.0,
    ) -> object: ...

    async def update_relationship(
        self,
        db: AsyncSession,
        rel: object,
        *,
        description: str | None = None,
        properties: dict[str, Any] | None = None,
        source_document_ids: list[str] | None = None,
    ) -> object: ...

    async def create_alias(
        self,
        db: AsyncSession,
        *,
        organization_id: UUID,
        canonical_entity_id: UUID,
        alias_name: str,
        normalized_alias: str,
        resolution_method: str = "llm_verified",
        resolution_confidence: float = 1.0,
    ) -> object: ...

    async def get_entity_by_normalized_name(
        self, db: AsyncSession, organization_id: UUID, normalized_name: str
    ) -> object | None: ...


class DocumentLoaderProtocol(Protocol):
    """Protocol for loading document content by ID during processing."""

    async def get_by_id(self, document_id: UUID) -> UnifiedDocument | None: ...

    async def get_unprocessed(self, org_id: UUID) -> list[UnifiedDocument]: ...


class LLMProtocol(Protocol):
    """Protocol for an OpenAI-compatible LLM client used in extraction."""

    chat: Any  # exposes chat.completions.create(**kwargs)


# ---------------------------------------------------------------------------
# GraphBuilder
# ---------------------------------------------------------------------------


class GraphBuilder:
    """Orchestrates the full KG construction pipeline.

    Accepts all dependencies via constructor for testability:

    - **extractor**: ``EntityExtractor`` — LLM-based entity extraction
    - **resolver**: ``EntityResolver`` — waterfall entity resolution
    - **entity_repo**: Module or protocol providing entity/relationship/alias CRUD
    - **db_session**: Async database session
    - **document_loader**: Optional — for loading document content by ID
    - **llm**: Optional — OpenAI-compatible client for extraction calls

    Typical usage::

        builder = GraphBuilder(
            extractor=EntityExtractor(),
            resolver=EntityResolver(repo=repo, embedder=embedder),
            entity_repo=entity_repo,
            db_session=db,
            llm=openai_client,
        )
        stats = await builder.build_from_document(document_id, org_id)
    """

    _BATCH_SIZE: int = 5  # chunks per LLM extraction call

    __slots__ = (
        "_batch_size",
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
        batch_size: int = 5,
    ) -> None:
        self.extractor: EntityExtractor = extractor
        self.resolver: EntityResolver = resolver
        self.entity_repo: EntityRepoProtocol = entity_repo
        self.db: AsyncSession = db_session
        self.document_loader: DocumentLoaderProtocol | None = document_loader
        self.llm: LLMProtocol | None = llm
        self._batch_size: int = batch_size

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
    ) -> dict[str, Any]:
        """Run the full pipeline on a single document.

        1. Load document content
        2. Chunk with Paragraph Group Chunking
        3. Batch-extract entities/relationships (5 chunks per call)
        4. Resolve each entity against the existing graph
        5. Create / merge / alias entities in the DB
        6. Create relationships (resolving names → IDs)

        Per-chunk extraction errors are collected and do **not** halt
        the entire pipeline.

        Args:
            document_id: UUID of the ``UnifiedDocument`` to process.
            org_id: Organization that owns the document.
            content: Optional — raw text content (bypasses document loading).
            llm: Optional — OpenAI-compatible client (overrides constructor).

        Returns:
            Stats dict with: ``entities_created``, ``entities_merged``,
            ``entities_aliased``, ``relationships_created``, ``errors`` (list),
            ``elapsed_seconds``.
        """
        start = datetime.now(UTC)
        llm_client = llm or self.llm

        if llm_client is None:
            raise ValueError(
                "An LLM client is required for extraction. "
                "Pass one to the constructor or to build_from_document()."
            )

        # ---- (a) Load document content ----
        if content is not None:
            doc_content = content
        else:
            doc_content = await self._load_document_content(document_id)

        # ---- (b) Chunk content ----
        chunks: list[str] = self.extractor.chunker.chunk(doc_content)
        logger.info("Document %s chunked into %d chunks", document_id, len(chunks))

        # ---- (c) Batch extract with per-batch error handling ----
        all_entities: list[ExtractedEntity] = []
        all_relationships: list[ExtractedRelationship] = []
        errors: list[dict[str, Any]] = []

        total_batches = (len(chunks) + self._batch_size - 1) // self._batch_size if chunks else 0
        for batch_num, i in enumerate(range(0, len(chunks), self._batch_size), start=1):
            batch = chunks[i : i + self._batch_size]
            try:
                result: ExtractionResult = await self.extractor.extract_with_retry(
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
                errors.append(
                    {
                        "batch": batch_num,
                        "chunks_count": len(batch),
                        "error": str(exc),
                        "error_type": type(exc).__name__,
                    }
                )

        # ---- (d) Resolve & store each entity ----
        stats_created: int = 0
        stats_merged: int = 0
        stats_aliased: int = 0
        name_to_id: dict[str, UUID] = {}
        newly_created_entity_ids: list[UUID] = []

        doc_id_str = str(document_id)

        for entity in all_entities:
            ent_name = entity.name
            try:
                resolution: ResolutionResult = await self._resolve_and_store(
                    entity, org_id, doc_id_str
                )
                if resolution.action == "create_new":
                    stats_created += 1
                    resolved_id = await self._get_entity_id_for_name(ent_name, org_id)
                    if resolved_id and not entity.description:
                        newly_created_entity_ids.append(resolved_id)
                elif resolution.action == "merge":
                    stats_merged += 1
                elif resolution.action == "alias":
                    stats_aliased += 1

                # Track name → ID mapping for relationship creation
                resolved_id: UUID | None = await self._get_entity_id_for_name(ent_name, org_id)
                if resolved_id is not None:
                    name_to_id[ent_name] = resolved_id
            except Exception as exc:
                logger.warning(
                    "Failed to resolve/store entity %r in document %s: %s",
                    ent_name,
                    document_id,
                    exc,
                )
                errors.append(
                    {
                        "entity_name": ent_name,
                        "entity_type": entity.entity_type,
                        "error": str(exc),
                        "error_type": type(exc).__name__,
                    }
                )

        # ---- (e) Create relationships ----
        stats_relationships: int = 0
        from app.db.models.relationship import GraphRelationship
        from sqlalchemy import select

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
                # Check for existing relationship for deduplication
                stmt = select(GraphRelationship).where(
                    GraphRelationship.organization_id == org_id,
                    GraphRelationship.source_entity_id == source_id,
                    GraphRelationship.target_entity_id == target_id,
                    GraphRelationship.relationship_type == rel.relationship_type,
                    GraphRelationship.is_current == True
                )
                res = await self.db.execute(stmt)
                existing_rel = res.scalar_one_or_none()

                if existing_rel:
                    await self.entity_repo.update_relationship(
                        self.db,
                        existing_rel,
                        source_document_ids=[doc_id_str],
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
                        source_document_ids=[doc_id_str],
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
                errors.append(
                    {
                        "source_entity": rel.source_entity_name,
                        "target_entity": rel.target_entity_name,
                        "relationship_type": rel.relationship_type,
                        "error": str(exc),
                        "error_type": type(exc).__name__,
                    }
                )

        # ---- (f) Description synthesis for newly created entities ----
        if newly_created_entity_ids and (llm or self.llm):
            active_llm = llm or self.llm
            for ent_id in newly_created_entity_ids:
                try:
                    await self._synthesize_entity_description(ent_id, org_id, active_llm)
                except Exception as exc:
                    logger.warning("Failed description synthesis for entity %s: %s", ent_id, exc)

        elapsed = (datetime.now(UTC) - start).total_seconds()
        logger.info(
            "Document %s processed in %.2fs: created=%d merged=%d aliased=%d rels=%d errors=%d",
            document_id,
            elapsed,
            stats_created,
            stats_merged,
            stats_aliased,
            stats_relationships,
            len(errors),
        )

        return {
            "document_id": str(document_id),
            "entities_created": stats_created,
            "entities_merged": stats_merged,
            "entities_aliased": stats_aliased,
            "relationships_created": stats_relationships,
            "errors": errors,
            "elapsed_seconds": round(elapsed, 3),
        }

    async def nightly_consolidation(self, org_id: UUID, *, use_celery: bool = False) -> dict[str, Any]:
        """Nightly consolidation run for an organization.

        Processes unindexed documents and discovers cross-document
        relationships between existing entities.

        Returns consolidated stats across all documents processed.
        """
        import asyncio
        start = datetime.now(UTC)
        consolidated: dict[str, Any] = {
            "org_id": str(org_id),
            "documents_processed": 0,
            "entities_created": 0,
            "entities_merged": 0,
            "entities_aliased": 0,
            "relationships_created": 0,
            "errors": [],
            "elapsed_seconds": 0.0,
        }

        if self.document_loader is not None:
            unprocessed = await self.document_loader.get_unprocessed(org_id)
            
            # Filter docs to process
            docs_to_process = []
            for doc in unprocessed:
                if getattr(doc, "last_kg_processed_at", None) and doc.source_updated_at:
                    if doc.source_updated_at <= doc.last_kg_processed_at:
                        logger.info("Skipping document %s: already processed for KG (incremental).", doc.id)
                        continue
                docs_to_process.append(doc)

            if use_celery:
                from app.worker.tasks.kg_tasks import process_document_kg
                for doc in docs_to_process:
                    process_document_kg.delay(str(doc.id), str(org_id))
                    consolidated["documents_processed"] += 1
            else:
                # 1. Load document content sequentially to avoid concurrent DB access on same session
                doc_contents = []
                for doc in docs_to_process:
                    try:
                        content = doc.content
                        if not content:
                            content = await self._load_document_content(doc.id)
                        doc_contents.append((doc, content))
                    except Exception as exc:
                        consolidated["errors"].append({
                            "document_id": str(doc.id),
                            "error": f"Failed to load content: {exc}",
                            "error_type": type(exc).__name__
                        })

                # 2. Run LLM extraction in parallel using asyncio.gather (no DB access here)
                semaphore = asyncio.Semaphore(3)
                
                async def extract_parallel_llm(doc, content):
                    async with semaphore:
                        try:
                            chunks = self.extractor.chunker.chunk(content)
                            all_entities = []
                            all_relationships = []
                            errors = []
                            
                            # Use parallel batch extraction if available on extractor
                            if hasattr(self.extractor, "extract_parallel") and (self.llm or getattr(self, "llm", None)):
                                results = await self.extractor.extract_parallel(chunks, self.llm)
                                for res in results:
                                    if isinstance(res, Exception):
                                        errors.append({"error": str(res)})
                                    else:
                                        all_entities.extend(res.entities)
                                        all_relationships.extend(res.relationships)
                            else:
                                active_llm = self.llm
                                if active_llm:
                                    for batch_num, i in enumerate(range(0, len(chunks), self._batch_size), start=1):
                                        batch = chunks[i : i + self._batch_size]
                                        res = await self.extractor.extract_with_retry(batch, active_llm)
                                        all_entities.extend(res.entities)
                                        all_relationships.extend(res.relationships)
                            return doc, all_entities, all_relationships, errors, None
                        except Exception as exc:
                            return doc, [], [], [], exc

                extraction_tasks = [extract_parallel_llm(doc, content) for doc, content in doc_contents]
                extraction_results = await asyncio.gather(*extraction_tasks)

                # 3. Resolve and write to database sequentially to avoid concurrency issues on the DB session
                for doc, entities, relationships, extract_errors, exc in extraction_results:
                    if exc:
                        logger.error("Nightly consolidation LLM extraction failed for doc %s: %s", doc.id, exc)
                        consolidated["errors"].append({
                            "document_id": str(doc.id),
                            "error": str(exc),
                            "error_type": type(exc).__name__
                        })
                        continue

                    if extract_errors:
                        consolidated["errors"].extend(extract_errors)

                    try:
                        stats_created = 0
                        stats_merged = 0
                        stats_aliased = 0
                        name_to_id = {}
                        newly_created_entity_ids = []
                        doc_id_str = str(doc.id)

                        for entity in entities:
                            ent_name = entity.name
                            try:
                                resolution = await self._resolve_and_store(entity, org_id, doc_id_str)
                                if resolution.action == "create_new":
                                    stats_created += 1
                                    resolved_id = await self._get_entity_id_for_name(ent_name, org_id)
                                    if resolved_id and not entity.description:
                                        newly_created_entity_ids.append(resolved_id)
                                elif resolution.action == "merge":
                                    stats_merged += 1
                                elif resolution.action == "alias":
                                    stats_aliased += 1

                                resolved_id = await self._get_entity_id_for_name(ent_name, org_id)
                                if resolved_id is not None:
                                    name_to_id[ent_name] = resolved_id
                            except Exception as e:
                                consolidated["errors"].append({
                                    "document_id": str(doc.id),
                                    "entity_name": ent_name,
                                    "error": f"Resolution failed: {e}",
                                    "error_type": type(e).__name__
                                })

                        # Create relationships
                        from app.db.models.relationship import GraphRelationship
                        from sqlalchemy import select
                        stats_relationships = 0

                        for rel in relationships:
                            source_id = name_to_id.get(rel.source_entity_name)
                            target_id = name_to_id.get(rel.target_entity_name)
                            if source_id is None or target_id is None:
                                continue
                            try:
                                stmt = select(GraphRelationship).where(
                                    GraphRelationship.organization_id == org_id,
                                    GraphRelationship.source_entity_id == source_id,
                                    GraphRelationship.target_entity_id == target_id,
                                    GraphRelationship.relationship_type == rel.relationship_type,
                                    GraphRelationship.is_current == True
                                )
                                res = await self.db.execute(stmt)
                                existing_rel = res.scalar_one_or_none()

                                if existing_rel:
                                    await self.entity_repo.update_relationship(
                                        self.db,
                                        existing_rel,
                                        source_document_ids=[doc_id_str],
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
                                        source_document_ids=[doc_id_str],
                                        extraction_confidence=rel.confidence,
                                    )
                                stats_relationships += 1
                            except Exception as e:
                                consolidated["errors"].append({
                                    "document_id": str(doc.id),
                                    "source": rel.source_entity_name,
                                    "target": rel.target_entity_name,
                                    "error": f"Relationship failed: {e}",
                                    "error_type": type(e).__name__
                                })

                        # Description synthesis
                        if newly_created_entity_ids and self.llm:
                            for ent_id in newly_created_entity_ids:
                                try:
                                    await self._synthesize_entity_description(ent_id, org_id, self.llm)
                                except Exception as e:
                                    logger.warning("Failed description synthesis for entity %s: %s", ent_id, e)

                        consolidated["documents_processed"] += 1
                        consolidated["entities_created"] += stats_created
                        consolidated["entities_merged"] += stats_merged
                        consolidated["entities_aliased"] += stats_aliased
                        consolidated["relationships_created"] += stats_relationships

                        # Update last_kg_processed_at
                        doc.last_kg_processed_at = datetime.now(UTC)
                        self.db.add(doc)
                        await self.db.flush()

                    except Exception as exc:
                        logger.error("Nightly consolidation DB storage failed for doc %s: %s", doc.id, exc)
                        consolidated["errors"].append({
                            "document_id": str(doc.id),
                            "error": f"Storage failed: {exc}",
                            "error_type": type(exc).__name__
                        })

        elapsed = (datetime.now(UTC) - start).total_seconds()
        consolidated["elapsed_seconds"] = round(elapsed, 3)
        logger.info(
            "Nightly consolidation for org %s complete: %d docs processed (%.2fs)",
            org_id,
            consolidated["documents_processed"],
            elapsed,
        )
        return consolidated

    async def _build_name_map(
        self, extraction_result: ExtractionResult, org_id: UUID
    ) -> dict[str, UUID]:
        """Build a mapping from entity names (as extracted) to canonical UUIDs.

        After all entities in the extraction have been resolved and persisted,
        this method looks up the canonical UUID for each unique entity name
        by querying the DB via normalized name.  Newly created entities are
        already flushed to the DB and visible to this query.

        This is the key method for relationship creation: each
        ``ExtractedRelationship`` refers to entities by name, and this map
        resolves those names to concrete ``UUID`` values.

        Args:
            extraction_result: The full extraction result whose entities have
                already been resolved and persisted.
            org_id: Organization scope for lookups.

        Returns:
            Mapping of entity name → canonical ``UUID``.  Names that cannot
            be resolved are **not** present in the dictionary.
        """
        name_map: dict[str, UUID] = {}
        seen: set[str] = set()

        for entity in extraction_result.entities:
            if entity.name in seen:
                continue
            seen.add(entity.name)

            entity_id: UUID | None = await self._get_entity_id_for_name(entity.name, org_id)
            if entity_id is not None:
                name_map[entity.name] = entity_id

        return name_map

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

        - **create_new** → create a new entity
        - **merge** → update the existing canonical entity (append source
          docs, optionally boost confidence)
        - **alias** → register an alias pointing at the canonical entity
        """
        from app.db.models.entity import GraphEntity

        resolvable: ResolvableEntity = _ResolvableWrapper(entity)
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
                    f"Resolution returned action=merge but canonical_id is None for {entity.name!r}"
                )
            canonical = await self.db.get(GraphEntity, resolution.canonical_id)
            if canonical is None:
                raise ValueError(
                    f"Canonical entity {resolution.canonical_id} not found for merge of {entity.name!r}"
                )

            # Check if SCD-2 versioning should be triggered (description or properties updated)
            import json
            desc_changed = False
            if entity.description and entity.description != canonical.description:
                desc_changed = True

            props_changed = False
            try:
                canonical_props = canonical.properties
                if isinstance(canonical_props, str):
                    canonical_props = json.loads(canonical_props)
                else:
                    canonical_props = canonical_props or {}
            except Exception:
                canonical_props = {}

            for k, v in entity.properties.items():
                if canonical_props.get(k) != v:
                    props_changed = True
                    break

            if desc_changed or props_changed:
                logger.info(
                    "Triggering SCD-2 version update for entity %s (%s) due to content change",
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
            # Also register the extracted name as an alias when it differs
            # from the canonical name (case-insensitive comparison).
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

        elif resolution.action == "alias":
            if resolution.canonical_id is None:
                raise ValueError(
                    f"Resolution returned action=alias but canonical_id is None for {entity.name!r}"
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

    async def _get_entity_id_for_name(self, name: str, org_id: UUID) -> UUID | None:
        """Look up a canonical entity UUID by name (post-resolution).

        Used during relationship creation to map extracted entity names to
        concrete IDs.  Queries by normalized name — entities must have
        already been flushed to the DB.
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
        """Fetch all source quotes from relationships for this entity and synthesize a description."""
        from sqlalchemy import select
        from app.db.models.relationship import GraphRelationship
        from app.db.models.entity import GraphEntity
        import json

        entity = await self.db.get(GraphEntity, entity_id)
        if not entity:
            return

        stmt = select(GraphRelationship).where(
            GraphRelationship.organization_id == org_id,
            (GraphRelationship.source_entity_id == entity_id) | (GraphRelationship.target_entity_id == entity_id),
            GraphRelationship.is_current == True
        )
        res = await self.db.execute(stmt)
        rels = res.scalars().all()

        quotes = []
        for rel in rels:
            try:
                props = rel.properties
                if isinstance(props, str):
                    props = json.loads(props)
                quote = props.get("source_quote")
                if quote:
                    quotes.append(quote)
            except Exception:
                pass

        if not quotes:
            return

        prompt = (
            f"Write a comprehensive, professional description for the entity named '{entity.name}' "
            f"({entity.entity_type}) based on the following context quotes extracted from source documents:\n\n"
            + "\n".join(f"- {q}" for q in set(quotes)) + "\n\n"
            "Keep the description factual, concise, and focused on the entity's role/meaning in the organization. "
            "Write only the description text without any prefixes or wrappers."
        )

        try:
            description = await llm.invoke(prompt)
            if description and len(description.strip()) > 5:
                entity.description = description.strip()
                self.db.add(entity)
                await self.db.flush()
                logger.info(
                    "Synthesized description for entity %s (%s): %s",
                    entity.name,
                    entity_id,
                    entity.description[:50]
                )
        except Exception as e:
            logger.warning("Failed to synthesize description for entity %s: %s", entity.name, e)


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
