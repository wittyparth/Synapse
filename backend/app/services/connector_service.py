"""Connector lifecycle management service."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.db.models.connector import Connector, ConnectorRun, ConnectorType
from app.db.models.organization import Organization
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
            select(Connector).where(
                Connector.organization_id == organization_id
            ).order_by(Connector.connector_type)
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
        connector = Connector(
            organization_id=organization_id,
            connector_type=connector_type,
            display_name=display_name or connector_type,
            config=config or {},
            is_connected=False,
        )
        self.db.add(connector)
        await self.db.flush()
        await self.db.refresh(connector)
        return connector

    async def save_token(
        self,
        connector_id: UUID,
        access_token: str,
        refresh_token: str | None = None,
        expires_at: datetime | None = None,
    ) -> None:
        """Save OAuth tokens after successful auth."""
        await self.db.execute(
            update(Connector)
            .where(Connector.id == connector_id)
            .values(
                access_token=access_token,
                refresh_token=refresh_token,
                token_expires_at=expires_at,
                is_connected=True,
            )
        )
        await self.db.flush()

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

        run = ConnectorRun(
            connector_id=connector_id,
            organization_id=organization_id,
            sync_mode=sync_mode,
            status="pending",
        )
        self.db.add(run)
        await self.db.flush()
        await self.db.refresh(run)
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
        await self.db.execute(
            update(ConnectorRun)
            .where(ConnectorRun.id == run_id)
            .values(
                status=status,
                items_found=items_found,
                items_processed=items_processed,
                items_failed=items_failed,
                completed_at=datetime.now(timezone.utc),
                error_summary=error_summary,
                details=details,
            )
        )
        await self.db.flush()

    async def get_sync_runs(
        self,
        connector_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> list[ConnectorRun]:
        """Get sync runs for a connector."""
        result = await self.db.execute(
            select(ConnectorRun)
            .where(ConnectorRun.connector_id == connector_id)
            .order_by(ConnectorRun.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())

    async def _get_connector_instance(self, connector: Connector) -> BaseConnector:
        """Get the connector implementation instance for this connector."""
        from app.services.connectors.notion import NotionConnector
        from app.services.connectors.slack import SlackConnector
        from app.services.connectors.github import GitHubConnector
        from app.services.connectors.confluence import ConfluenceConnector
        from app.services.connectors.google_drive import GoogleDriveConnector
        from app.services.connectors.jira import JiraConnector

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
