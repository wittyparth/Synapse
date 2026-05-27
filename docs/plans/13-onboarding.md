# Plan 13: Onboarding Service — Production-Quality Improvement

## Current State Analysis

The OnboardingService generates role-based learning paths for new organization members. Uses LLM to identify user domain → generate steps with context → surface relevant documents. Standalone class with method pipeline.

### Files
| File | Lines | Role |
|------|-------|------|
| `backend/app/services/agents/onboarding.py` | 327 | OnboardingAgent with `generate_path()` and `ask()` |
| `backend/app/services/onboarding_service.py` | 111 | OnboardingPath CRUD/persistence |
| `backend/app/db/models/analytics.py` | (relevant) | OnboardingPath model |
| `backend/app/api/routes/v1/onboarding.py` | 109 | Onboarding path API |

### Critical Gaps

| # | Gap | File:Line | Impact |
|---|-----|-----------|--------|
| 1 | **Role detection via brittle keyword matching** — "product" in msg → PM, "designer" → Designer | `onboarding.py` constructor or inference | Misses nuanced roles; hardcoded mapping |
| 2 | **No streaming** for path generation — blocks 10-30s on first call | — | Poor UX — user waits without feedback |
| 3 | **No caching** — same user/role → same LLM call every time | — | Wasted cost |
| 4 | **RAG service instantiated per-call** — `get_retrieval_service_instance()` creates EmbeddingService + QdrantVectorStore + RerankService every time | `onboarding.py:52-66` | Connection pool thrashing |
| 5 | **No Prometheus metrics** wired — `onboarding_path_generation_seconds` exists in `metrics.py:132-136` | — | No observability |
| 6 | **Entity search by domain** uses sequential per-domain try/except | — | N*3 sequential calls instead of batch |
| 7 | **Domain extraction not cached** | `onboarding.py:92-107` | Redundant LLM calls for same user info |

---

## Production Target State

| Dimension | Target |
|-----------|--------|
| **UX** | Streaming path generation — tokens appear as generated |
| **Speed** | < 2s for cached users; < 8s for new users |
| **Cost** | Path cache (Redis, 7d TTL); retrieval singleton |
| **Accuracy** | LLM-based role detection from user info, not keyword matching |
| **Observability** | Path generation latency, steps per path, user satisfaction tracked |

---

## Implementation Plan

### Phase 1: Fix Critical Gaps (Days 1-2)

**1.1 Add streaming** — `generate_path_stream()`:
```python
async def generate_path_stream(self, user_info: str, org_id: UUID, 
                                db: AsyncSession) -> AsyncIterator[PathEvent]:
    """Stream path generation with per-step events."""
    
    yield PathEvent(type="starting", message="Identifying your domain...")
    
    # Domain identification
    domain = await self._identify_domain(user_info)
    yield PathEvent(type="domain_identified", domain=domain)
    
    # Entity search
    yield PathEvent(type="searching", message="Finding relevant entities...")
    entities = await self._search_relevant_entities(domain, org_id, db)
    yield PathEvent(type="entities_found", count=len(entities))
    
    # Generate steps
    yield PathEvent(type="generating_steps", message="Creating your learning path...")
    
    steps = await self._generate_steps(domain, entities, user_info)
    step_count = len(steps)
    
    for i, step in enumerate(steps):
        yield PathEvent(type="step_created", step=i+1, total=step_count, title=step.title)
        
        # Surface documents for this step
        step_docs = await self._surface_documents(step, org_id)
        step.documents = step_docs
        
        yield PathEvent(type="step_documents_found", step=i+1, doc_count=len(step_docs))
    
    yield PathEvent(type="complete", steps=[s.model_dump() for s in steps])
```

**1.2 Add caching layer**:
```python
class OnboardingCache:
    def __init__(self, redis: Redis):
        self.redis = redis
    
    async def get_path(self, org_id: UUID, user_id: UUID, role: str) -> OnboardingPath | None:
        key = f"onboarding:path:{org_id}:{user_id}:{md5(role)}"
        data = await self.redis.get(key)
        if data:
            return OnboardingPath.model_validate_json(data)
        return None
    
    async def set_path(self, org_id: UUID, user_id: UUID, role: str, path: OnboardingPath):
        key = f"onboarding:path:{org_id}:{user_id}:{md5(role)}"
        await self.redis.setex(key, 604800, path.model_dump_json())  # 7 day TTL
    
    async def get_domain(self, user_info_hash: str) -> str | None:
        # Cache domain identification (cheap LLM call to avoid)
        key = f"onboarding:domain:{user_info_hash}"
        return await self.redis.get(key)
    
    async def set_domain(self, user_info_hash: str, domain: str):
        key = f"onboarding:domain:{user_info_hash}"
        await self.redis.setex(key, 86400, domain)  # 24h TTL
```

**1.3 Add LLM-based role detection** — Replace keyword matching:
```python
async def _detect_role(self, user_info: str) -> RoleInfo:
    """Use LLM to detect role from user information."""
    prompt = f"""
    Based on the following user information, identify their most likely role:
    
    {user_info}
    
    Return a JSON object with:
    - role: one of [engineer, designer, product_manager, data_scientist, executive, other]
    - confidence: 0.0 to 1.0
    - suggested_domains: list of relevant knowledge domains
    """
    
    response = await self.llm.invoke(prompt)
    return RoleInfo.model_validate_json(response)
```

### Phase 2: Observability & Efficiency (Days 3-4)

**2.1 Wire Prometheus metrics**:
```python
METRIC_ONBOARDING_LATENCY = Histogram(
    "synapse_onboarding_path_generation_seconds",
    "Onboarding path generation latency",
    buckets=[1, 2, 5, 10, 20, 30, 60]
)
METRIC_ONBOARDING_STEPS = Histogram(
    "synapse_onboarding_steps_per_path",
    "Number of steps per onboarding path"
)
METRIC_ONBOARDING_CACHE_HIT = Counter(
    "synapse_onboarding_cache_hits_total",
    "Onboarding cache hit/miss", ["hit"]
)

# In generate_path():
cache_hit = cached_path is not None
METRIC_ONBOARDING_CACHE_HIT.labels(hit=str(cache_hit).lower()).inc()
if cache_hit:
    return cached_path

start = time.monotonic()
path = await self._do_generate_path(...)
METRIC_ONBOARDING_LATENCY.observe(time.monotonic() - start)
METRIC_ONBOARDING_STEPS.observe(len(path.steps))
```

**2.2 Fix RAG service instantiation** — Make retrieval service a singleton:
```python
class OnboardingAgent:
    def __init__(self, ..., retrieval: RetrievalServiceProtocol | None = None):
        self._retrieval = retrieval  # Inject from DI, don't create internally
        if self._retrieval is None:
            self._retrieval = get_retrieval_service_instance_singleton()  # cached
    
    async def _surface_documents(self, step, org_id):
        # Use injected retrieval — no per-call service creation
        return await self._retrieval.retrieve(
            step.title, f"org_{org_id}_documents", limit=3
        )
```

---

## Cost Optimization Strategy

| Technique | Savings | Implementation |
|-----------|---------|----------------|
| **Path cache (7d)** | 80% on repeat users | Redis keyed by (org_id, user_id, role_hash) |
| **Domain cache (24h)** | 90% on same domain | Skip LLM domain identification for cached domains |
| **Retrieval singleton** | Prevents connection leak | Single `RetrievalService` instance reused |
| **LLM role detection** | More accurate, same cost | One prompt instead of keyword guesswork |

---

## Verification Criteria

- [ ] Streaming path generation with per-step progress events
- [ ] Path cache (Redis, 7d TTL) returns cached paths for repeat users
- [ ] Domain identification cached per user_info hash
- [ ] LLM-based role detection replaces keyword matching
- [ ] `RetrievalService` is a singleton, not created per `generate_path()` call
- [ ] Prometheus metrics wired: `synapse_onboarding_path_generation_seconds`, `synapse_onboarding_steps_per_path`, `synapse_onboarding_cache_hits_total`
- [ ] Entity search uses batch query, not sequential per-domain calls
- [ ] `asyncio.CancelledError` not caught in blanket `except Exception` blocks
