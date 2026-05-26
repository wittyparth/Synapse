"""Connector management routes."""

import secrets
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Body, Query, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DBSession, OrgID
from app.core.exceptions import AuthorizationError, ValidationError
from app.schemas.connector import (
    ConnectorRead,
    ConnectorRunRead,
    ConnectorType,
    ConnectorUpdate,
    SyncMode,
    SyncStatus,
)
from app.services.connector_service import ConnectorService

router = APIRouter()


async def _validate_org_access(db: DBSession, user: CurrentUser, organization_id: UUID) -> None:
    """Ensure the current user belongs to the target organization."""
    from app.db.models.organization import OrganizationMember

    result = await db.execute(
        select(OrganizationMember).where(
            OrganizationMember.user_id == user.id,
            OrganizationMember.organization_id == organization_id,
        )
    )
    if result.scalar_one_or_none() is None:
        raise AuthorizationError(
            message="User does not belong to this organization",
        )


@router.post("", response_model=ConnectorRead, status_code=status.HTTP_201_CREATED)
async def create_connector(
    db: DBSession,
    user: CurrentUser,
    connector_type: ConnectorType = Body(...),
    display_name: str | None = Body(None),
    config: dict[str, Any] | None = Body(None),
    organization_id: OrgID = None,
) -> Any:
    """Initialize a new connector."""
    await _validate_org_access(db, user, organization_id)
    service = ConnectorService(db)
    connector = await service.initialize_connector(
        organization_id=organization_id,
        connector_type=connector_type.value,
        display_name=display_name,
        config=config,
    )
    return ConnectorRead(
        id=connector.id,
        organization_id=connector.organization_id,
        connector_type=ConnectorType(connector.connector_type),
        display_name=connector.display_name,
        config=connector.config,
        is_connected=connector.is_connected,
        last_sync_at=connector.last_sync_at,
        last_sync_status=connector.last_sync_status,
        last_error=connector.last_error,
        created_at=connector.created_at,
        updated_at=connector.updated_at,
    )


@router.get("", response_model=list[ConnectorRead])
async def list_connectors(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
) -> Any:
    """List all connectors for an organization."""
    await _validate_org_access(db, user, organization_id)
    service = ConnectorService(db)
    connectors = await service.list_connectors(organization_id=organization_id)
    return [
        ConnectorRead(
            id=c.id,
            organization_id=c.organization_id,
            connector_type=ConnectorType(c.connector_type),
            display_name=c.display_name,
            config=c.config,
            is_connected=c.is_connected,
            last_sync_at=c.last_sync_at,
            last_sync_status=c.last_sync_status,
            last_error=c.last_error,
            created_at=c.created_at,
            updated_at=c.updated_at,
        )
        for c in connectors
    ]


@router.get("/{connector_id}", response_model=ConnectorRead)
async def get_connector(
    connector_id: UUID,
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
) -> Any:
    """Get a connector by ID."""
    await _validate_org_access(db, user, organization_id)
    service = ConnectorService(db)
    connector = await service.get_connector(connector_id, organization_id)
    return ConnectorRead(
        id=connector.id,
        organization_id=connector.organization_id,
        connector_type=ConnectorType(connector.connector_type),
        display_name=connector.display_name,
        config=connector.config,
        is_connected=connector.is_connected,
        last_sync_at=connector.last_sync_at,
        last_sync_status=connector.last_sync_status,
        last_error=connector.last_error,
        created_at=connector.created_at,
        updated_at=connector.updated_at,
    )


@router.patch("/{connector_id}", response_model=ConnectorRead)
async def update_connector(
    connector_id: UUID,
    db: DBSession,
    user: CurrentUser,
    data: ConnectorUpdate,
    organization_id: OrgID = None,
) -> Any:
    """Update a connector's configuration or display name."""
    await _validate_org_access(db, user, organization_id)
    service = ConnectorService(db)
    connector = await service.update_config(connector_id, organization_id, data)
    return ConnectorRead(
        id=connector.id,
        organization_id=connector.organization_id,
        connector_type=ConnectorType(connector.connector_type),
        display_name=connector.display_name,
        config=connector.config,
        is_connected=connector.is_connected,
        last_sync_at=connector.last_sync_at,
        last_sync_status=connector.last_sync_status,
        last_error=connector.last_error,
        created_at=connector.created_at,
        updated_at=connector.updated_at,
    )


@router.delete("/{connector_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def delete_connector(
    connector_id: UUID,
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
) -> None:
    """Delete a connector and its associated sync runs."""
    await _validate_org_access(db, user, organization_id)
    service = ConnectorService(db)
    await service.delete_connector(connector_id, organization_id)


@router.get("/{connector_id}/auth-url")
async def get_auth_url(
    connector_id: UUID,
    db: DBSession,
    user: CurrentUser,
    redirect_uri: str = Query(...),
    organization_id: OrgID = None,
) -> Any:
    """Generate an OAuth authorization URL for the connector."""
    await _validate_org_access(db, user, organization_id)
    service = ConnectorService(db)
    connector = await service.get_connector(connector_id, organization_id)
    instance = await service._get_connector_instance(connector)
    state = secrets.token_urlsafe(16)
    auth_url = instance.get_authorization_url(redirect_uri=redirect_uri, state=state)
    return {"auth_url": auth_url}


@router.post("/{connector_id}/auth/callback", response_model=ConnectorRead)
async def auth_callback(
    connector_id: UUID,
    db: DBSession,
    user: CurrentUser,
    code: str = Body(...),
    redirect_uri: str = Body(...),
    organization_id: OrgID = None,
) -> Any:
    """Handle OAuth callback and save tokens."""
    await _validate_org_access(db, user, organization_id)
    service = ConnectorService(db)
    connector = await service.get_connector(connector_id, organization_id)
    instance = await service._get_connector_instance(connector)

    try:
        auth_result = await instance.exchange_code(code=code, redirect_uri=redirect_uri)
    except Exception as exc:
        raise ValidationError(
            message="Failed to exchange authorization code",
            details={"error": str(exc)},
        ) from exc

    await service.save_token(
        connector_id=connector_id,
        access_token=auth_result.access_token,
        refresh_token=auth_result.refresh_token,
        expires_at=auth_result.expires_at,
    )

    connector = await service.get_connector(connector_id, organization_id)
    return ConnectorRead(
        id=connector.id,
        organization_id=connector.organization_id,
        connector_type=ConnectorType(connector.connector_type),
        display_name=connector.display_name,
        config=connector.config,
        is_connected=connector.is_connected,
        last_sync_at=connector.last_sync_at,
        last_sync_status=connector.last_sync_status,
        last_error=connector.last_error,
        created_at=connector.created_at,
        updated_at=connector.updated_at,
    )


@router.post(
    "/{connector_id}/sync", response_model=ConnectorRunRead, status_code=status.HTTP_201_CREATED
)
async def trigger_sync(
    connector_id: UUID,
    db: DBSession,
    user: CurrentUser,
    sync_mode: SyncMode | None = Body(None),
    organization_id: OrgID = None,
) -> Any:
    """Trigger a sync run for the connector and dispatch to Celery."""
    await _validate_org_access(db, user, organization_id)
    service = ConnectorService(db)
    mode = sync_mode.value if sync_mode else "incremental"
    run = await service.start_sync(
        connector_id=connector_id,
        organization_id=organization_id,
        sync_mode=mode,
    )

    # Dispatch sync to Celery background worker
    from app.worker.celery_app import celery_app

    celery_app.send_task(
        "app.worker.tasks.connector_tasks.sync_connector_task",
        args=[str(connector_id), str(organization_id), mode],
    )

    return ConnectorRunRead(
        id=run.id,
        connector_id=run.connector_id,
        organization_id=run.organization_id,
        sync_mode=SyncMode(run.sync_mode),
        status=SyncStatus(run.status),
        items_found=run.items_found,
        items_processed=run.items_processed,
        items_failed=run.items_failed,
        started_at=run.started_at,
        completed_at=run.completed_at,
        error_summary=run.error_summary,
        created_at=run.created_at,
        updated_at=None,
    )


@router.get("/{connector_id}/runs", response_model=list[ConnectorRunRead])
async def list_sync_runs(
    connector_id: UUID,
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """List sync runs for a connector."""
    await _validate_org_access(db, user, organization_id)
    service = ConnectorService(db)
    # Verify the connector exists and belongs to the organization
    _connector = await service.get_connector(connector_id, organization_id)

    runs = await service.get_sync_runs(
        connector_id=connector_id,
        limit=limit,
        offset=skip,
    )
    return [
        ConnectorRunRead(
            id=run.id,
            connector_id=run.connector_id,
            organization_id=run.organization_id,
            sync_mode=SyncMode(run.sync_mode),
            status=SyncStatus(run.status),
            items_found=run.items_found,
            items_processed=run.items_processed,
            items_failed=run.items_failed,
            started_at=run.started_at,
            completed_at=run.completed_at,
            error_summary=run.error_summary,
            created_at=run.created_at,
            updated_at=None,
        )
        for run in runs
    ]


@router.post("/{connector_id}/disconnect", response_model=ConnectorRead)
async def disconnect_connector(
    connector_id: UUID,
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
) -> Any:
    """Disconnect a connector and clear stored credentials."""
    await _validate_org_access(db, user, organization_id)
    service = ConnectorService(db)
    await service.disconnect(connector_id, organization_id)
    connector = await service.get_connector(connector_id, organization_id)
    return ConnectorRead(
        id=connector.id,
        organization_id=connector.organization_id,
        connector_type=ConnectorType(connector.connector_type),
        display_name=connector.display_name,
        config=connector.config,
        is_connected=connector.is_connected,
        last_sync_at=connector.last_sync_at,
        last_sync_status=connector.last_sync_status,
        last_error=connector.last_error,
        created_at=connector.created_at,
        updated_at=connector.updated_at,
    )
