# Plan 19: Search Route — Production-Quality Improvement

## Current State Analysis

The Search Route API layer provides the `/api/v1/search/` endpoints: `/ask`, `/ask/stream`, `/suggest`, `/related`. Orchestrates between Query Reasoning (Plan 02) and RAG Retrieval (Plan 16) layers.

### File
- **`backend/app/api/routes/v1/search.py`** — 465 lines

### Architecture
```
POST /search/ask → mode switch → retrieve → synthesize → respond
  SIMPLE: retrieval.retrieve() → AnswerSynthesizer.synthesize()
  HYBRID: HybridSearchService → AnswerSynthesizer.synthesize()
  MULTI_HOP: MultiHopRetriever → AnswerSynthesizer.synthesize()

POST /search/ask/stream → same but SSE streaming (NO MULTI_HOP)
GET /search/suggest → embed → Qdrant entities → DB fallback
POST /search/related → Qdrant scroll → vector avg → vector search → KG traversal → fusion
```

### Critical Gaps

| # | Gap | File:Line | Impact |
|---|-----|-----------|--------|
| 1 | **Stream endpoint missing MULTI_HOP** — `/search/ask/stream` only supports SIMPLE and HYBRID | `search.py:152-160` | API inconsistency — MULTI_HOP queries can't stream |
| 2 | **Manual for-loop vector averaging** — `search.py:309-311` uses Python loop for vector dimensions | `search.py:309-311` | Slow for 1536d+ vectors |
| 3 | **Synchronous `embed_query`** in async endpoint | `search.py:220` | Blocks event loop |
| 4 | **Inconsistent logger usage** — `logging.getLogger(__name__).warning()` vs module-level `logger` | `search.py:295, 333` | Some logs use wrong pattern |
| 5 | **No query cost tracking** — no token/API cost per search request | — | Cost visibility gap |
| 6 | **No query guardrails** — no length limits, rate limiting, complexity budget | — | Abuse potential |
| 7 | **No user feedback collection** — no endpoint to rate search results | — | Can't measure quality |
| 8 | **No result diversity** — no MMR or dedup within results | — | Top results may be near-duplicate chunks |

---

## Production Target State

| Dimension | Target |
|-----------|--------|
| **Completeness** | All 3 modes (SIMPLE, HYBRID, MULTI_HOP) supported in both ask and ask/stream |
| **Performance** | Vector averaging uses numpy; all embedding calls async |
| **Observability** | Per-query cost tracking; Prometheus metrics for search volume, latency, mode distribution |
| **Quality** | User feedback endpoint; MMR diversity; query guardrails |
| **Reliability** | Consistent logging; graceful degradation on upstream failures |

---

## Implementation Plan

### Phase 1: Fix API Inconsistencies (Days 1-2)

**1.1 Add MULTI_HOP to stream endpoint** — `search.py:152-160`:
```python
@router.post("/ask/stream")
async def ask_stream(request: SearchRequest, ...):
    if request.mode == SearchMode.MULTI_HOP:
        # Stream multi-hop results
        results = await multi_hop.search(request.query, request.collection)
        
        # Stream each sub-question's contribution
        for sub_q, sub_results in results.sub_questions.items():
            yield f"data: {json.dumps({'type': 'sub_question', 'query': sub_q, 'result_count': len(sub_results)})}\n\n"
        
        # Stream final synthesis
        async for event in synthesizer.synthesize_stream(
            query=request.query, results=results.final_results,
            graph_context=graph_context
        ):
            yield event
    elif request.mode == SearchMode.HYBRID:
        # Existing hybrid streaming logic
        ...
    elif request.mode == SearchMode.SIMPLE:
        # Existing simple streaming logic
        ...
```

**1.2 Fix vector averaging** — Use numpy:
```python
# Before: manual for-loop (search.py:309-311)
avg_vec = [0.0] * vec_len
for vec in vectors:
    for i in range(vec_len):
        avg_vec[i] += vec[i]

# After: numpy (faster, cleaner)
import numpy as np

avg_vec = np.mean(vectors, axis=0).tolist()
```

**1.3 Fix synchronous `embed_query`** — `search.py:220`:
```python
# Before
query_emb = await asyncio.to_thread(self.embedder.embed_query, q)
# After (once embedder is async)
query_emb = await self.embedder.aembed_query(q)
```

**1.4 Fix inconsistent logging**:
```python
# Before
logging.getLogger(__name__).warning(f"Failed to find related documents")
# After
logger.warning("Failed to find related documents")
```

### Phase 2: Query Guardrails & Diversity (Days 3-4)

**2.1 Add query guardrails middleware**:
```python
class SearchGuardrails:
    """Validate search requests before processing."""
    
    MAX_QUERY_LENGTH = 500
    MAX_TOPK = 50
    
    async def validate(self, request: SearchRequest, user: User) -> SearchValidation:
        errors = []
        
        if len(request.query) > self.MAX_QUERY_LENGTH:
            errors.append(f"Query too long (max {self.MAX_QUERY_LENGTH} characters)")
        
        if request.top_k and request.top_k > self.MAX_TOPK:
            errors.append(f"top_k too large (max {self.MAX_TOPK})")
        
        # Rate limiting
        rate_key = f"search:rate:{user.id}"
        recent_count = await redis.get(rate_key)
        if recent_count and int(recent_count) > 60:  # 60 queries/min
            errors.append("Rate limit exceeded")
        
        if errors:
            return SearchValidation(valid=False, errors=errors)
        
        return SearchValidation(valid=True)
```

**2.2 Add MMR diversity to results**:
```python
# In AnswerSynthesizer.synthesize() — add diversity step
async def _apply_mmr(self, query_vec: list[float], results: list[SearchResult],
                      lambda_param: float = 0.7, top_k: int = 10) -> list[SearchResult]:
    """Apply Maximum Marginal Relevance for diversity."""
    if len(results) <= top_k:
        return results
    
    selected_idx = []
    remaining = list(range(len(results)))
    
    # Get vectors for all results
    result_vecs = [r.metadata.get("vector") for r in results]
    
    while len(selected_idx) < top_k and remaining:
        mmr_scores = []
        for i in remaining:
            rel_score = cosine_similarity(query_vec, result_vecs[i]) if result_vecs[i] else 0.5
            if selected_idx:
                diversity = max(
                    cosine_similarity(result_vecs[i], result_vecs[j])
                    for j in selected_idx
                ) if all(result_vecs[j] is not None for j in selected_idx) else 0
            else:
                diversity = 0
            mmr_scores.append(lambda_param * rel_score - (1 - lambda_param) * diversity)
        
        best_idx = remaining[np.argmax(mmr_scores)]
        selected_idx.append(best_idx)
        remaining.remove(best_idx)
    
    return [results[i] for i in selected_idx]
```

### Phase 3: Observability & Cost Tracking (Days 5-6)

**3.1 Add per-query cost tracking**:
```python
class SearchCostTracker:
    """Track costs incurred during a search request."""
    
    def __init__(self):
        self.metrics = {
            "embedding_calls": 0,
            "embedding_tokens": 0,
            "llm_calls": 0,
            "llm_input_tokens": 0,
            "llm_output_tokens": 0,
            "qdrant_points_scanned": 0,
            "qdrant_collections_queried": set(),
        }
    
    def record_embedding(self, tokens: int):
        self.metrics["embedding_calls"] += 1
        self.metrics["embedding_tokens"] += tokens
    
    def record_llm(self, input_tokens: int, output_tokens: int):
        self.metrics["llm_calls"] += 1
        self.metrics["llm_input_tokens"] += input_tokens
        self.metrics["llm_output_tokens"] += output_tokens
    
    def record_qdrant(self, collection: str, points_scanned: int):
        self.metrics["qdrant_collections_queried"].add(collection)
        self.metrics["qdrant_points_scanned"] += points_scanned
    
    async def persist(self, db: AsyncSession, org_id: UUID, query_id: UUID):
        """Store cost metrics for this query."""
        estimated_cost = (
            self.metrics["llm_input_tokens"] * 0.000003 +  # $3/M tokens
            self.metrics["llm_output_tokens"] * 0.000015 +  # $15/M tokens
            self.metrics["embedding_tokens"] * 0.0000001 +  # $0.1/M tokens
            self.metrics["qdrant_points_scanned"] * 0.000001  # $1/M points
        )
        
        await search_cost_repo.create(SearchCost(
            query_id=query_id,
            organization_id=org_id,
            estimated_cost_usd=round(estimated_cost, 6),
            **self.metrics
        ))
        
        METRIC_SEARCH_COST_USD.labels(org_id=str(org_id)).observe(estimated_cost)
```

**3.2 Wire Prometheus metrics**:
```python
METRIC_SEARCH_REQUESTS = Counter(
    "synapse_search_requests_total",
    "Search requests by mode and status", ["mode", "status"]
)
METRIC_SEARCH_LATENCY = Histogram(
    "synapse_search_latency_seconds",
    "Search latency by mode", ["mode"],
    buckets=[0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30]
)
METRIC_SEARCH_COST_USD = Histogram(
    "synapse_search_cost_usd",
    "Estimated cost per search request", buckets=[0.0001, 0.001, 0.01, 0.1]
)
METRIC_SEARCH_SUGGEST_LATENCY = Histogram(
    "synapse_search_suggest_latency_seconds",
    "Suggest endpoint latency", buckets=[0.05, 0.1, 0.25, 0.5, 1]
)

# In each endpoint:
METRIC_SEARCH_REQUESTS.labels(mode=request.mode.value, status="started").inc()
start = time.monotonic()
try:
    result = await _process_search(request, ...)
    METRIC_SEARCH_LATENCY.labels(mode=request.mode.value).observe(time.monotonic() - start)
    METRIC_SEARCH_REQUESTS.labels(mode=request.mode.value, status="success").inc()
except Exception:
    METRIC_SEARCH_REQUESTS.labels(mode=request.mode.value, status="error").inc()
    raise
```

### Phase 4: User Feedback (Days 7-8)

**4.1 Add search feedback endpoint**:
```python
@router.post("/feedback")
async def submit_search_feedback(
    feedback: SearchFeedbackRequest,
    user: CurrentUser,
    db: DBSession
):
    """Submit feedback on a search result."""
    
    await search_feedback_repo.create(SearchFeedback(
        query_id=feedback.query_id,
        user_id=user.id,
        rating=feedback.rating,  # 1-5
        helpful=feedback.helpful,
        selected_citation=feedback.selected_citation,
        comment=feedback.comment
    ))
    
    # Analytics pipeline
    METRIC_SEARCH_FEEDBACK.labels(rating=str(feedback.rating)).inc()
    
    if feedback.rating and feedback.rating <= 2:
        await _flag_low_rating_query(feedback.query_id, feedback.rating)
    
    return {"status": "ok"}

class SearchFeedbackRequest(BaseModel):
    query_id: UUID
    rating: int = Field(ge=1, le=5)
    helpful: bool = True
    selected_citation: int | None = None  # Which citation was clicked
    comment: str = ""
```

**4.2 Learn from feedback** — Track low-quality queries:
```python
async def _flag_low_rating_query(query_id: UUID, rating: int):
    """Flag queries with low ratings for manual review."""
    
    query = await search_log_repo.get(query_id)
    if not query:
        return
    
    await analytics_service.record_knowledge_gap(
        query.organization_id,
        query.query_text,
        reason=f"user_rating_{rating}"
    )
    
    logger.warning(f"Low-rated search query {query_id}: '{query.query_text[:100]}' (rating={rating})")
```

---

## Cost Optimization Strategy

| Technique | Savings | Implementation |
|-----------|---------|----------------|
| **MULTI_HOP streaming** | Better UX at same cost | Stream sub-questions + synthesis progress |
| **Numpy vector ops** | 10x faster | Replace for-loops with numpy.mean |
| **Query guardrails** | Prevents abuse costs | Rate limit 60/min, max 500 chars |
| **Cost tracking per query** | Cost visibility | Every query's cost logged for analysis |
| **Search feedback** | Quality improvement data | Identify queries that need better answers |

---

## Verification Criteria

- [ ] `/search/ask/stream` supports MULTI_HOP mode with sub-question streaming
- [ ] Vector averaging uses `numpy.mean()` instead of manual for-loop
- [ ] All `embed_query` calls in async endpoints use `await` (not sync)
- [ ] All logging uses module-level `logger`, not `logging.getLogger()` ad-hoc
- [ ] Query guardrails enforce: max 500 chars query, max 50 top_k, 60 queries/min rate limit
- [ ] MMR diversity step active in result post-processing (lambda=0.7, top_k=10)
- [ ] Search feedback endpoint accepts rating, helpful, selected_citation, comment
- [ ] Low-rated queries (1-2) flagged as knowledge gaps
- [ ] Cost per query tracked: embedding calls, LLM tokens, Qdrant points scanned
- [ ] All 4 Prometheus metrics wired: `synapse_search_requests_total`, `synapse_search_latency_seconds`, `synapse_search_cost_usd`, `synapse_search_feedback_total`
- [ ] `asyncio.CancelledError` not caught in blanket `except Exception` blocks
