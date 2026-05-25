"""Analytics repository (PostgreSQL async)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.analytics import AnalyticsEvent, OnboardingPath, SearchQueryLog
from app.schemas.analytics import OnboardingPathUpdate

# --- SearchQueryLog ---


async def log_query(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID | None = None,
    query_text: str,
    result_count: int = 0,
    response_time_ms: int | None = None,
    has_answer: bool = True,
) -> SearchQueryLog:
    log_entry = SearchQueryLog(
        organization_id=organization_id,
        user_id=user_id,
        query_text=query_text,
        result_count=result_count,
        response_time_ms=response_time_ms,
        has_answer=has_answer,
    )
    db.add(log_entry)
    await db.flush()
    await db.refresh(log_entry)
    return log_entry


async def get_query_logs(
    db: AsyncSession,
    organization_id: UUID,
    *,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[SearchQueryLog], int]:
    base = select(SearchQueryLog).where(SearchQueryLog.organization_id == organization_id)
    total = await db.scalar(select(func.count()).select_from(base.subquery())) or 0
    result = await db.execute(base.order_by(SearchQueryLog.created_at.desc()).offset(skip).limit(limit))
    return list(await result.scalars().all()), total


# --- AnalyticsEvent ---


async def create_event(
    db: AsyncSession,
    *,
    organization_id: UUID,
    event_type: str,
    actor_user_id: UUID | None = None,
    properties: dict | None = None,
) -> AnalyticsEvent:
    event = AnalyticsEvent(
        organization_id=organization_id,
        event_type=event_type,
        actor_user_id=actor_user_id,
        properties=properties or {},
    )
    db.add(event)
    await db.flush()
    await db.refresh(event)
    return event


async def get_event_counts(
    db: AsyncSession,
    organization_id: UUID,
    *,
    since: datetime | None = None,
) -> dict[str, int]:
    conditions = [AnalyticsEvent.organization_id == organization_id]
    if since:
        conditions.append(AnalyticsEvent.created_at >= since)
    result = await db.execute(
        select(AnalyticsEvent.event_type, func.count()).where(*conditions).group_by(AnalyticsEvent.event_type)
    )
    return {row[0]: row[1] for row in result}


# --- OnboardingPath ---


async def create_path(
    db: AsyncSession,
    *,
    organization_id: UUID,
    created_for_user_id: UUID | None = None,
    role: str | None = None,
    steps: list | None = None,
) -> OnboardingPath:
    path = OnboardingPath(
        organization_id=organization_id,
        created_for_user_id=created_for_user_id,
        role=role,
        steps=steps or [],
    )
    db.add(path)
    await db.flush()
    await db.refresh(path)
    return path


async def get_path(db: AsyncSession, path_id: UUID) -> OnboardingPath | None:
    return await db.get(OnboardingPath, path_id)


async def get_paths(
    db: AsyncSession,
    organization_id: UUID,
    *,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[OnboardingPath], int]:
    base = select(OnboardingPath).where(OnboardingPath.organization_id == organization_id)
    total = await db.scalar(select(func.count()).select_from(base.subquery())) or 0
    result = await db.execute(base.order_by(OnboardingPath.created_at.desc()).offset(skip).limit(limit))
    return list(await result.scalars().all()), total


async def update_path(db: AsyncSession, path: OnboardingPath, data: OnboardingPathUpdate) -> OnboardingPath:
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(path, field, value)
    await db.flush()
    await db.refresh(path)
    return path
