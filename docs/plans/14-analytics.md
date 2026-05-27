# Plan 14: Analytics Service — Production-Quality Improvement

## Current State Analysis

The AnalyticsService aggregates dashboard metrics, detects knowledge gaps via bag-of-words cosine similarity clustering, and logs search insights. Standard service class (not an agent).

### Files
| File | Lines | Role |
|------|-------|------|
| `backend/app/services/analytics_service.py` | 241 | Dashboard metrics, gap detection, search insights |
| `backend/app/db/models/analytics.py` | 112 | SearchQueryLog, AnalyticsEvent, OnboardingPath |
| `backend/app/api/routes/v1/analytics.py` | 80 | Analytics dashboard API |

### Critical Gaps

| # | Gap | File:Line | Impact |
|---|-----|-----------|--------|
| 1 | **Knowledge gap detection uses BoW cosine similarity** — no embeddings, no semantic understanding | `analytics_service.py:156-176` | Misses semantically similar queries with different words |
| 2 | **Hardcoded similarity threshold (0.4)** | `analytics_service.py:157` | Not configurable |
| 3 | **Fixed time windows hardcoded** — 30d for queries, 7d for connectors, 8w for entities | `analytics_service.py:57-89` | Not configurable per dashboard |
| 4 | **No caching** — dashboard metrics recomputed on every load | — | Dashboard load impacts DB |
| 5 | **No Prometheus metrics** — analytics is purely DB-driven | — | No real-time dashboard data |
| 6 | **Dashboard query loads all data before computing** — no pagination or streaming for large datasets | — | Slow for orgs with 100k+ queries |

---

## Production Target State

| Dimension | Target |
|-----------|--------|
| **Accuracy** | Embedding-based gap clustering (semantic, not BoW) |
| **Performance** | Dashboard loads < 500ms; metrics pre-computed |
| **Configurability** | Time windows, thresholds all configurable |
| **Freshness** | Materialized views refreshed on schedule; cache layer |
| **Observability** | Prometheus metrics for dashboard data; query volume tracking |

---

## Implementation Plan

### Phase 1: Semantic Knowledge Gap Detection (Days 1-2)

**1.1 Replace BoW with embedding clustering**:
```python
class SemanticGapDetector:
    def __init__(self, embedder: EmbedderProtocol, qdrant: QdrantClientProtocol):
        self.embedder = embedder
        self.qdrant = qdrant
    
    async def detect_gaps(self, queries: list[str], org_id: UUID, 
                           threshold: float = 0.7) -> list[KnowledgeGap]:
        """Cluster zero-result queries by semantic similarity."""
        
        if not queries:
            return []
        
        # Embed all queries in batch
        embeddings = await asyncio.gather(*[
            self.embedder.aembed_query(q) for q in queries
        ])
        
        # Hierarchical clustering based on embedding similarity
        clusters = self._cluster_by_embeddings(queries, embeddings, threshold)
        
        # Generate gap reports per cluster
        gaps = []
        for cluster in clusters:
            gaps.append(KnowledgeGap(
                topic=self._extract_topic(cluster),
                related_queries=cluster.queries[:5],  # top 5
                frequency=len(cluster.queries),
                suggested_action=self._suggest_action(cluster),
                embedding_centroid=cluster.centroid  # for future search
            ))
        
        return sorted(gaps, key=lambda g: g.frequency, reverse=True)[:10]
    
    def _cluster_by_embeddings(self, queries, embeddings, threshold):
        """Online clustering: each query assigned to nearest cluster or new cluster."""
        clusters = []
        for q, emb in zip(queries, embeddings):
            best_cluster = None
            best_sim = 0
            
            for cluster in clusters:
                sim = cosine_similarity(emb, cluster.centroid)
                if sim > best_sim:
                    best_sim = sim
                    best_cluster = cluster
            
            if best_cluster is not None and best_sim >= threshold:
                best_cluster.add(q, emb)
            else:
                clusters.append(QueryCluster(q, emb))
        
        return clusters
```

### Phase 2: Performance Optimization (Days 3-4)

**2.1 Add metric caching**:
```python
class AnalyticsCache:
    def __init__(self, redis: Redis):
        self.redis = redis
    
    async def get_dashboard(self, org_id: UUID) -> dict | None:
        key = f"analytics:dashboard:{org_id}"
        data = await self.redis.get(key)
        if data:
            self.redis.expire(key, 300)  # refresh TTL on access
            return json.loads(data)
        return None
    
    async def set_dashboard(self, org_id: UUID, metrics: dict):
        key = f"analytics:dashboard:{org_id}"
        await self.redis.setex(key, 300, json.dumps(metrics, default=str))  # 5min TTL
    
    async def invalidate(self, org_id: UUID):
        """Invalidate on new query log entry."""
        key = f"analytics:dashboard:{org_id}"
        await self.redis.delete(key)
```

**2.2 Add materialized view for slow metrics** — Pre-compute heavy queries:
```sql
-- Run on Celery schedule (e.g. every 15 minutes)
CREATE MATERIALIZED VIEW IF NOT EXISTS analytics_query_stats AS
SELECT 
    organization_id,
    date_trunc('hour', created_at) AS hour,
    COUNT(*) AS query_count,
    COUNT(*) FILTER (WHERE result_count = 0) AS zero_result_count,
    AVG(response_time_ms) AS avg_response_time,
    ...
FROM search_query_logs
WHERE created_at > NOW() - INTERVAL '30 days'
GROUP BY organization_id, date_trunc('hour', created_at)
WITH DATA;

-- Refresh
REFRESH MATERIALIZED VIEW CONCURRENTLY analytics_query_stats;
```

### Phase 3: Configurability & Extensions (Days 5-6)

**3.1 Make time windows configurable**:
```python
class AnalyticsConfig(BaseModel):
    query_window_days: int = 30
    connector_window_days: int = 7
    entity_growth_weeks: int = 8
    decision_velocity_weeks: int = 8
    gap_threshold: float = 0.7
    gap_max_results: int = 10
    dashboard_cache_ttl: int = 300
    
    # Per-org overrides from DB
    @classmethod
    async def for_org(cls, org_id: UUID) -> "AnalyticsConfig":
        org_config = await analytics_config_repo.get(org_id)
        if org_config:
            return cls(**org_config.config)
        return cls()
```

**3.2 Add trend detection**:
```python
async def get_trends(self, org_id: UUID, days: int = 30) -> AnalyticsTrends:
    """Detect trends: rising queries, declining entities, etc."""
    
    # Week-over-week query volume comparison
    this_week = await self._get_weekly_query_counts(org_id, 0)
    last_week = await self._get_weekly_query_counts(org_id, 1)
    
    trending_up = []
    for query, count in this_week.items():
        if count > last_week.get(query, 0) * 1.5:  # 50% increase
            trending_up.append({"query": query, "growth_pct": (count / last_week[query] - 1) * 100})
    
    return AnalyticsTrends(
        rising_queries=sorted(trending_up, key=lambda x: x["growth_pct"], reverse=True)[:10],
        ... 
    )
```

---

## Cost Optimization Strategy

| Technique | Savings | Implementation |
|-----------|---------|----------------|
| **Dashboard cache (5min)** | 95% fewer DB queries | Redis cache with 300s TTL |
| **Materialized views** | 99% cheaper than live aggregates | Pre-computed, refreshed every 15min |
| **Embedding-based gap detection** | More accurate, same cost | One embed call per query vs current BoW (which is free) |
| **Configurable windows** | Right-size queries | Don't scan 30 days when 7 is enough |

---

## Verification Criteria

- [ ] Knowledge gap detection uses embedding similarity, not bag-of-words cosine
- [ ] Dashboard metrics cached in Redis with 5min TTL, invalidated on new queries
- [ ] Materialized view for heavy aggregate queries (refreshed every 15min on Celery)
- [ ] All time windows configurable via `AnalyticsConfig`
- [ ] Gap similarity threshold configurable
- [ ] Trend detection: rising/falling queries and entities week-over-week
- [ ] `asyncio.CancelledError` not caught in blanket `except Exception` blocks
