"""Conflict detection API endpoints.

GET    /conflicts                       List conflicts (filter by status, severity)
GET    /conflicts/{id}                  Get conflict with evidence
PATCH  /conflicts/{id}                  Update status, add resolution note
POST   /conflicts/{id}/resolve          Resolve with type + note
GET    /conflicts/dashboard             Dashboard stats
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import CurrentUser, DBSession, OrgID
from app.core.exceptions import AuthorizationError
from app.schemas.conflict import ConflictUpdate
from app.services.conflict import ConflictService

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


@router.get("/dashboard")
async def conflict_dashboard(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
) -> Any:
    """Get conflict dashboard statistics."""
    await _validate_org_access(db, user, organization_id)
    service = ConflictService(db)
    return await service.dashboard(organization_id)


@router.get("")
async def list_conflicts(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
    status: str | None = Query(None),
    severity: str | None = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
) -> Any:
    """List conflicts with optional filters."""
    await _validate_org_access(db, user, organization_id)
    service = ConflictService(db)
    return await service.list(
        organization_id,
        status=status,
        severity=severity,
        skip=skip,
        limit=limit,
    )


@router.get("/{conflict_id}")
async def get_conflict(
    db: DBSession,
    user: CurrentUser,
    conflict_id: UUID,
    organization_id: OrgID = None,
) -> Any:
    """Get a conflict with its evidence."""
    await _validate_org_access(db, user, organization_id)
    service = ConflictService(db)
    return await service.get(conflict_id)


@router.patch("/{conflict_id}")
async def update_conflict(
    db: DBSession,
    user: CurrentUser,
    conflict_id: UUID,
    data: ConflictUpdate,
    organization_id: OrgID = None,
) -> Any:
    """Update a conflict's status or metadata."""
    await _validate_org_access(db, user, organization_id)
    service = ConflictService(db)
    return await service.update(conflict_id, data)


@router.post("/{conflict_id}/resolve")
async def resolve_conflict(
    db: DBSession,
    user: CurrentUser,
    conflict_id: UUID,
    resolution_type: str,
    resolution_note: str | None = None,
    organization_id: OrgID = None,
) -> Any:
    """Resolve a conflict with type and optional note."""
    await _validate_org_access(db, user, organization_id)
    service = ConflictService(db)
    return await service.resolve(
        conflict_id,
        user.id,
        resolution_type=resolution_type,
        resolution_note=resolution_note,
    )
