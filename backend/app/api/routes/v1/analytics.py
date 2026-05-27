"""Analytics and dashboard API endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, DBSession, OrgID
from app.core.permissions import require_permission

router = APIRouter()


@router.get("/dashboard")
async def org_dashboard(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
) -> Any:
    await require_permission(db, user.id, organization_id, "analytics", "read")
    from app.services.analytics_service import AnalyticsService

    service = AnalyticsService(db=db)
    return await service.get_org_dashboard(organization_id)


@router.get("/gaps")
async def knowledge_gaps(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
) -> Any:
    await require_permission(db, user.id, organization_id, "analytics", "read")
    from app.services.analytics_service import AnalyticsService

    service = AnalyticsService(db=db)
    return await service.get_knowledge_gaps(organization_id)


@router.get("/queries")
async def query_logs(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
) -> Any:
    await require_permission(db, user.id, organization_id, "analytics", "read")
    from app.services.analytics_service import AnalyticsService

    service = AnalyticsService(db=db)
    return await service.get_query_logs(organization_id, skip=skip, limit=limit)


@router.post("/events")
async def track_event(
    db: DBSession,
    user: CurrentUser,
    event_type: str,
    organization_id: OrgID = None,
) -> Any:
    await require_permission(db, user.id, organization_id, "analytics", "read")
    from app.services.analytics_service import AnalyticsService

    service = AnalyticsService(db=db)
    return await service.track_event(organization_id, event_type=event_type, actor_user_id=user.id)


@router.get("/insights")
async def search_insights(
    db: DBSession,
    user: CurrentUser,
    organization_id: OrgID = None,
) -> Any:
    await require_permission(db, user.id, organization_id, "analytics", "read")
    from app.services.analytics_service import AnalyticsService

    service = AnalyticsService(db=db)
    return await service.get_search_insights(organization_id)
