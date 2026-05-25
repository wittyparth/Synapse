"""Staleness review repository (PostgreSQL async)."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.staleness import StalenessReview
from app.schemas.staleness import StalenessReviewUpdate


async def get_by_id(db: AsyncSession, review_id: UUID) -> StalenessReview | None:
    return await db.get(StalenessReview, review_id)


async def get_list(
    db: AsyncSession,
    organization_id: UUID,
    *,
    status: str | None = None,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[StalenessReview], int]:
    conditions = [StalenessReview.organization_id == organization_id]
    if status:
        conditions.append(StalenessReview.status == status)
    base = select(StalenessReview).where(*conditions)
    total = await db.scalar(select(func.count()).select_from(base.subquery())) or 0
    result = await db.execute(base.order_by(StalenessReview.staleness_score.desc().nullslast()).offset(skip).limit(limit))
    return list(await result.scalars().all()), total


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str,
    resource_id: UUID,
    staleness_score: float | None = None,
    status: str = "pending_review",
) -> StalenessReview:
    review = StalenessReview(
        organization_id=organization_id,
        resource_type=resource_type,
        resource_id=resource_id,
        staleness_score=staleness_score,
        status=status,
    )
    db.add(review)
    await db.flush()
    await db.refresh(review)
    return review


async def update(db: AsyncSession, review: StalenessReview, data: StalenessReviewUpdate) -> StalenessReview:
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(review, field, value)
    await db.flush()
    await db.refresh(review)
    return review


async def get_dashboard(db: AsyncSession, organization_id: UUID) -> dict:
    total = await db.scalar(select(func.count()).where(StalenessReview.organization_id == organization_id)) or 0
    pending = await db.scalar(
        select(func.count()).where(
            StalenessReview.organization_id == organization_id, StalenessReview.status == "pending_review"
        )
    ) or 0
    high_score = await db.scalar(
        select(func.count()).where(
            StalenessReview.organization_id == organization_id, StalenessReview.staleness_score >= 0.7
        )
    ) or 0
    return {"total": total, "pending_review": pending, "high_staleness": high_score}


async def get_stale_documents(db: AsyncSession, organization_id: UUID, *, older_than_days: int) -> list[dict]:
    """Return recently created staleness reviews for simplicity (stub)."""
    from datetime import UTC, datetime, timedelta

    cutoff = datetime.now(UTC) - timedelta(days=30)
    result = await db.execute(
        select(StalenessReview)
        .where(
            StalenessReview.organization_id == organization_id,
            StalenessReview.created_at >= cutoff,
        )
        .order_by(StalenessReview.created_at.desc())
        .limit(100)
    )
    reviews = list(await result.scalars().all())
    return [
        {
            "id": r.resource_id,
            "resource_type": r.resource_type,
            "updated_at": r.last_updated_at,
            "created_at": r.created_at,
        }
        for r in reviews
    ]
