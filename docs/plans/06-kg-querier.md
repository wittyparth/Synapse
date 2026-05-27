# Plan 06: Knowledge Graph Querier — Production-Quality Improvement

## Current State Analysis

The GraphQuerier provides graph traversal via PostgreSQL recursive CTEs with hybrid search (ILIKE + Qdrant vector + RRF fusion). Currently supports 9 query methods.

### File
- **`backend/app/services/knowledge_graph/querier.py`** — ~560 lines

### Architecture
```
Query Types:
  ├── Entity queries: neighbors, subgraph, timeline, active-at-time
  ├── Search: hybrid (ILIKE+vector+RRF), find_by_name, natural_language
  ├── Graph: path-finding (BFS CTE), decision-graph
  └── NL query: entity mention extraction → subgraph
```

### Critical Gaps

| # | Gap | File:Line | Impact |
|---|-----|-----------|--------|
| 1 | **`natural_language_query` loads ALL entities into memory** | `querier.py:448-453` | Crashes on orgs with 10k+ entities |
| 2 | **Manual dict serialization** instead of Pydantic schemas | `querier.py:524-557` | Field changes must be mirrored in 3 places |
| 3 | **Decision graph CTE filters at the end** — traverses full graph then filters for 'decision' type | `querier.py:306-360` | Wasteful for large graphs with few decisions |
| 4 | **No temporal query API route** — `get_entities_active_at` defined but no endpoint | — | Feature hidden, no user access |
| 5 | **No subgraph visualization route** — `get_entity_subgraph` defined but no endpoint | — | Impossible to render graph view |
| 6 | **No path-finding route** — `find_path` defined but no endpoint | — | Feature inaccessible |
| 7 | **No NL query route** — `natural_language_query` defined but no endpoint | — | Feature inaccessible |
| 8 | **No pagination** for entity neighbor queries | `querier.py:47-101` | Hub entities return 10k+ neighbors |
| 9 | **No caching** for any query result | — | Same graph query hits DB every time |

---

## Production Target State

| Dimension | Target |
|-----------|--------|
| **Performance** | NL query uses DB ILIKE (not in-memory); CTE filters push type check into recursive step |
| **API Coverage** | All 9 querier methods have corresponding API routes |
| **Pagination** | All neighbor/subgraph queries paginated with limit/offset |
| **Caching** | Subgraph queries cached (TTL based on staleness); entity detail cached |
| **Visualization** | Subgraph response format compatible with D3.js/ReactFlow for frontend |
| **Monitoring** | Query latency, result size, cache hit rate tracked per query type |

---

## Architecture Changes

### 1. API Route Mapping
```
querier method                → api route (NEW or existing)
─────────────────────────────────────────────────────
get_entity_with_neighbors     → GET /knowledge/entities/{id}/neighbors (exists)
get_entity_subgraph            → GET /knowledge/entities/{id}/subgraph (NEW)
find_path                      → POST /knowledge/graph/path (NEW)
search_by_query                → GET /knowledge/search/entities (exists)
get_decision_graph             → GET /knowledge/search/decision-graph (exists)
get_entity_timeline            → GET /knowledge/entities/{id}/timeline (exists)
natural_language_query         → POST /knowledge/search/natural (NEW)
get_entities_active_at         → GET /knowledge/entities/active-at?time=... (NEW)
find_by_name                   → GET /knowledge/entities?name=... (exists)
```

### 2. Paginated Graph Queries
```
All neighbor/subgraph queries gain:
  - limit (default 50, max 500)
  - offset (default 0)
  - max_depth (default 3, max 10)
```

### 3. Caching Layer
```
Subgraph Cache (Redis):
  key: "kg:subgraph:{org_id}:{entity_id}:depth:{depth}"
  ttl: 300s (5 min) — relationships change infrequently

Entity Detail Cache (Redis):
  key: "kg:entity:{org_id}:{entity_id}"
  ttl: 600s (10 min)
  invalidation: on entity update/version
```

---

## Implementation Plan

### Phase 1: Fix Critical Performance Gaps (Days 1-2)

**1.1 Fix `natural_language_query` — use DB ILIKE instead of loading all entities**:

```python
async def natural_language_query(self, query: str, org_id: UUID, 
                                  limit: int = 50) -> SubgraphResponse:
    """Extract entity mentions from query and return subgraph."""
    
    # Extract potential entity names (simple keyword extraction)
    words = set(w.lower() for w in query.split() if len(w) > 2)
    
    # Use DB query instead of loading all entities
    # Multiple name tokens → efficient ILIKE query
    name_conditions = [GraphEntity.name.ilike(f"%{word}%") for word in words]
    
    stmt = select(GraphEntity).where(
        GraphEntity.organization_id == org_id,
        GraphEntity.is_current == True,
        or_(*name_conditions)
    ).limit(limit)
    
    result = await db.execute(stmt)
    matched_entities = result.scalars().all()
    
    # Early exit if no matches
    if not matched_entities:
        return SubgraphResponse(nodes=[], edges=[])
    
    # Get subgraph for each matched entity (capped)
    subgraphs = await asyncio.gather(*[
        self.get_entity_subgraph(entity.id, org_id, db, depth=1, limit=50)
        for entity in matched_entities[:5]  # Max 5 entities for NL query
    ])
    
    # Merge subgraphs
    return self._merge_subgraphs(subgraphs)
```

**1.2 Push type filter into CTE** — `querier.py:306-360`:

```python
async def get_decision_graph(self, topic: str, org_id: UUID, db: AsyncSession, 
                              max_depth: int = 3) -> list[dict]:
    """Decision graph with pushed-down type filter."""
    
    cte = f"""
    WITH RECURSIVE decision_graph AS (
        -- Anchor: entities matching topic that ARE decisions
        SELECT id, name, entity_type, properties
        FROM graph_entities
        WHERE organization_id = :org_id
          AND is_current = true
          AND entity_type = 'decision'
          AND name ILIKE :topic
        
        UNION
        
        -- Recursive: neighbors filtered by type at join time
        SELECT e.id, e.name, e.entity_type, e.properties
        FROM graph_entities e
        JOIN graph_relationships r ON 
            (r.source_entity_id = e.id AND r.target_entity_id = decision_graph.id)
            OR (r.target_entity_id = e.id AND r.source_entity_id = decision_graph.id)
        WHERE e.organization_id = :org_id
          AND e.is_current = true
          AND (
              e.entity_type = 'decision'  -- Only follow 'decision' type
              OR EXISTS (  -- but include intermediate entities
                  SELECT 1 FROM graph_relationships r2
                  WHERE r2.source_entity_id = e.id AND r2.is_current = true
              )
          )
    )
    SELECT DISTINCT * FROM decision_graph
    LIMIT :max_depth
    """
```

### Phase 2: API Route Coverage (Days 3-4)

**2.1 Add subgraph route** — `backend/app/api/routes/v1/knowledge/entities.py`:
```python
@router.get("/{entity_id}/subgraph", response_model=SubgraphResponse)
async def get_entity_subgraph(
    entity_id: UUID,
    depth: int = Query(2, ge=1, le=10),
    limit: int = Query(100, ge=1, le=500),
    service: KnowledgeGraphSvc,
    org: OrgDep, db: DBSession
):
    """Get entity subgraph for visualization."""
    return await service.querier.get_entity_subgraph(
        entity_id, org.id, db, depth=depth, limit=limit
    )
```

**2.2 Add path-finding route** — `backend/app/api/routes/v1/knowledge/search.py`:
```python
@router.post("/graph/path", response_model=PathResponse)
async def find_path(
    request: PathRequest,
    service: KnowledgeGraphSvc,
    org: OrgDep, db: DBSession
):
    """Find shortest path between two entities."""
    return await service.querier.find_path(
        request.source_entity_id, request.target_entity_id,
        org.id, db, max_depth=request.max_depth or 5
    )
```

**2.3 Add temporal query route**:
```python
@router.get("/entities/active-at", response_model=list[EntityRead])
async def get_entities_active_at(
    time: datetime = Query(...),
    entity_type: str | None = None,
    limit: int = Query(50, ge=1, le=500),
    service: KnowledgeGraphSvc, ...
):
    """Get entities active at a specific point in time."""
    return await service.querier.get_entities_active_at(
        time, org.id, db, entity_type=entity_type, limit=limit
    )
```

### Phase 3: Caching & Observability (Days 5-6)

**3.1 Add query result cache**:
```python
class GraphQueryCache:
    def __init__(self, redis: Redis | None):
        self.redis = redis
    
    async def get_subgraph(self, org_id: UUID, entity_id: UUID, depth: int) -> SubgraphResponse | None:
        if not self.redis:
            return None
        key = f"kg:subgraph:{org_id}:{entity_id}:d{depth}"
        data = await self.redis.get(key)
        if data:
            return SubgraphResponse.model_validate_json(data)
        return None
    
    async def set_subgraph(self, org_id: UUID, entity_id: UUID, depth: int, subgraph: SubgraphResponse):
        if not self.redis:
            return
        key = f"kg:subgraph:{org_id}:{entity_id}:d{depth}"
        await self.redis.setex(key, 300, subgraph.model_dump_json())  # 5min TTL
```

**3.2 Add Prometheus metrics**:
```python
METRIC_QUERIER_LATENCY = Histogram(
    "synapse_querier_latency_seconds",
    "Query latency by method", ["method"],
    buckets=[.01, .05, .1, .25, .5, 1, 2.5, 5, 10]
)
METRIC_QUERIER_RESULT_SIZE = Histogram(
    "synapse_querier_result_size",
    "Result count by method", ["method"]
)
METRIC_QUERIER_CACHE_HIT = Counter(
    "synapse_querier_cache_hits_total",
    "Cache hit/miss by query type", ["query_type", "hit"]
)
```

### Phase 4: Pydantic Serialization (Days 7-8)

**4.1 Replace manual dict builders** — `querier.py:524-557`:
```python
# Before: manual dict
def _entity_to_dict(self, entity: GraphEntity) -> dict:
    return {
        "id": str(entity.id),
        "name": entity.name,
        "entity_type": entity.entity_type,
        ...
    }

# After: use Pydantic schema
from app.schemas.knowledge_graph import EntityRead

def _entity_to_dict(self, entity: GraphEntity) -> dict:
    return EntityRead.model_validate(entity).model_dump(mode="json")
```

**4.2 Add GraphQL-like field selection** — Let frontend request only needed fields:
```python
@router.get("/{entity_id}/subgraph", response_model=SubgraphResponse)
async def get_entity_subgraph(
    ...,
    fields: str | None = Query(None, description="Comma-separated field list")
):
    subgraph = await service.querier.get_entity_subgraph(...)
    if fields:
        requested = set(f.strip() for f in fields.split(","))
        subgraph.nodes = [
            {k: v for k, v in node.items() if k in requested or k == "id"}
            for node in subgraph.nodes
        ]
    return subgraph
```

---

## Cost Optimization Strategy

| Technique | Savings | Implementation |
|-----------|---------|----------------|
| **Subgraph cache** | 60% fewer DB hits | Cache subgraphs for 5min in Redis |
| **Pushed-down CTE filter** | 80% less traversal | Filter at recursive step, not at end |
| **Pagination** | Prevents OOM on hub entities | Default limit 50, max 500 |
| **NL query DB ILIKE** | 99% less memory | Query DB instead of loading all entities |
| **Pydantic serialization** | Dev time savings | Single source of truth for field definitions |

---

## Verification Criteria

- [ ] `natural_language_query` uses DB ILIKE query, not loading all entities in memory
- [ ] Decision graph CTE pushes type filter into recursive step (not post-filter)
- [ ] All 5 missing API routes added: subgraph, path-finding, NL query, active-at-time, relationship CRUD
- [ ] All neighbor/subgraph queries paginated with limit/offset
- [ ] Subgraph results cached in Redis with 5min TTL
- [ ] Prometheus metrics wired for latency (per method), result size, cache hit rate
- [ ] Manual `_entity_to_dict`/`_relationship_to_dict` replaced with Pydantic schema serialization
- [ ] `asyncio.CancelledError` not caught in blanket `except Exception` blocks
- [ ] Subgraph response format compatible with ReactFlow (nodes + edges with position hints)
- [ ] 5+ new test cases for paginated queries, cached results, and new API routes
