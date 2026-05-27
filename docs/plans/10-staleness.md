# Plan 10: Staleness Agent — Production-Quality Improvement

## Current State Analysis

The StalenessAgent is a standalone class (not LangGraph) that scores documents and entities for staleness using a purely algorithmic composite formula (no LLM calls). Reports results to a review queue.

### Files
| File | Lines | Role |
|------|-------|------|
| `backend/app/services/agents/staleness.py` | 322 | StalenessAgent with scoring + review queue |
| `backend/app/services/staleness_service.py` | 141 | StalenessReview CRUD |
| `backend/app/db/models/staleness.py` | 69 | StalenessReview model |
| `backend/app/worker/tasks/agent_tasks.py` | (relevant) | Celery wrapper with `staleness_check_all`, `staleness_check` |

### Critical Gaps

| # | Gap | File:Line | Impact |
|---|-----|-----------|--------|
| 1 | **Staleness scoring logic DUPLICATED** — identical `compute_staleness_score()` in both `staleness.py:48-67` and `consolidation.py:77-95` | Both files | Changes must be synced |
| 2 | **No Prometheus metrics** wired — `staleness_score_gauge` defined in `metrics.py:83-87` but never used | — | No staleness observability |
| 3 | **No Pagination** in batch processing — `limit=100` offet starts at 0 each time | `staleness.py:122, 196` | Only processes first 100 items |
| 4 | **No caching** — scores recomputed for every check | — | Redundant computation |
| 5 | **No streaming** — blocking method, no progress events | — | Ops can't see progress |
| 6 | **No scheduling configuration** — staleness interval hardcoded in beat schedule | `celery_app.py` | Not configurable per org |

---

## Production Target State

| Dimension | Target |
|-----------|--------|
| **Maintainability** | Single `compute_staleness_score()` shared by staleness agent and consolidation agent |
| **Observability** | Staleness scores tracked in Prometheus gauge; review queue count monitored |
| **Scalability** | True pagination (offset-based) processes ALL items, not just first 100 |
| **Configurability** | Per-org staleness thresholds; per-org scheduling intervals |
| **Efficiency** | Score caching with TTL; skip recently-checked items |

---

## Implementation Plan

### Phase 1: Fix Critical Gaps (Days 1-2)

**1.1 Extract shared staleness utility** — Move to `backend/app/services/utils/staleness.py`:
```python
# Shared module — imported by both consolidation.py and staleness.py

STALE_THRESHOLD_DAYS = 180

def compute_staleness_score(
    days_since_update: float,
    access_frequency: float = 0,
    relationship_count: int = 0,
    is_orphan: bool = False,
    content_type: str = "document"
) -> float:
    """Compute composite staleness score (0-100)."""
    age_score = min(100, days_since_update / STALE_THRESHOLD_DAYS * 100)
    access_score = max(0, 100 - (access_frequency or 0) * 20)
    rel_score = max(0, 100 - relationship_count * 10)
    orphan_penalty = 30 if is_orphan else 0
    
    weights = {"age": 0.4, "access": 0.25, "relationships": 0.2, "orphan": 0.15}
    return (
        age_score * weights["age"] +
        access_score * weights["access"] +
        rel_score * weights["relationships"] +
        orphan_penalty * weights["orphan"]
    )

# In staleness.py:
from app.services.utils.staleness import compute_staleness_score, STALE_THRESHOLD_DAYS

# In consolidation.py:
from app.services.utils.staleness import compute_staleness_score
```

**1.2 Fix pagination** — Use true offset-based pagination:
```python
async def check_org(self, org_id: UUID, db: AsyncSession) -> dict:
    """Check staleness with proper pagination."""
    
    # Documents — process in batches with offset
    doc_offset = 0
    DOC_BATCH = 100
    total_docs_processed = 0
    
    while True:
        docs = await self.doc_repo.get_staleness_candidates(
            org_id, limit=DOC_BATCH, offset=doc_offset
        )
        if not docs:
            break
        
        for doc in docs:
            score = compute_staleness_score(
                days_since_update=(datetime.now(UTC) - doc.updated_at).days,
                access_frequency=doc.access_count,
                ...
            )
            # Create/update review
            ...
        
        doc_offset += DOC_BATCH
        total_docs_processed += len(docs)
    
    # Entities — same pattern
    entity_offset = 0
    ENTITY_BATCH = 100
    
    while True:
        entities = await self.entity_repo.get_staleness_candidates(
            org_id, limit=ENTITY_BATCH, offset=entity_offset
        )
        if not entities:
            break
        
        for entity in entities:
            score = compute_staleness_score(
                days_since_update=(datetime.now(UTC) - entity.updated_at).days,
                ...
            )
            ...
        
        entity_offset += ENTITY_BATCH
```

### Phase 2: Observability & Monitoring (Days 3-4)

**2.1 Wire Prometheus metrics**:
```python
# In check_org():
METRIC_STALENESS_SCORE.labels(type="document").observe(doc_score)
METRIC_STALENESS_SCORE.labels(type="entity").observe(entity_score)

METRIC_STALENESS_CHECKS.labels(type="document", status="flagged").inc() if score > 50
METRIC_STALENESS_CHECKS.labels(type="document", status="ok").inc() if score <= 50

# At end of check_org():
METRIC_STALENESS_DURATION.observe(time.monotonic() - start)
```

**2.2 Add logging of score distribution per org**:
```python
# Log distribution for dashboards
score_buckets = {"0-20": 0, "21-40": 0, "41-60": 0, "61-80": 0, "81-100": 0}
for score in all_scores:
    if score <= 20: score_buckets["0-20"] += 1
    elif score <= 40: score_buckets["21-40"] += 1
    ...
logger.info(f"Staleness distribution for org {org_id}: {score_buckets}")
```

### Phase 3: Caching & Configuration (Days 5-6)

**3.1 Add score caching** — Skip items checked within last N hours:
```python
class StalenessCache:
    async def was_checked_recently(self, org_id: UUID, item_id: UUID, 
                                    item_type: str, within_hours: int = 24) -> bool:
        key = f"staleness:checked:{org_id}:{item_type}:{item_id}"
        return await self.redis.exists(key)
    
    async def mark_checked(self, org_id: UUID, item_id: UUID, item_type: str, 
                            ttl_hours: int = 24):
        key = f"staleness:checked:{org_id}:{item_type}:{item_id}"
        await self.redis.setex(key, ttl_hours * 3600, "1")
```

**3.2 Make thresholds configurable per org**:
```python
class StalenessConfig(BaseModel):
    stale_threshold_days: int = 180
    batch_size: int = 100
    score_weights: dict[str, float] = {
        "age": 0.4, "access": 0.25, "relationships": 0.2, "orphan": 0.15
    }
    flag_threshold: float = 50.0  # Score above this = flag for review
    cache_hours: int = 24  # Skip recheck within this window

# In staleness.py:
class StalenessAgent:
    def __init__(self, ..., config: StalenessConfig | None = None):
        self.config = config or StalenessConfig()
```

---

## Cost Optimization Strategy

| Technique | Savings | Implementation |
|-----------|---------|----------------|
| **No LLM calls** | 100% cheaper than agent alternatives | Purely algorithmic — zero API costs |
| **Score caching** | 80% skip rate for daily checks | Skip items checked within last 24h |
| **True pagination** | 100% coverage | Process ALL items, not just first 100 |
| **Shared utility** | Dev time savings | Single `compute_staleness_score` maintained |

---

## Verification Criteria

- [ ] `compute_staleness_score()` in `app/services/utils/staleness.py`, imported by both agents
- [ ] Duplicate implementation removed from `consolidation.py`
- [ ] Pagination uses offset-based loop (processes ALL items, not first batch only)
- [ ] Prometheus metrics wired: `synapse_staleness_score`, `synapse_staleness_duration_seconds`, `synapse_staleness_checks_total`
- [ ] Staleness cache prevents redundant scoring within configurable window
- [ ] Configurable thresholds and weights via `StalenessConfig`
- [ ] Score distribution logged per org for dashboard use
- [ ] `asyncio.CancelledError` not caught in blanket `except Exception` blocks
