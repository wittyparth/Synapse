"""Connector sync tasks — background sync and webhook processing."""

import asyncio
import json
import logging
from typing import Any
from uuid import UUID

from celery import group, signature

from app.worker.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(bind=True, max_retries=2, soft_time_limit=600, time_limit=720)
def sync_connector_task(
    self: Any,
    connector_id: str,
    organization_id: str,
    sync_mode: str = "incremental",
) -> dict[str, Any]:
    """Run a sync for a specific connector."""
    logger.info(f"Starting connector sync: {connector_id} (mode={sync_mode})")
    try:
        return asyncio.run(_run_connector_sync(connector_id, organization_id, sync_mode))
    except Exception as exc:
        logger.error(f"Connector sync failed: {exc}")
        raise self.retry(exc=exc, countdown=60) from exc


@celery_app.task(bind=True, max_retries=1, soft_time_limit=900, time_limit=1080)
def sync_all_connectors_task(
    self: Any,
    organization_id: str,
) -> list[dict[str, Any]]:
    """Sync all connected connectors for an organization."""
    logger.info(f"Starting sync for all connectors in org: {organization_id}")
    try:
        return asyncio.run(_run_sync_all_connectors(organization_id))
    except Exception as exc:
        logger.error(f"Sync all connectors failed: {exc}")
        raise self.retry(exc=exc, countdown=60) from exc


@celery_app.task(bind=True, max_retries=2, soft_time_limit=300, time_limit=360)
def process_connector_webhook_task(
    self: Any,
    connector_type: str,
    payload: str,
    headers: str,
) -> dict[str, Any]:
    """Process an incoming connector webhook."""
    logger.info(f"Processing webhook for connector type: {connector_type}")
    try:
        return asyncio.run(_run_process_webhook(connector_type, payload, headers))
    except Exception as exc:
        logger.error(f"Webhook processing failed: {exc}")
        raise self.retry(exc=exc, countdown=30) from exc


async def _run_connector_sync(
    connector_id: str,
    organization_id: str,
    sync_mode: str,
) -> dict[str, Any]:
    """Core sync logic for a single connector."""
    from app.db.session import get_worker_db_context
    from app.services.sync_service import SyncService

    async with get_worker_db_context() as db:
        sync_service = SyncService(db)
        result = await sync_service.run_sync(
            connector_id=UUID(connector_id),
            organization_id=UUID(organization_id),
            sync_mode=sync_mode,
        )

    return {
        "status": "completed" if result.items_failed == 0 else "partial",
        "items_found": result.items_found,
        "items_processed": result.items_processed,
        "items_failed": result.items_failed,
        "errors": result.errors or [],
    }


async def _run_sync_all_connectors(
    organization_id: str,
) -> list[dict[str, Any]]:
    """Sync all connected connectors and collect results."""
    from app.db.session import get_worker_db_context
    from app.services.sync_service import SyncService

    async with get_worker_db_context() as db:
        sync_service = SyncService(db)
        connectors = await sync_service.list_pending_connectors(
            organization_id=UUID(organization_id)
        )

    if not connectors:
        logger.info(f"No connected connectors found for org: {organization_id}")
        return []

    # Trigger subtasks for each connector and collect results
    jobs = group(
        signature(
            "app.worker.tasks.connector_tasks.sync_connector_task",
            args=(str(conn.id), organization_id, "incremental"),
        )
        for conn in connectors
    )
    result = jobs.apply_async()
    return result.get(timeout=300)


async def _run_process_webhook(
    connector_type: str,
    payload: str,
    headers: str,
) -> dict[str, Any]:
    """Process a webhook by finding the connector and delegating to it."""
    from sqlalchemy import select

    from app.db.models.connector import Connector
    from app.db.session import get_worker_db_context
    from app.services.connector_service import ConnectorService

    payload_dict = json.loads(payload)
    headers_dict = json.loads(headers)

    async with get_worker_db_context() as db:
        result = await db.execute(select(Connector))
        connectors = [
            c
            for c in result.scalars().all()
            if c.connector_type == connector_type and c.is_connected
        ]

        if not connectors:
            logger.warning(f"No connected connectors found for type: {connector_type}")
            return {
                "status": "error",
                "message": f"No connected connectors found for type: {connector_type}",
            }

        connector_service = ConnectorService(db)

        for connector in connectors:
            try:
                impl = await connector_service._get_connector_instance(connector)
                sync_result = await impl.process_webhook(payload_dict, headers_dict)
                return {
                    "status": "completed" if sync_result.items_failed == 0 else "partial",
                    "items_found": sync_result.items_found,
                    "items_processed": sync_result.items_processed,
                    "items_failed": sync_result.items_failed,
                    "errors": sync_result.errors or [],
                }
            except Exception as e:
                logger.warning(f"Webhook processing failed for connector {connector.id}: {e}")
                continue

    return {
        "status": "error",
        "message": "Webhook processing failed for all matching connectors",
    }
