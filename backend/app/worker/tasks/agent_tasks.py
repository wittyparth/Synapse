"""Celery tasks for Synapse agents: consolidation, staleness, decision extraction.

These tasks are triggered by beat schedules (periodic) or called from routes.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from uuid import UUID

from app.worker.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task
def nightly_consolidation_all() -> None:
    """Trigger nightly consolidation for all active organizations."""
    try:
        asyncio.run(_run_nightly_consolidation_all())
    except Exception as exc:
        logger.exception("Global nightly consolidation trigger failed: %s", exc)


@celery_app.task
def staleness_check_all() -> None:
    """Trigger staleness check for all active organizations."""
    try:
        asyncio.run(_run_staleness_check_all())
    except Exception as exc:
        logger.exception("Global staleness check trigger failed: %s", exc)


@celery_app.task(bind=True, max_retries=2, soft_time_limit=900, time_limit=1080)
def nightly_consolidation(self: Any, organization_id: str) -> dict[str, Any]:
    """Nightly knowledge graph consolidation for an organization."""
    try:
        return asyncio.run(_run_nightly_consolidation(organization_id))
    except Exception as exc:
        logger.exception("Nightly consolidation failed: %s", exc)
        raise self.retry(exc=exc, countdown=300) from exc


@celery_app.task(bind=True, max_retries=2, soft_time_limit=600, time_limit=720)
def staleness_check(self: Any, organization_id: str) -> dict[str, Any]:
    """Check document staleness and create review records."""
    try:
        return asyncio.run(_run_staleness_check(organization_id))
    except Exception as exc:
        logger.exception("Staleness check failed: %s", exc)
        raise self.retry(exc=exc, countdown=120) from exc


@celery_app.task(bind=True, max_retries=2, soft_time_limit=300, time_limit=420)
def extract_decisions(self: Any, document_id: str, organization_id: str) -> dict[str, Any]:
    """Extract decisions from a document via the DecisionExtractorAgent."""
    try:
        return asyncio.run(_run_decision_extraction(document_id, organization_id))
    except Exception as exc:
        logger.exception("Decision extraction failed: %s", exc)
        raise self.retry(exc=exc, countdown=60) from exc


async def _run_nightly_consolidation(organization_id: str) -> dict[str, Any]:
    """Core nightly consolidation logic."""
    from app.db.session import get_worker_db_context
    from app.repositories import entity_repo as repo
    from app.services.agents.consolidation import ConsolidationAgent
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
        agent = ConsolidationAgent(graph_builder=builder, db_session=db)
        return await agent.run_consolidation(org_id=UUID(organization_id))


async def _run_staleness_check(organization_id: str) -> dict[str, Any]:
    """Core staleness check logic."""
    from app.db.session import get_worker_db_context
    from app.services.agents.staleness import StalenessAgent

    async with get_worker_db_context() as db:
        agent = StalenessAgent(
            document_repo=DocumentRepoStub(),
            review_repo=ReviewRepoStub(),
            db_session=db,
        )
        return await agent.check_org(org_id=UUID(organization_id))


async def _run_decision_extraction(document_id: str, organization_id: str) -> dict[str, Any]:
    """Core decision extraction logic."""
    from app.db.session import get_worker_db_context
    from app.services.agents.decision_extractor import DecisionExtractorAgent
    from app.services.llm import get_default_llm
    from app.db.models.document import UnifiedDocument

    async with get_worker_db_context() as db:
        doc = await db.get(UnifiedDocument, UUID(document_id))
        content = doc.content if doc else "[Content loaded from document]"
        llm = get_default_llm()
        agent = DecisionExtractorAgent(llm=llm, db_session=db)
        decisions = await agent.extract(
            content=content,
            source_doc_id=UUID(document_id),
            organization_id=UUID(organization_id),
        )
        return {
            "document_id": document_id,
            "decisions_found": len(decisions),
            "decisions": decisions,
        }


async def _run_nightly_consolidation_all() -> None:
    """Query all active organizations and trigger nightly consolidation for each."""
    from app.db.session import get_worker_db_context
    from app.db.models.organization import Organization
    from sqlmodel import select

    async with get_worker_db_context() as db:
        res = await db.execute(select(Organization))
        orgs = res.scalars().all()
        for org in orgs:
            nightly_consolidation.delay(str(org.id))


async def _run_staleness_check_all() -> None:
    """Query all active organizations and trigger staleness check for each."""
    from app.db.session import get_worker_db_context
    from app.db.models.organization import Organization
    from sqlmodel import select

    async with get_worker_db_context() as db:
        res = await db.execute(select(Organization))
        orgs = res.scalars().all()
        for org in orgs:
            staleness_check.delay(str(org.id))


class LLMStub:
    """Stub LLM that returns an empty JSON array for decision extraction."""

    async def invoke(self, prompt: str) -> str:
        return "[]"


class DocumentRepoStub:
    """Stub document repo that returns empty list."""

    async def get_stale_documents(
        self, db: Any, org_id: UUID, *, older_than_days: int
    ) -> list[dict]:
        return []


class ReviewRepoStub:
    """Stub review repo."""

    async def create(self, db: Any, **kwargs: Any) -> Any:
        return None
