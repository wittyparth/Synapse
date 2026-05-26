"""Decision memory repository (PostgreSQL async)."""

from datetime import date
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.decision import Decision, DecisionOption, DecisionOutcome
from app.schemas.decision import DecisionUpdate


async def get_by_id(db: AsyncSession, decision_id: UUID) -> Decision | None:
    """Get a decision by ID."""
    return await db.get(Decision, decision_id)


async def get_list(
    db: AsyncSession,
    organization_id: UUID,
    *,
    status: str | None = None,
    decision_type: str | None = None,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[Decision], int]:
    """List decisions with optional filters and pagination."""
    conditions = [Decision.organization_id == organization_id]
    if status:
        conditions.append(Decision.status == status)
    if decision_type:
        conditions.append(Decision.decision_type == decision_type)

    base_query = select(Decision).where(*conditions)
    count_query = select(func.count()).select_from(base_query.subquery())
    total = await db.scalar(count_query) or 0

    query = base_query.order_by(Decision.decided_at.desc().nullslast()).offset(skip).limit(limit)
    result = await db.execute(query)
    return list(await result.scalars().all()), total


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    title: str,
    description: str | None = None,
    context: str | None = None,
    decision_type: str | None = None,
    status: str = "active",
    decided_by_user_id: UUID | None = None,
    decided_by_entity_id: UUID | None = None,
    stakeholders: list | None = None,
    decided_at: date | None = None,
    effective_at: date | None = None,
    source_document_ids: list | None = None,
    extraction_confidence: float = 1.0,
    tags: list | None = None,
    related_entity_ids: list | None = None,
) -> Decision:
    """Create a new decision record."""
    decision = Decision(
        organization_id=organization_id,
        title=title,
        description=description,
        context=context,
        decision_type=decision_type,
        status=status,
        decided_by_user_id=decided_by_user_id,
        decided_by_entity_id=decided_by_entity_id,
        stakeholders=stakeholders or [],
        decided_at=decided_at,
        effective_at=effective_at,
        source_document_ids=source_document_ids or [],
        extraction_confidence=extraction_confidence,
        tags=tags or [],
        related_entity_ids=related_entity_ids or [],
    )
    db.add(decision)
    await db.flush()
    await db.refresh(decision)
    return decision


async def update(db: AsyncSession, decision: Decision, data: DecisionUpdate) -> Decision:
    """Update a decision with partial fields."""
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(decision, field, value)
    await db.flush()
    await db.refresh(decision)
    return decision


async def delete(db: AsyncSession, decision: Decision) -> None:
    """Delete a decision."""
    await db.delete(decision)
    await db.flush()


async def search(
    db: AsyncSession,
    organization_id: UUID,
    *,
    query: str | None = None,
    entity_id: UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[Decision], int]:
    """Search decisions by text, entity, or date range."""
    conditions = [Decision.organization_id == organization_id]

    if query:
        conditions.append(
            Decision.title.ilike(f"%{query}%")
            | Decision.description.ilike(f"%{query}%")
            | Decision.context.ilike(f"%{query}%")
        )
    if entity_id:
        conditions.append(
            Decision.decided_by_entity_id
            == entity_id | Decision.related_entity_ids.any(str(entity_id))
        )
    if date_from:
        conditions.append(Decision.decided_at >= date_from)
    if date_to:
        conditions.append(Decision.decided_at <= date_to)

    base_query = select(Decision).where(*conditions)
    count_query = select(func.count()).select_from(base_query.subquery())
    total = await db.scalar(count_query) or 0

    query = base_query.order_by(Decision.decided_at.desc().nullslast()).offset(skip).limit(limit)
    result = await db.execute(query)
    return list(await result.scalars().all()), total


async def get_timeline(
    db: AsyncSession,
    organization_id: UUID,
    *,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 100,
) -> list[dict]:
    """Get chronological decision timeline with chosen options."""
    conditions = [Decision.organization_id == organization_id]
    if date_from:
        conditions.append(Decision.decided_at >= date_from)
    if date_to:
        conditions.append(Decision.decided_at <= date_to)

    query = text("""
        SELECT
            d.id, d.title, d.decision_type, d.decided_at, d.status,
            string_agg(do.title, ', ') FILTER (WHERE do.is_chosen) AS chosen_option
        FROM decisions d
        LEFT JOIN decision_options do ON do.decision_id = d.id
        WHERE d.organization_id = :org_id
            AND (:date_from::date IS NULL OR d.decided_at >= :date_from)
            AND (:date_to::date IS NULL OR d.decided_at <= :date_to)
        GROUP BY d.id
        ORDER BY d.decided_at DESC NULLS LAST
        LIMIT :limit
    """)
    result = await db.execute(
        query,
        {
            "org_id": organization_id,
            "date_from": date_from,
            "date_to": date_to,
            "limit": limit,
        },
    )
    rows = result.fetchall()
    return [
        {
            "id": str(row.id),
            "title": row.title,
            "decision_type": row.decision_type,
            "decided_at": row.decided_at.isoformat() if row.decided_at else None,
            "status": row.status,
            "chosen_option": row.chosen_option,
        }
        for row in rows
    ]


# --- Decision Options ---


async def get_options(db: AsyncSession, decision_id: UUID) -> list[DecisionOption]:
    """Get all options for a decision."""
    result = await db.execute(
        select(DecisionOption)
        .where(DecisionOption.decision_id == decision_id)
        .order_by(DecisionOption.rank.asc().nullslast())
    )
    return list(await result.scalars().all())


async def create_option(
    db: AsyncSession,
    *,
    decision_id: UUID,
    title: str,
    description: str | None = None,
    pros: list | None = None,
    cons: list | None = None,
    is_chosen: bool = False,
    rank: int | None = None,
) -> DecisionOption:
    """Create a decision option."""
    option = DecisionOption(
        decision_id=decision_id,
        title=title,
        description=description,
        pros=pros or [],
        cons=cons or [],
        is_chosen=is_chosen,
        rank=rank,
    )
    db.add(option)
    await db.flush()
    await db.refresh(option)
    return option


# --- Decision Outcomes ---


async def create_outcome(
    db: AsyncSession,
    *,
    decision_id: UUID,
    rating: str | None = None,
    summary: str | None = None,
    evidence: str | None = None,
    documented_by_user_id: UUID | None = None,
) -> DecisionOutcome:
    """Create a decision outcome."""
    outcome = DecisionOutcome(
        decision_id=decision_id,
        rating=rating,
        summary=summary,
        evidence=evidence,
        documented_by_user_id=documented_by_user_id,
    )
    db.add(outcome)
    await db.flush()
    await db.refresh(outcome)
    return outcome


async def get_outcomes(db: AsyncSession, decision_id: UUID) -> list[DecisionOutcome]:
    """Get all outcomes for a decision."""
    result = await db.execute(
        select(DecisionOutcome)
        .where(DecisionOutcome.decision_id == decision_id)
        .order_by(DecisionOutcome.documented_at.desc())
    )
    return list(result.scalars().all())
