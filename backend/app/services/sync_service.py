"""Sync orchestration service — full and incremental sync dispatch."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from uuid import UUID

import logfire
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.connector import Connector
from app.services.connector_service import ConnectorService
from app.services.connectors.base import SyncResult
from app.services.document_service import DocumentService

logger = logging.getLogger(__name__)


class SyncService:
    """Orchestrates connector sync operations — dispatch, track, retry."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.connector_service = ConnectorService(db)
        self.document_service = DocumentService(db)

    async def run_sync(
        self,
        connector_id: UUID,
        organization_id: UUID,
        sync_mode: str = "incremental",
    ) -> SyncResult:
        """Execute a full or incremental sync for a connector."""
        connector = await self.connector_service.get_connector(connector_id, organization_id)
        run = await self.connector_service.start_sync(connector_id, organization_id, sync_mode)

        with logfire.span(
            "SyncService.run_sync",
            connector_type=connector.connector_type if connector else "unknown",
            sync_mode=sync_mode,
            organization_id=str(organization_id),
        ):
            try:
                # Mark run as running
                await self._update_run_status(run.id, "running")

                impl = await self.connector_service._get_connector_instance(connector)

                if not connector.access_token:
                    raise ValueError("Connector has no access token")

                if sync_mode == "full":
                    result = await impl.full_sync(connector.access_token)
                else:
                    watermark = (
                        connector.last_sync_at.isoformat() if connector.last_sync_at else None
                    )
                    result = await impl.incremental_sync(connector.access_token, watermark)

                # Update connector metadata
                connector.last_sync_at = datetime.now(UTC)
                connector.last_sync_status = self._determine_sync_status(result)

                if result.items_failed > 0 and result.items_processed > 0:
                    connector.last_sync_status = "partial"

                await self.connector_service.complete_sync(
                    run_id=run.id,
                    status=connector.last_sync_status,
                    items_found=result.items_found,
                    items_processed=result.items_processed,
                    items_failed=result.items_failed,
                    details={"errors": result.errors} if result.errors else None,
                )

                if result.documents:
                    for doc in result.documents:
                        await self.document_service.create_document(
                            organization_id=organization_id,
                            source_type=connector.connector_type,
                            connector_id=connector_id,
                            doc=doc,
                        )

                await self.db.flush()
                logfire.info(
                    "Sync completed",
                    items_processed=result.items_processed,
                    items_failed=result.items_failed,
                )
                return result

            except Exception as exc:
                logfire.error("Sync failed", error=str(exc))
                await self.connector_service.complete_sync(
                    run_id=run.id,
                    status="failed",
                    error_summary=str(exc),
                )
                connector.last_sync_status = "failed"
                connector.last_error = str(exc)
                await self.db.flush()
                raise

    async def _update_run_status(self, run_id: UUID, status: str) -> None:
        """Update the status of a sync run."""
        from sqlalchemy import update

        from app.db.models.connector import ConnectorRun

        await self.db.execute(
            update(ConnectorRun).where(ConnectorRun.id == run_id).values(status=status)
        )

    def _determine_sync_status(self, result: SyncResult) -> str:
        """Determine the overall sync status from results."""
        if (result.items_failed == 0 and result.items_processed > 0) or (
            result.items_processed == 0 and result.items_failed == 0
        ):
            return "completed"
        elif result.items_failed > 0 and result.items_processed > 0:
            return "partial"
        elif result.items_failed > 0 and result.items_processed == 0:
            return "failed"
        return "completed"

    async def list_pending_connectors(self, organization_id: UUID) -> list[Connector]:
        """List connected connectors ready for sync."""
        result = await self.db.execute(
            select(Connector).where(
                Connector.organization_id == organization_id,
                Connector.is_connected == True,  # noqa: E712
            )
        )
        return list(result.scalars().all())
