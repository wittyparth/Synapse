"""Onboarding path API endpoints."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, DBSession, OrgID
from app.schemas.analytics import OnboardingPathUpdate, OnboardingAskRequest

router = APIRouter()


@router.post("/generate")
async def generate_path(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
    role: str = Query(...),
) -> Any:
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
    from app.services.onboarding_service import OnboardingService

    service = OnboardingService(db=db)
    return await service.list_paths(organization_id, skip=skip, limit=limit)


@router.get("/{path_id}")
async def get_path(
    db: DBSession,
    user: CurrentUser,
    path_id: UUID,
) -> Any:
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
    from app.services.onboarding_service import OnboardingService

    service = OnboardingService(db=db)
    return await service.ask_question(path_id, question=data.question, org_id=organization_id)


@router.get("/{path_id}/progress")
async def get_progress(
    db: DBSession,
    user: CurrentUser,
    path_id: UUID,
) -> Any:
    from app.services.onboarding_service import OnboardingService

    service = OnboardingService(db=db)
    return await service.get_progress(path_id)
