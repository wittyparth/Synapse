"""Analytics repository (PostgreSQL async) — extended with full dashboard metric queries."""

from __future__ import annotations

import json
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, text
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
    """Persist a query log entry."""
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
    """Return paginated query logs for an organization."""
    base = select(SearchQueryLog).where(SearchQueryLog.organization_id == organization_id)
    total = await db.scalar(select(func.count()).select_from(base.subquery())) or 0
    result = await db.execute(base.order_by(SearchQueryLog.created_at.desc()).offset(skip).limit(limit))
    return list(result.scalars().all()), total


async def get_popular_queries(
    db: AsyncSession,
    organization_id: UUID,
    *,
    since: datetime,
    limit: int = 10,
) -> list[dict]:
    """Return top N most frequent queries in the given time window."""
    rows = await db.execute(
        text("""
            SELECT query_text, COUNT(*) AS count
            FROM search_query_logs
            WHERE organization_id = :org_id
              AND created_at >= :since
            GROUP BY query_text
            ORDER BY count DESC
            LIMIT :limit
        """),
        {"org_id": organization_id, "since": since, "limit": limit},
    )
    return [{"query_text": row.query_text, "count": row.count} for row in rows.fetchall()]


async def get_zero_result_queries(
    db: AsyncSession,
    organization_id: UUID,
    *,
    since: datetime,
    limit: int = 200,
) -> list[SearchQueryLog]:
    """Return queries with result_count = 0 in the given time window."""
    result = await db.execute(
        select(SearchQueryLog)
        .where(
            SearchQueryLog.organization_id == organization_id,
            SearchQueryLog.result_count == 0,
            SearchQueryLog.created_at >= since,
        )
        .order_by(SearchQueryLog.created_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def get_response_time_percentiles(
    db: AsyncSession,
    organization_id: UUID,
    *,
    since: datetime,
) -> dict[str, float]:
    """Return p50/p95/p99 response time percentiles for queries with timing data."""
    row = await db.execute(
        text("""
            SELECT
                PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY response_time_ms) AS p50,
                PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY response_time_ms) AS p95,
                PERCENTILE_CONT(0.99) WITHIN GROUP (ORDER BY response_time_ms) AS p99
            FROM search_query_logs
            WHERE organization_id = :org_id
              AND created_at >= :since
              AND response_time_ms IS NOT NULL
        """),
        {"org_id": organization_id, "since": since},
    )
    r = row.fetchone()
    if r is None:
        return {"p50": 0.0, "p95": 0.0, "p99": 0.0}
    return {
        "p50": float(r.p50 or 0.0),
        "p95": float(r.p95 or 0.0),
        "p99": float(r.p99 or 0.0),
    }


async def get_entity_weekly_growth(
    db: AsyncSession,
    organization_id: UUID,
    *,
    weeks: int = 8,
) -> list[dict]:
    """Return weekly entity creation counts for the last N weeks."""
    rows = await db.execute(
        text("""
            SELECT
                TO_CHAR(DATE_TRUNC('week', created_at), 'YYYY-MM-DD') AS week,
                COUNT(*) AS count
            FROM graph_entities
            WHERE organization_id = :org_id
              AND is_current = TRUE
              AND created_at >= NOW() - INTERVAL ':weeks weeks'
            GROUP BY DATE_TRUNC('week', created_at)
            ORDER BY DATE_TRUNC('week', created_at)
        """),
        {"org_id": organization_id, "weeks": weeks},
    )
    return [{"week": row.week, "count": row.count} for row in rows.fetchall()]


async def get_decision_weekly_velocity(
    db: AsyncSession,
    organization_id: UUID,
    *,
    weeks: int = 8,
) -> list[dict]:
    """Return weekly decision creation counts for the last N weeks."""
    rows = await db.execute(
        text("""
            SELECT
                TO_CHAR(DATE_TRUNC('week', created_at), 'YYYY-MM-DD') AS week,
                COUNT(*) AS count
            FROM decisions
            WHERE organization_id = :org_id
              AND created_at >= NOW() - INTERVAL ':weeks weeks'
            GROUP BY DATE_TRUNC('week', created_at)
            ORDER BY DATE_TRUNC('week', created_at)
        """),
        {"org_id": organization_id, "weeks": weeks},
    )
    return [{"week": row.week, "count": row.count} for row in rows.fetchall()]


async def get_connector_health(
    db: AsyncSession,
    organization_id: UUID,
    *,
    since: datetime,
) -> list[dict]:
    """Return per-connector-type success rate and last sync time over the given window."""
    rows = await db.execute(
        text("""
            SELECT
                c.connector_type,
                c.last_sync_at,
                COUNT(cr.id) FILTER (WHERE cr.status = 'completed') AS success_count,
                COUNT(cr.id) AS total_count
            FROM connectors c
            LEFT JOIN connector_runs cr
                ON cr.connector_id = c.id
                AND cr.created_at >= :since
            WHERE c.organization_id = :org_id
            GROUP BY c.connector_type, c.last_sync_at
        """),
        {"org_id": organization_id, "since": since},
    )
    result = []
    for row in rows.fetchall():
        total = row.total_count or 0
        success = row.success_count or 0
        success_rate = (success / total) if total > 0 else 1.0
        result.append(
            {
                "connector_type": row.connector_type,
                "success_rate": round(success_rate, 4),
                "last_sync_at": row.last_sync_at.isoformat() if row.last_sync_at else None,
            }
        )
    return result


async def get_knowledge_coverage(
    db: AsyncSession,
    organization_id: UUID,
    *,
    min_source_docs: int = 3,
) -> float:
    """Return ratio of entities with >= min_source_docs source documents to total entities."""
    row = await db.execute(
        text("""
            SELECT
                COUNT(*) FILTER (
                    WHERE JSONB_ARRAY_LENGTH(
                        CASE
                            WHEN source_document_ids IS NULL THEN '[]'::jsonb
                            WHEN source_document_ids::text = '' THEN '[]'::jsonb
                            ELSE source_document_ids::jsonb
                        END
                    ) >= :min_docs
                ) AS covered,
                COUNT(*) AS total
            FROM graph_entities
            WHERE organization_id = :org_id
              AND is_current = TRUE
        """),
        {"org_id": organization_id, "min_docs": min_source_docs},
    )
    r = row.fetchone()
    if r is None or (r.total or 0) == 0:
        return 0.0
    return round(float(r.covered or 0) / float(r.total), 4)


async def get_conflict_resolution_rate(
    db: AsyncSession,
    organization_id: UUID,
    *,
    since: datetime,
) -> float:
    """Return fraction of conflicts resolved vs (resolved + open) in the given window."""
    row = await db.execute(
        text("""
            SELECT
                COUNT(*) FILTER (WHERE status = 'resolved') AS resolved_count,
                COUNT(*) FILTER (WHERE status IN ('resolved', 'open', 'acknowledged')) AS total_count
            FROM conflicts
            WHERE organization_id = :org_id
              AND created_at >= :since
        """),
        {"org_id": organization_id, "since": since},
    )
    r = row.fetchone()
    if r is None or (r.total_count or 0) == 0:
        return 0.0
    return round(float(r.resolved_count or 0) / float(r.total_count), 4)


async def get_staleness_distribution(
    db: AsyncSession,
    organization_id: UUID,
) -> dict[str, int]:
    """Return counts per staleness band: fresh/aging/stale/critical."""
    row = await db.execute(
        text("""
            SELECT
                COUNT(*) FILTER (WHERE staleness_score <= 0.3) AS fresh,
                COUNT(*) FILTER (WHERE staleness_score > 0.3 AND staleness_score <= 0.5) AS aging,
                COUNT(*) FILTER (WHERE staleness_score > 0.5 AND staleness_score <= 0.75) AS stale,
                COUNT(*) FILTER (WHERE staleness_score > 0.75) AS critical
            FROM staleness_reviews
            WHERE organization_id = :org_id
              AND staleness_score IS NOT NULL
        """),
        {"org_id": organization_id},
    )
    r = row.fetchone()
    if r is None:
        return {"fresh": 0, "aging": 0, "stale": 0, "critical": 0}
    return {
        "fresh": int(r.fresh or 0),
        "aging": int(r.aging or 0),
        "stale": int(r.stale or 0),
        "critical": int(r.critical or 0),
    }


async def get_most_active_users(
    db: AsyncSession,
    organization_id: UUID,
    *,
    since: datetime,
    limit: int = 10,
) -> list[dict]:
    """Return users with the most queries in the given window."""
    rows = await db.execute(
        text("""
            SELECT user_id, COUNT(*) AS query_count
            FROM search_query_logs
            WHERE organization_id = :org_id
              AND created_at >= :since
              AND user_id IS NOT NULL
            GROUP BY user_id
            ORDER BY query_count DESC
            LIMIT :limit
        """),
        {"org_id": organization_id, "since": since, "limit": limit},
    )
    return [{"user_id": str(row.user_id), "query_count": row.query_count} for row in rows.fetchall()]


async def get_busiest_hours(
    db: AsyncSession,
    organization_id: UUID,
    *,
    since: datetime,
) -> list[dict]:
    """Return query count grouped by hour-of-day (0-23)."""
    rows = await db.execute(
        text("""
            SELECT EXTRACT(HOUR FROM created_at AT TIME ZONE 'UTC')::int AS hour,
                   COUNT(*) AS count
            FROM search_query_logs
            WHERE organization_id = :org_id
              AND created_at >= :since
            GROUP BY hour
            ORDER BY hour
        """),
        {"org_id": organization_id, "since": since},
    )
    hour_map = {row.hour: row.count for row in rows.fetchall()}
    return [{"hour": h, "count": hour_map.get(h, 0)} for h in range(24)]


async def get_search_aggregate(
    db: AsyncSession,
    organization_id: UUID,
    *,
    since: datetime,
) -> dict:
    """Return aggregate search metrics: zero_result_rate, avg_result_count."""
    row = await db.execute(
        text("""
            SELECT
                COUNT(*) AS total_queries,
                COUNT(*) FILTER (WHERE result_count = 0) AS zero_result_count,
                AVG(result_count) AS avg_result_count
            FROM search_query_logs
            WHERE organization_id = :org_id
              AND created_at >= :since
        """),
        {"org_id": organization_id, "since": since},
    )
    r = row.fetchone()
    if r is None or (r.total_queries or 0) == 0:
        return {"zero_result_rate": 0.0, "avg_result_count": 0.0, "total_queries": 0}
    total = int(r.total_queries or 0)
    zero = int(r.zero_result_count or 0)
    return {
        "zero_result_rate": round(zero / total, 4) if total > 0 else 0.0,
        "avg_result_count": round(float(r.avg_result_count or 0.0), 2),
        "total_queries": total,
    }


# --- AnalyticsEvent ---


async def create_event(
    db: AsyncSession,
    *,
    organization_id: UUID,
    event_type: str,
    actor_user_id: UUID | None = None,
    properties: dict | None = None,
) -> AnalyticsEvent:
    """Create a new analytics event."""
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
    """Return event type counts, optionally filtered by time."""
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
    """Create a new onboarding path."""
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
    """Fetch a single onboarding path by ID."""
    return await db.get(OnboardingPath, path_id)


async def get_paths(
    db: AsyncSession,
    organization_id: UUID,
    *,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[OnboardingPath], int]:
    """Return paginated onboarding paths for an organization."""
    base = select(OnboardingPath).where(OnboardingPath.organization_id == organization_id)
    total = await db.scalar(select(func.count()).select_from(base.subquery())) or 0
    result = await db.execute(base.order_by(OnboardingPath.created_at.desc()).offset(skip).limit(limit))
    return list(result.scalars().all()), total


async def update_path(db: AsyncSession, path: OnboardingPath, data: OnboardingPathUpdate) -> OnboardingPath:
    """Apply partial update to an onboarding path."""
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(path, field, value)
    await db.flush()
    await db.refresh(path)
    return path
