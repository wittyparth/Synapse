"""Conflict detection repository (PostgreSQL async)."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.conflict import Conflict, ConflictEvidence
from app.schemas.conflict import ConflictUpdate


async def get_by_id(db: AsyncSession, conflict_id: UUID) -> Conflict | None:
    """Get a conflict by ID."""
    return await db.get(Conflict, conflict_id)


async def get_list(
    db: AsyncSession,
    organization_id: UUID,
    *,
    status: str | None = None,
    severity: str | None = None,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[Conflict], int]:
    """List conflicts with optional filters and pagination."""
    conditions = [Conflict.organization_id == organization_id]
    if status:
        conditions.append(Conflict.status == status)
    if severity:
        conditions.append(Conflict.severity == severity)

    base_query = select(Conflict).where(*conditions)
    count_query = select(func.count()).select_from(base_query.subquery())
    total = await db.scalar(count_query) or 0

    query = base_query.order_by(Conflict.created_at.desc()).offset(skip).limit(limit)
    result = await db.execute(query)
    return list(await result.scalars().all()), total


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    title: str | None = None,
    description: str | None = None,
    severity: str = "medium",
    status: str = "open",
    source_a_type: str | None = None,
    source_a_id: UUID | None = None,
    source_a_excerpt: str | None = None,
    source_b_type: str | None = None,
    source_b_id: UUID | None = None,
    source_b_excerpt: str | None = None,
    detection_method: str | None = None,
    detection_confidence: float | None = None,
    detection_context: str | None = None,
) -> Conflict:
    """Create a new conflict record."""
    conflict = Conflict(
        organization_id=organization_id,
        title=title,
        description=description,
        severity=severity,
        status=status,
        source_a_type=source_a_type,
        source_a_id=source_a_id,
        source_a_excerpt=source_a_excerpt,
        source_b_type=source_b_type,
        source_b_id=source_b_id,
        source_b_excerpt=source_b_excerpt,
        detection_method=detection_method,
        detection_confidence=detection_confidence,
        detection_context=detection_context,
    )
    db.add(conflict)
    await db.flush()
    await db.refresh(conflict)
    return conflict


async def update(db: AsyncSession, conflict: Conflict, data: ConflictUpdate) -> Conflict:
    """Update a conflict with partial fields."""
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(conflict, field, value)
    await db.flush()
    await db.refresh(conflict)
    return conflict


async def get_dashboard(db: AsyncSession, organization_id: UUID) -> dict:
    """Get conflict dashboard statistics."""
    total_query = select(func.count()).where(Conflict.organization_id == organization_id)
    total = await db.scalar(total_query) or 0

    open_query = select(func.count()).where(
        Conflict.organization_id == organization_id,
        Conflict.status == "open",
    )
    open_count = await db.scalar(open_query) or 0

    critical_query = select(func.count()).where(
        Conflict.organization_id == organization_id,
        Conflict.severity == "critical",
        Conflict.status.in_(["open", "acknowledged"]),
    )
    critical_count = await db.scalar(critical_query) or 0

    return {
        "total": total,
        "open": open_count,
        "critical": critical_count,
    }


# --- Conflict Evidence ---


async def create_evidence(
    db: AsyncSession,
    *,
    conflict_id: UUID,
    evidence_type: str | None = None,
    evidence_id: UUID | None = None,
    relevance_score: float | None = None,
    excerpt: str | None = None,
) -> ConflictEvidence:
    """Create conflict evidence."""
    evidence = ConflictEvidence(
        conflict_id=conflict_id,
        evidence_type=evidence_type,
        evidence_id=evidence_id,
        relevance_score=relevance_score,
        excerpt=excerpt,
    )
    db.add(evidence)
    await db.flush()
    await db.refresh(evidence)
    return evidence


async def get_evidence(db: AsyncSession, conflict_id: UUID) -> list[ConflictEvidence]:
    """Get evidence for a conflict."""
    result = await db.execute(
        select(ConflictEvidence)
        .where(ConflictEvidence.conflict_id == conflict_id)
        .order_by(ConflictEvidence.created_at.desc())
    )
    return list(result.scalars().all())
