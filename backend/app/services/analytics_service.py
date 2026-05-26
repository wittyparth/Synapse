"""Analytics service — dashboard metrics, query logging, knowledge gap detection."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import analytics_repo, conflict_repo, decision_repo, staleness_repo


class AnalyticsService:
    """Service for dashboard metrics and query analytics."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def log_query(
        self,
        organization_id: UUID,
        query_text: str,
        *,
        user_id: UUID | None = None,
        result_count: int = 0,
        response_time_ms: int | None = None,
        has_answer: bool = True,
    ) -> dict:
        entry = await analytics_repo.log_query(
            self.db,
            organization_id=organization_id,
            user_id=user_id,
            query_text=query_text,
            result_count=result_count,
            response_time_ms=response_time_ms,
            has_answer=has_answer,
        )
        return {"id": str(entry.id), "has_answer": entry.has_answer}

    async def get_query_logs(self, organization_id: UUID, *, skip: int = 0, limit: int = 50) -> dict:
        logs, total = await analytics_repo.get_query_logs(self.db, organization_id, skip=skip, limit=limit)
        return {
                "items": [
                    {
                        "query_text": log.query_text,
                        "result_count": log.result_count,
                        "created_at": log.created_at.isoformat(),
                    }
                    for log in logs
                ],
            "total": total,
        }

    async def get_org_dashboard(self, organization_id: UUID) -> dict:
        """Aggregate dashboard metrics for an organization."""
        now = datetime.now(UTC)
        thirty_days_ago = now - timedelta(days=30)

        events = await analytics_repo.get_event_counts(self.db, organization_id, since=thirty_days_ago)
        decisions = await decision_repo.get_list(self.db, organization_id, skip=0, limit=0)
        conflicts = await conflict_repo.get_dashboard(self.db, organization_id)
        staleness = await staleness_repo.get_dashboard(self.db, organization_id)
        queries, query_total = await analytics_repo.get_query_logs(self.db, organization_id, skip=0, limit=0)

        return {
            "events_30d": sum(events.values()) if events else 0,
            "total_decisions": decisions[1] if isinstance(decisions, tuple) else 0,
            "conflicts": conflicts,
            "staleness": staleness,
            "queries_30d": query_total,
            "queries_without_answers": sum(1 for q in queries if not q.has_answer),
        }

    async def get_knowledge_gaps(self, organization_id: UUID) -> dict:
        """Identify topics with thin or no coverage based on query logs."""
        logs, total = await analytics_repo.get_query_logs(self.db, organization_id, skip=0, limit=200)

        unanswered = [log for log in logs if not log.has_answer]
        gap_topics: dict[str, int] = {}
        for log in unanswered:
            words = log.query_text.lower().split()[:5]
            for word in words:
                if len(word) > 3:
                    gap_topics[word] = gap_topics.get(word, 0) + 1

        top_gaps = sorted(gap_topics.items(), key=lambda x: x[1], reverse=True)[:10]
        return {
            "total_unanswered_queries": len(unanswered),
            "knowledge_gaps": [{"topic": topic, "frequency": count} for topic, count in top_gaps],
        }

    async def track_event(
        self,
        organization_id: UUID,
        event_type: str,
        *,
        actor_user_id: UUID | None = None,
        properties: dict | None = None,
    ) -> dict:
        event = await analytics_repo.create_event(
            self.db,
            organization_id=organization_id,
            event_type=event_type,
            actor_user_id=actor_user_id,
            properties=properties,
        )
        return {"id": str(event.id), "event_type": event.event_type}
