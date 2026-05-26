"""Analytics service — dashboard metrics, query logging, knowledge gap detection."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import analytics as analytics_repo
from app.repositories import conflict as conflict_repo
from app.repositories import decision as decision_repo
from app.repositories import staleness as staleness_repo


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
        seven_days_ago = now - timedelta(days=7)

        popular = await analytics_repo.get_popular_queries(self.db, organization_id, since=thirty_days_ago, limit=10)
        zero_result = await analytics_repo.get_zero_result_queries(self.db, organization_id, since=thirty_days_ago, limit=100)
        response_time = await analytics_repo.get_response_time_percentiles(self.db, organization_id, since=thirty_days_ago)
        knowledge_coverage = await analytics_repo.get_knowledge_coverage(self.db, organization_id)
        connector_health = await analytics_repo.get_connector_health(self.db, organization_id, since=seven_days_ago)
        conflict_res = await analytics_repo.get_conflict_resolution_rate(self.db, organization_id, since=thirty_days_ago)
        staleness = await analytics_repo.get_staleness_distribution(self.db, organization_id)
        entity_growth = await analytics_repo.get_entity_weekly_growth(self.db, organization_id, weeks=8)
        decision_velocity = await analytics_repo.get_decision_weekly_velocity(self.db, organization_id, weeks=8)

        events = await analytics_repo.get_event_counts(self.db, organization_id, since=thirty_days_ago)
        queries, query_total = await analytics_repo.get_query_logs(self.db, organization_id, skip=0, limit=0)

        return {
            "events_30d": sum(events.values()) if events else 0,
            "queries_30d": query_total,
            "queries_without_answers": sum(1 for q in queries if not q.has_answer),
            "popular_queries": popular,
            "zero_result_queries": [{"query_text": q.query_text, "created_at": q.created_at.isoformat()} for q in zero_result[:10]],
            "avg_response_time_ms": response_time,
            "knowledge_coverage": knowledge_coverage,
            "connector_health": connector_health,
            "conflict_resolution_rate": conflict_res,
            "staleness_distribution": staleness,
            "entity_growth": entity_growth,
            "decision_velocity": decision_velocity,
        }

    async def get_knowledge_gaps(self, organization_id: UUID) -> dict:
        """Identify topics with thin or no coverage based on query logs."""
        now = datetime.now(UTC)
        thirty_days_ago = now - timedelta(days=30)
        
        # Get queries with result_count = 0 in the last 30 days
        zero_result_queries = await analytics_repo.get_zero_result_queries(
            self.db, organization_id, since=thirty_days_ago, limit=200
        )
        
        if not zero_result_queries:
            return {"total_unanswered_queries": 0, "knowledge_gaps": []}
            
        # Basic English stop words
        STOP_WORDS = {
            "the", "a", "an", "and", "or", "but", "if", "then", "else", "when",
            "at", "by", "for", "from", "in", "into", "of", "off", "on", "onto",
            "out", "over", "to", "up", "with", "is", "was", "were", "are", "be",
            "been", "being", "have", "has", "had", "do", "does", "did", "what",
            "who", "how", "why", "where", "which", "this", "that", "these", "those",
            "i", "you", "he", "she", "it", "we", "they", "my", "your", "his", "her"
        }
        
        # Helper to get clean tokens
        def tokenize(text: str) -> list[str]:
            tokens = []
            for word in text.lower().replace("?", "").replace(".", "").replace(",", "").split():
                if word not in STOP_WORDS and len(word) > 2:
                    tokens.append(word)
            return tokens

        # Precompute bag-of-words vectors for all queries
        query_vectors: list[dict[str, int]] = []
        clean_queries: list[str] = []
        for q in zero_result_queries:
            tokens = tokenize(q.query_text)
            if not tokens:
                continue
            vector = {}
            for t in tokens:
                vector[t] = vector.get(t, 0) + 1
            query_vectors.append(vector)
            clean_queries.append(q.query_text)
            
        if not query_vectors:
            return {
                "total_unanswered_queries": len(zero_result_queries),
                "knowledge_gaps": []
            }
            
        # Cosine similarity between two BoW vectors
        def cosine_similarity(v1: dict[str, int], v2: dict[str, int]) -> float:
            intersection = set(v1.keys()) & set(v2.keys())
            if not intersection:
                return 0.0
            numerator = sum(v1[x] * v2[x] for x in intersection)
            sum1 = sum(v1[x] ** 2 for x in v1.keys())
            sum2 = sum(v2[x] ** 2 for x in v2.keys())
            denominator = (sum1 * sum2) ** 0.5
            if not denominator:
                return 0.0
            return numerator / denominator

        # Simple clustering algorithm
        # Cluster format: {"centroid": centroid_vector, "queries": [query_str]}
        clusters: list[dict] = []
        similarity_threshold = 0.4
        
        for vector, query_text in zip(query_vectors, clean_queries):
            matched_cluster = None
            max_sim = -1.0
            for cluster in clusters:
                sim = cosine_similarity(vector, cluster["centroid"])
                if sim > similarity_threshold and sim > max_sim:
                    max_sim = sim
                    matched_cluster = cluster
                    
            if matched_cluster:
                matched_cluster["queries"].append(query_text)
                for k, v in vector.items():
                    matched_cluster["centroid"][k] = matched_cluster["centroid"].get(k, 0) + v
            else:
                clusters.append({
                    "centroid": dict(vector),
                    "queries": [query_text]
                })

        # Format and sort clusters
        formatted_gaps = []
        for cluster in clusters:
            queries_list = cluster["queries"]
            words = sorted(cluster["centroid"].items(), key=lambda x: x[1], reverse=True)
            topic = words[0][0] if words else "unknown"
            topic = topic.capitalize()
            
            # Suggest action based on keyword
            suggested_action = "review_existing"
            topic_lower = topic.lower()
            if any(w in topic_lower for w in ["notion", "slack", "jira", "github", "drive", "confluence"]):
                suggested_action = "connect_source"
            elif len(queries_list) >= 3:
                suggested_action = "create_content"
                
            formatted_gaps.append({
                "topic": topic,
                "query_count": len(queries_list),
                "suggested_action": suggested_action,
                "example_queries": list(set(queries_list))[:3]
            })
            
        formatted_gaps.sort(key=lambda x: x["query_count"], reverse=True)
        
        return {
            "total_unanswered_queries": len(zero_result_queries),
            "knowledge_gaps": formatted_gaps[:10]
        }

    async def get_search_insights(self, organization_id: UUID) -> dict:
        """Return analytics insights specifically for search usage."""
        now = datetime.now(UTC)
        thirty_days_ago = now - timedelta(days=30)

        popular = await analytics_repo.get_popular_queries(self.db, organization_id, since=thirty_days_ago, limit=10)
        agg = await analytics_repo.get_search_aggregate(self.db, organization_id, since=thirty_days_ago)
        most_active = await analytics_repo.get_most_active_users(self.db, organization_id, since=thirty_days_ago, limit=10)
        busiest = await analytics_repo.get_busiest_hours(self.db, organization_id, since=thirty_days_ago)

        return {
            "popular_queries": popular,
            "zero_result_rate": agg.get("zero_result_rate", 0.0),
            "avg_result_count": agg.get("avg_result_count", 0.0),
            "most_active_users": most_active,
            "busiest_hours": busiest,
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
