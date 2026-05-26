"""Knowledge graph Celery tasks."""

import asyncio
import logging
from typing import Any
from uuid import UUID

from app.worker.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(bind=True, max_retries=3, soft_time_limit=600, time_limit=720)
def extract_entities_from_document(
    self: Any,
    document_id: str,
    organization_id: str,
) -> dict[str, Any]:
    """Extract entities and relationships from a document."""
    try:
        return asyncio.run(_run_extract(document_id, organization_id))
    except Exception as exc:
        logger.exception("Failed to extract entities: %s", exc)
        raise self.retry(exc=exc, countdown=60) from exc


@celery_app.task(bind=True, max_retries=2, soft_time_limit=900, time_limit=1080)
def nightly_kg_consolidation(self: Any, organization_id: str) -> dict[str, Any]:
    """Nightly knowledge graph consolidation for an organization."""
    try:
        return asyncio.run(_run_consolidation(organization_id))
    except Exception as exc:
        logger.exception("Nightly KG consolidation failed: %s", exc)
        raise self.retry(exc=exc, countdown=300) from exc


async def _run_extract(document_id: str, organization_id: str) -> dict[str, Any]:
    """Core extraction logic."""
    from app.db.session import get_worker_db_context
    from app.repositories import entity_repo as repo
    from app.services.knowledge_graph.builder import GraphBuilder
    from app.services.knowledge_graph.extractor import EntityExtractor
    from app.services.knowledge_graph.resolver import EntityResolver

    async with get_worker_db_context() as db:
        extractor = EntityExtractor()
        resolver = EntityResolver(entity_repo=repo)
        builder = GraphBuilder(
            extractor=extractor,
            resolver=resolver,
            entity_repo=repo,
            db=db,
        )
        result = await builder.build_from_document(
            document_id=UUID(document_id),
            org_id=UUID(organization_id),
        )
    return result


@celery_app.task(bind=True, max_retries=3, soft_time_limit=600, time_limit=720)
def process_document_kg(
    self: Any,
    document_id: str,
    org_id: str,
) -> dict[str, Any]:
    """Build KG for a single document via celery."""
    try:
        return asyncio.run(_run_process_document_kg(document_id, org_id))
    except Exception as exc:
        logger.exception("Failed to build KG for document: %s", exc)
        raise self.retry(exc=exc, countdown=60) from exc


async def _run_process_document_kg(document_id: str, org_id: str) -> dict[str, Any]:
    from app.db.session import get_worker_db_context
    from app.repositories import entity_repo as repo
    from app.services.knowledge_graph.builder import GraphBuilder
    from app.services.knowledge_graph.extractor import EntityExtractor
    from app.services.knowledge_graph.resolver import EntityResolver
    from app.db.models.document import UnifiedDocument
    from datetime import datetime, UTC

    async with get_worker_db_context() as db:
        extractor = EntityExtractor()
        resolver = EntityResolver.with_sentence_transformers(repo=repo)
        builder = GraphBuilder(
            extractor=extractor,
            resolver=resolver,
            entity_repo=repo,
            db=db,
        )
        result = await builder.build_from_document(
            document_id=UUID(document_id),
            org_id=UUID(org_id),
        )
        doc = await db.get(UnifiedDocument, UUID(document_id))
        if doc:
            doc.last_kg_processed_at = datetime.now(UTC)
            db.add(doc)
            await db.flush()
    return result


async def _run_consolidation(organization_id: str) -> dict[str, Any]:
    """Core consolidation logic."""
    from app.db.session import get_worker_db_context
    from app.repositories import entity_repo as repo
    from app.services.knowledge_graph.builder import GraphBuilder
    from app.services.knowledge_graph.extractor import EntityExtractor
    from app.services.knowledge_graph.resolver import EntityResolver

    async with get_worker_db_context() as db:
        extractor = EntityExtractor()
        resolver = EntityResolver.with_sentence_transformers(repo=repo)
        builder = GraphBuilder(
            extractor=extractor,
            resolver=resolver,
            entity_repo=repo,
            db=db,
        )
        result = await builder.nightly_consolidation(
            org_id=UUID(organization_id),
        )
    return result
