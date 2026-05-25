"""Connector lifecycle management service."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.db.models.connector import Connector, ConnectorRun
from app.repositories import connector_repo
from app.schemas.connector import ConnectorUpdate
from app.services.connectors.base import BaseConnector


class ConnectorService:
    """Manages connector lifecycle: connect, disconnect, sync, reauth."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_connector(self, connector_id: UUID, organization_id: UUID) -> Connector:
        """Get a connector by ID, scoped to organization."""
        result = await self.db.execute(
            select(Connector).where(
                Connector.id == connector_id,
                Connector.organization_id == organization_id,
            )
        )
        connector = result.scalar_one_or_none()
        if not connector:
            raise NotFoundError(
                message="Connector not found",
                details={"connector_id": str(connector_id)},
            )
        return connector

    async def list_connectors(self, organization_id: UUID) -> list[Connector]:
        """List all connectors for an organization."""
        result = await self.db.execute(
            select(Connector)
            .where(Connector.organization_id == organization_id)
            .order_by(Connector.connector_type)
        )
        return list(result.scalars().all())

    async def initialize_connector(
        self,
        organization_id: UUID,
        connector_type: str,
        display_name: str | None = None,
        config: dict[str, Any] | None = None,
    ) -> Connector:
        """Create a new connector entry (OAuth not yet connected)."""
        connector = await connector_repo.create(
            self.db,
            organization_id=organization_id,
            connector_type=connector_type,
            display_name=display_name or connector_type,
            config=config or {},
        )
        connector.is_connected = False
        return connector

    async def save_token(
        self,
        connector_id: UUID,
        access_token: str,
        refresh_token: str | None = None,
        expires_at: datetime | None = None,
    ) -> None:
        """Save OAuth tokens after successful auth."""
        connector = await self.db.get(Connector, connector_id)
        if not connector:
            raise NotFoundError(
                message="Connector not found",
                details={"connector_id": str(connector_id)},
            )
        await connector_repo.save_tokens(
            self.db,
            connector,
            access_token=access_token,
            refresh_token=refresh_token,
            expires_at=expires_at,
        )
        connector.is_connected = True

    async def update_config(
        self,
        connector_id: UUID,
        organization_id: UUID,
        data: ConnectorUpdate,
    ) -> Connector:
        """Update a connector's configuration."""
        connector = await self.get_connector(connector_id, organization_id)
        return await connector_repo.update(self.db, connector, data)

    async def delete_connector(self, connector_id: UUID, organization_id: UUID) -> None:
        """Delete a connector."""
        connector = await self.get_connector(connector_id, organization_id)
        await connector_repo.delete(self.db, connector)

    async def disconnect(self, connector_id: UUID, organization_id: UUID) -> None:
        """Disconnect a connector and clear credentials."""
        connector = await self.get_connector(connector_id, organization_id)
        connector.access_token = None
        connector.refresh_token = None
        connector.token_expires_at = None
        connector.is_connected = False
        await self.db.flush()

    async def start_sync(
        self,
        connector_id: UUID,
        organization_id: UUID,
        sync_mode: str = "incremental",
    ) -> ConnectorRun:
        """Create and start a connector sync run."""
        connector = await self.get_connector(connector_id, organization_id)
        if not connector.is_connected:
            raise ValidationError(
                message="Connector is not connected",
                details={"connector_id": str(connector_id)},
            )

        run = await connector_repo.create_run(
            self.db,
            connector_id=connector_id,
            organization_id=organization_id,
            sync_mode=sync_mode,
        )
        return run

    async def complete_sync(
        self,
        run_id: UUID,
        status: str,
        items_found: int = 0,
        items_processed: int = 0,
        items_failed: int = 0,
        error_summary: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        """Mark a sync run as completed."""
        run = await self.db.get(ConnectorRun, run_id)
        if not run:
            raise NotFoundError(
                message="Sync run not found",
                details={"run_id": str(run_id)},
            )
        await connector_repo.update_run(
            self.db,
            run,
            status=status,
            items_found=items_found,
            items_processed=items_processed,
            items_failed=items_failed,
            error_summary=error_summary,
            details=details,
            completed_at=datetime.now(UTC),
        )

    async def get_sync_runs(
        self,
        connector_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> list[ConnectorRun]:
        """Get sync runs for a connector."""
        runs, _ = await connector_repo.get_runs(
            self.db,
            connector_id=connector_id,
            skip=offset,
            limit=limit,
        )
        return runs

    async def _get_connector_instance(self, connector: Connector) -> BaseConnector:
        """Get the connector implementation instance for this connector."""
        from app.services.connectors.confluence import ConfluenceConnector
        from app.services.connectors.github import GitHubConnector
        from app.services.connectors.google_drive import GoogleDriveConnector
        from app.services.connectors.jira import JiraConnector
        from app.services.connectors.notion import NotionConnector
        from app.services.connectors.slack import SlackConnector

        registry: dict[str, type[BaseConnector]] = {
            "notion": NotionConnector,
            "slack": SlackConnector,
            "github": GitHubConnector,
            "confluence": ConfluenceConnector,
            "google_drive": GoogleDriveConnector,
            "jira": JiraConnector,
        }

        impl_class = registry.get(connector.connector_type)
        if not impl_class:
            raise ValidationError(
                message=f"Unknown connector type: {connector.connector_type}",
            )

        return impl_class(
            connector_id=connector.id,
            organization_id=connector.organization_id,
            config=connector.config,
        )
