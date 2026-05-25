"""Connector repository (PostgreSQL async)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.connector import Connector, ConnectorRun
from app.schemas.connector import ConnectorUpdate

# --- Connector ---


async def get_by_id(db: AsyncSession, connector_id: UUID) -> Connector | None:
    """Get connector by ID."""
    return await db.get(Connector, connector_id)


async def get_by_organization(
    db: AsyncSession,
    *,
    organization_id: UUID,
    connector_type: str | None = None,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[Connector], int]:
    """Get connectors for an organization with optional type filter and pagination."""
    query = select(Connector).where(Connector.organization_id == organization_id)
    if connector_type:
        query = query.where(Connector.connector_type == connector_type)
    query = query.order_by(Connector.created_at.desc())

    count_query = select(func.count()).select_from(query.subquery())
    total = await db.scalar(count_query) or 0

    query = query.offset(skip).limit(limit)
    result = await db.execute(query)
    return list(await result.scalars().all()), total


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    connector_type: str,
    display_name: str | None = None,
    config: dict[str, Any] | None = None,
) -> Connector:
    """Create a new connector."""
    connector = Connector(
        organization_id=organization_id,
        connector_type=connector_type,
        display_name=display_name,
        config=config or {},
    )
    db.add(connector)
    await db.flush()
    await db.refresh(connector)
    return connector


async def update(
    db: AsyncSession,
    connector: Connector,
    data: ConnectorUpdate,
) -> Connector:
    """Update a connector."""
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(connector, field, value)
    db.add(connector)
    await db.flush()
    await db.refresh(connector)
    return connector


async def delete(db: AsyncSession, connector: Connector) -> None:
    """Delete a connector."""
    await db.delete(connector)
    await db.flush()


async def save_tokens(
    db: AsyncSession,
    connector: Connector,
    *,
    access_token: str,
    refresh_token: str | None = None,
    expires_at: datetime | None = None,
) -> Connector:
    """Save OAuth tokens for a connector."""
    connector.access_token = access_token
    connector.refresh_token = refresh_token
    connector.token_expires_at = expires_at
    db.add(connector)
    await db.flush()
    await db.refresh(connector)
    return connector


async def update_sync_state(
    db: AsyncSession,
    connector: Connector,
    *,
    last_sync_at: datetime,
    last_sync_status: str,
    last_error: str | None = None,
) -> Connector:
    """Update sync state for a connector."""
    connector.last_sync_at = last_sync_at
    connector.last_sync_status = last_sync_status
    connector.last_error = last_error
    db.add(connector)
    await db.flush()
    await db.refresh(connector)
    return connector


# --- ConnectorRun ---


async def get_run_by_id(db: AsyncSession, run_id: UUID) -> ConnectorRun | None:
    """Get connector run by ID."""
    return await db.get(ConnectorRun, run_id)


async def get_runs(
    db: AsyncSession,
    *,
    connector_id: UUID | None = None,
    organization_id: UUID | None = None,
    skip: int = 0,
    limit: int = 20,
) -> tuple[list[ConnectorRun], int]:
    """Get connector runs with optional filters and pagination."""
    query = select(ConnectorRun)
    if connector_id:
        query = query.where(ConnectorRun.connector_id == connector_id)
    if organization_id:
        query = query.where(ConnectorRun.organization_id == organization_id)
    query = query.order_by(ConnectorRun.created_at.desc())

    count_query = select(func.count()).select_from(query.subquery())
    total = await db.scalar(count_query) or 0

    query = query.offset(skip).limit(limit)
    result = await db.execute(query)
    return list(await result.scalars().all()), total


async def create_run(
    db: AsyncSession,
    *,
    connector_id: UUID,
    organization_id: UUID,
    sync_mode: str,
) -> ConnectorRun:
    """Create a new connector run."""
    run = ConnectorRun(
        connector_id=connector_id,
        organization_id=organization_id,
        sync_mode=sync_mode,
        status="pending",
    )
    db.add(run)
    await db.flush()
    await db.refresh(run)
    return run


async def update_run(
    db: AsyncSession,
    run: ConnectorRun,
    *,
    status: str | None = None,
    items_found: int | None = None,
    items_processed: int | None = None,
    items_failed: int | None = None,
    error_summary: str | None = None,
    details: dict[str, Any] | None = None,
    completed_at: datetime | None = None,
) -> ConnectorRun:
    """Update a connector run."""
    if status is not None:
        run.status = status
    if items_found is not None:
        run.items_found = items_found
    if items_processed is not None:
        run.items_processed = items_processed
    if items_failed is not None:
        run.items_failed = items_failed
    if error_summary is not None:
        run.error_summary = error_summary
    if details is not None:
        run.details = details
    if completed_at is not None:
        run.completed_at = completed_at
    db.add(run)
    await db.flush()
    await db.refresh(run)
    return run
