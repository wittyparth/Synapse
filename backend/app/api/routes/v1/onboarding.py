"""Onboarding path API endpoints."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, DBSession, OrgID
from app.schemas.analytics import OnboardingPathUpdate, OnboardingAskRequest
from app.core.permissions import require_permission
from app.core.exceptions import NotFoundError
from app.repositories import analytics_repo

router = APIRouter()


@router.post("/generate")
async def generate_path(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
    role: str = Query(...),
) -> Any:
    await require_permission(db, user.id, organization_id, "onboarding", "generate")
    from app.services.onboarding_service import OnboardingService

    service = OnboardingService(db=db)
    return await service.generate_path(organization_id, role=role, created_for_user_id=user.id)


@router.get("")
async def list_paths(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    await require_permission(db, user.id, organization_id, "onboarding", "read")
    from app.services.onboarding_service import OnboardingService

    service = OnboardingService(db=db)
    return await service.list_paths(organization_id, skip=skip, limit=limit)


@router.get("/{path_id}")
async def get_path(
    db: DBSession,
    user: CurrentUser,
    path_id: UUID,
) -> Any:
    path = await analytics_repo.get_path(db, path_id)
    if path is None:
        raise NotFoundError(message="Onboarding path not found")
    await require_permission(db, user.id, path.organization_id, "onboarding", "read")
    from app.services.onboarding_service import OnboardingService

    service = OnboardingService(db=db)
    return await service.get_path(path_id)


@router.patch("/{path_id}")
async def update_path(
    db: DBSession,
    user: CurrentUser,
    path_id: UUID,
    data: OnboardingPathUpdate,
) -> Any:
    path = await analytics_repo.get_path(db, path_id)
    if path is None:
        raise NotFoundError(message="Onboarding path not found")
    await require_permission(db, user.id, path.organization_id, "onboarding", "update")
    from app.services.onboarding_service import OnboardingService

    service = OnboardingService(db=db)
    return await service.update_path(path_id, data)


@router.post("/{path_id}/ask")
async def ask_question(
    db: DBSession,
    user: CurrentUser,
    path_id: UUID,
    data: OnboardingAskRequest,
    organization_id: OrgID = None,
) -> Any:
    await require_permission(db, user.id, organization_id, "onboarding", "read")
    from app.services.onboarding_service import OnboardingService

    service = OnboardingService(db=db)
    return await service.ask_question(path_id, question=data.question, org_id=organization_id)


@router.get("/{path_id}/progress")
async def get_progress(
    db: DBSession,
    user: CurrentUser,
    path_id: UUID,
) -> Any:
    path = await analytics_repo.get_path(db, path_id)
    if path is None:
        raise NotFoundError(message="Onboarding path not found")
    await require_permission(db, user.id, path.organization_id, "onboarding", "read")
    from app.services.onboarding_service import OnboardingService

    service = OnboardingService(db=db)
    return await service.get_progress(path_id)
