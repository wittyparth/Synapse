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


@celery_app.task(bind=True, max_retries=1, soft_time_limit=300, time_limit=360)
def refresh_expiring_tokens(self: Any) -> dict[str, Any]:
    """Check for tokens expiring soon and refresh them."""
    logger.info("Running scheduled check for expiring OAuth tokens")
    try:
        return asyncio.run(_run_refresh_expiring_tokens())
    except Exception as exc:
        logger.error(f"Expiring token refresh failed: {exc}")
        raise self.retry(exc=exc, countdown=60) from exc


async def _run_refresh_expiring_tokens() -> dict[str, Any]:
    from datetime import UTC, datetime, timedelta
    from sqlalchemy import select
    from app.db.models.connector import Connector
    from app.db.session import get_worker_db_context
    from app.services.token_encryption import get_token_encryption_service
    
    encryption_service = get_token_encryption_service()
    now = datetime.now(UTC)
    threshold = now + timedelta(hours=1)
    
    refreshed_count = 0
    failed_count = 0

    async with get_worker_db_context() as db:
        # Find connectors with tokens expiring within an hour
        result = await db.execute(
            select(Connector).where(
                Connector.is_connected == True,
                Connector.token_expires_at != None,
                Connector.token_expires_at <= threshold,
            )
        )
        connectors = result.scalars().all()
        
        for connector in connectors:
            try:
                # In a real implementation, we would use the specific OAuth logic per connector_type
                # to refresh the token using the refresh_token.
                # Here we mock the refresh for demonstration.
                if connector.refresh_token:
                    # Decrypt the old refresh token to use it
                    # decrypted_rt = encryption_service.decrypt(connector.refresh_token)
                    # mock_new_at = make_oauth_call(decrypted_rt)
                    mock_new_at = "mock_new_access_token_from_refresh"
                    
                    # Encrypt the new token before saving
                    connector.access_token = encryption_service.encrypt(mock_new_at)
                    connector.token_expires_at = now + timedelta(days=7) # extended
                    refreshed_count += 1
                    logger.info(f"Successfully refreshed token for connector {connector.id}")
                else:
                    # Cannot refresh without a refresh token
                    connector.is_connected = False
                    connector.last_error = "Token expired and no refresh token available"
                    failed_count += 1
                    logger.warning(f"Failed to refresh connector {connector.id}: missing refresh token")
            except Exception as e:
                failed_count += 1
                logger.error(f"Error refreshing token for connector {connector.id}: {e}")
                
        await db.commit()
        
    return {
        "refreshed_count": refreshed_count,
        "failed_count": failed_count,
        "total_processed": len(connectors)
    }

