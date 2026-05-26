"""Staleness detection API endpoints."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, DBSession, OrgID
from app.schemas.staleness import StalenessReviewUpdate

router = APIRouter()


@router.get("")
async def list_reviews(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
    status: str | None = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    from app.services.staleness_service import StalenessService

    service = StalenessService(db=db)
    return await service.list_reviews(organization_id, status=status, skip=skip, limit=limit)


@router.get("/dashboard")
async def staleness_dashboard(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
) -> Any:
    from app.services.staleness_service import StalenessService

    service = StalenessService(db=db)
    return await service.dashboard(organization_id)


@router.get("/{review_id}")
async def get_review(
    db: DBSession,
    user: CurrentUser,
    review_id: UUID,
) -> Any:
    from app.services.staleness_service import StalenessService

    service = StalenessService(db=db)
    return await service.get_review(review_id)


@router.patch("/{review_id}")
async def update_review(
    db: DBSession,
    user: CurrentUser,
    review_id: UUID,
    data: StalenessReviewUpdate,
) -> Any:
    from app.services.staleness_service import StalenessService

    service = StalenessService(db=db)
    return await service.update_review(review_id, data)


@router.post("/scan")
async def run_staleness_scan(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
) -> Any:
    from app.services.staleness_service import StalenessService

    service = StalenessService(db=db)
    return await service.run_staleness_scan(organization_id)
