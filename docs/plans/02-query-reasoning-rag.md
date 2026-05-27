# Plan 02: Query Reasoning & RAG Retrieval — Production-Quality Improvement

## Current State Analysis

Three distinct search paths exist: direct API search (`/api/v1/rag/search`), Query Reasoning search (`/api/v1/search/ask`), and Agent Tool (`search_knowledge_base`). The RAG pipeline has 38 cataloged issues (6 critical, 12 high, 12 medium, 8 low).

### Files
| File | Lines | Role |
|------|-------|------|
| `backend/app/services/query_reasoning.py` | 488 | Intent classification, HybridSearchService, MultiHopRetriever, AnswerSynthesizer, GraphEnhancedRetriever |
| `backend/app/rag/vectorstore.py` | 379 | QdrantVectorStore with prefetch+RRF hybrid search |
| `backend/app/rag/retrieval.py` | 469 | Multi-stage pipeline: hybrid search→rerank→filter→dedup→compress |
| `backend/app/rag/reranker.py` | 433 | CohereReranker + CrossEncoderReranker + RerankService |
| `backend/app/rag/embeddings.py` | 245 | OpenAI/Gemini/Ollama providers — all synchronous |
| `backend/app/rag/ingestion.py` | 199 | Parse→dedup→embed→store — O(n) dedup scan |
| `backend/app/api/routes/v1/search.py` | 465 | /search/ask (SIMPLE/HYBRID/MULTI_HOP), /search/ask/stream, /search/suggest, /search/related |
| `backend/app/rag/config.py` | 192 | RAGSettings, model dimension maps |
| `backend/app/api/deps.py` | 613 (relevant) | DI wiring with `graph_querier=None` bug |

### Critical Bugs

| # | Bug | File:Line | Impact |
|---|-----|-----------|--------|
| 1 | `graph_querier=None` | `deps.py:605-609` | GraphEnhancedRetriever crashes on use |
| 2 | `embed_query()` is synchronous | `vectorstore.py:287`, `embeddings.py:76-78` | Blocks event loop on every search |
| 3 | Protocol out of sync | `query_reasoning.py:29-36` | Params passed but not in protocol |
| 4 | `_ocr_page` creates new event loop | `documents.py:214-230` | Wrong event loop — potential deadlock |
| 5 | Metrics never incremented | `core/metrics.py:54-65` | Prometheus RAG metrics always zero |

### Architecture Issues
- **No embedding cache** — identical text embedded repeatedly
- **No search results cache** — same query hits Qdrant + LLM every time
- **O(n) dedup** — linear scan for every ingestion
- **Reranker model loaded per request** via DI chain — memory leak
- **Hybrid search toggle is dead code** — `enable_hybrid_search` setting never read by `search()`
- **Parent-child chunking exists but not wired** — `ParentChildChunker` and `prepend_document_context` defined but never called
- **Stream endpoint missing MULTI_HOP** — `/search/ask/stream` only supports SIMPLE and HYBRID
- **Manual for-loop vector averaging** — `search.py:309-311` instead of numpy

---

## Production Target State (Beyond Current)

| Dimension | Target |
|-----------|--------|
| **Latency** | P50 < 500ms for simple queries, P95 < 3s for multi-hop |
| **Cache hit ratio** | > 40% embedding cache, > 30% query result cache |
| **Cost** | 50% reduction via caching, batch processing, cheap model routing |
| **Reliability** | Zero crash bugs; graceful degradation on Qdrant/LLM failure |
| **Freshness** | Parent-child chunking wired; contextual compression active |
| **Guardrails** | Query length limits, cost budgets, abuse detection |
| **Monitoring** | All RAG metrics wired (latency, chunks, tokens, cache hit rate) |

---

## Architecture Changes

### 1. Unified RAG Pipeline with Layers
```
API Layer → Query Reasoning → Retrieval → Vector Store
                ↓              ↓             ↓
         Intent Classify    Reranker     Embedding Cache
         Query Transform    Compressor   Qdrant
         Multi-Hop
                ↓              ↓  
           AnswerSynthesizer   Search Cache
```

### 2. Caching Architecture
```
Embedding Cache (Redis):
  key:  "emb:{provider}:{model}:{md5(text)}"  
  ttl:  86400s (24h) — embeddings don't change
  size: 10000 entries LRU

Search Cache (Redis):
  key:  "search:{org}:{md5(query)}:{mode}:{collection}"
  ttl:  300s (5 min) — short-lived for near-repeated queries
  size: 1000 entries LRU

Reranker Cache (in-memory LRU):
  key:  (md5(query), md5(document))
  ttl:  3600s (1h)
  size: 500 entries
```

### 3. Async Embedding Providers
All provider classes get async methods using `httpx.AsyncClient` or `asyncio.to_thread`:
```python
class OpenAIEmbeddingProvider(BaseEmbeddingProvider):
    async def embed_query(self, text: str) -> list[float]:
        # Using asyncio.to_thread for current sync client
        return await asyncio.to_thread(self._sync_embed, text)
    
    # Or migrate to openai.AsyncOpenAI
    async def embed_query(self, text: str) -> list[float]:
        client = AsyncOpenAI()
        resp = await client.embeddings.create(input=text, model=self.model)
        return resp.data[0].embedding
```

---

## Implementation Plan

### Phase 1: Fix Critical Bugs (Days 1-2)

**1.1 Fix `graph_querier=None`** — `deps.py:605-609`:
```python
# Before
get_graph_enhanced_retriever = lambda: GraphEnhancedRetriever(
    hybrid_search=hybrid_search, retrieval=retrieval, reranker=reranker,
    graph_querier=None  # crash
)
# After: Remove or inject real querier
# Option A: Remove the DI entirely — this feature needs real KG querier
# Option B: Inject real GraphQuerier instance
```

**1.2 Make embedding calls async**:
- `vectorstore.py:287`: `self.embedder.embed_query(query)` → `await self.embedder.aembed_query(query)`
- Add `async def aembed_query()` and `async def aembed_queries()` to `BaseEmbeddingProvider`

**1.3 Fix protocol out of sync** — `query_reasoning.py:29-36`:
```python
class RetrievalServiceProtocol(Protocol):
    async def retrieve(
        self, query: str, collection_name: str, limit: int = 10,
        min_score: float = 0.0, filter: str = "",
        dense_weight: float = 0.5, bm25_weight: float = 0.5
    ) -> list[SearchResult]: ...
```

**1.4 Wire RAG metrics** — Add to `QdrantVectorStore.search()`:
```python
METRIC_RAG_QUERY_LATENCY.labels(collection=collection_name).observe(duration)
METRIC_RAG_CHUNKS_RETRIEVED.labels(collection=collection_name).observe(len(results))
```

### Phase 2: Caching Layer (Days 3-5)

**2.1 Create cache service** (`backend/app/rag/cache.py`):
```python
class RAGCache:
    def __init__(self, redis: Redis):
        self.redis = redis
        self.lru_cache = LRUCache(maxsize=500)  # in-memory for reranker
    
    async def get_embedding(self, provider: str, model: str, text: str) -> list[float] | None:
        key = f"emb:{provider}:{model}:{md5(text)}"
        data = await self.redis.get(key)
        return pickle.loads(data) if data else None
    
    async def set_embedding(self, provider: str, model: str, text: str, embedding: list[float]):
        key = f"emb:{provider}:{model}:{md5(text)}"
        await self.redis.setex(key, 86400, pickle.dumps(embedding))
    
    async def get_search_results(self, org_id: str, query: str, mode: str, coll: str) -> list | None:
        key = f"search:{org_id}:{md5(query)}:{mode}:{coll}"
        data = await self.redis.get(key)
        return [SearchResult(**r) for r in json.loads(data)] if data else None
```

**2.2 Integrate cache into RetrievalService**:
```python
async def retrieve(self, ...):
    cache_key = (self._org_id, query, collection_name)
    cached = await self.cache.get_search_results(...)
    if cached:
        METRIC_RAG_CACHE_HIT.labels(cache="search").inc()
        return cached
    METRIC_RAG_CACHE_MISS.labels(cache="search").inc()
    results = await self._do_retrieve(...)
    await self.cache.set_search_results(cache_key, results)
    return results
```

### Phase 3: Production Hardening (Days 6-9)

**3.1 Wire parent-child chunking** — Integrate `ParentChildChunker` into `DocumentProcessor`:
- Add `chunking_strategy = "parent_child"` option
- Store parent chunks in `{name}_parents` collection; child chunks in `{name}_documents`
- `retrieve_with_parent_context` becomes the default for `_documents` collections

**3.2 Add contextual compression** — Wire `compress_documents` into `QueryReasoningPipeline`:
```python
class QueryReasoningPipeline:
    async def search(self, query, ...):
        results = await self.retriever.retrieve(query, ...)
        if self.settings.compress_results and len(results) > 3:
            results = await self.compressor.compress(query, results)
        ...
```

**3.3 Fix O(n) dedup** — Replace linear scan with Qdrant payload index lookup:
```python
# Before: fetch all documents, iterate in Python
async def find_existing(self, source_path):
    all_docs = await self.store.get_all_documents(collection)
    return [d for d in all_docs if d.metadata.get("source_path") == source_path]

# After: use Qdrant scroll with filter
async def find_existing(self, source_path):
    results = await self.store.client.scroll(
        collection_name=collection,
        scroll_filter=Filter(must=[FieldCondition(key="metadata.source_path", 
                                                    match=MatchValue(value=source_path))]),
        limit=1
    )
    return results[0][0] if results[0] else None
```

**3.4 Fix RerankService per-request instantiation** — `deps.py:508`:
```python
# Before: created per-request
@lru_cache(1)
def get_reranker_service():
    return RerankService(settings.rag_settings)

# After: singleton at app level
@asynccontextmanager
async def lifespan(app):
    app.state.reranker = RerankService(settings.rag_settings)
```

### Phase 4: Query Transformation & Guardrails (Days 10-12)

**4.1 Add HyDE (Hypothetical Document Embedding)** before retrieval:
```python
async def _hyde_query(self, query: str) -> str:
    """Generate hypothetical document that answers the query, then embed that."""
    hyde_prompt = f"Write a paragraph that answers: {query}"
    hypothetical_doc = await self.llm.invoke(hyde_prompt)
    return await self.embedder.aembed_query(hypothetical_doc)
```

**4.2 Add query guardrails**:
```python
async def validate_query(self, query: str, org_id: str) -> QueryValidation:
    if len(query) > 500:
        raise BadRequestError("Query too long (max 500 chars)")
    if await self._is_rate_limited(org_id):
        raise BadRequestError("Rate limit exceeded")
    tokens = self._estimate_tokens(query)  
    if tokens > settings.MAX_INPUT_TOKENS:
        raise BadRequestError("Query exceeds token budget")
    return QueryValidation(approved=True)
```

**4.3 Add MULTI_HOP to stream endpoint** — `search.py:152-160`:
```python
if search_mode == SearchMode.MULTI_HOP:
    results = await multi_hop.search(request)
    # stream synthesis tokens
    async for event in synthesizer.synthesize_stream(
        query=request.query, results=results, graph_context=graph_context
    ):
        yield event
```

**4.4 Add MMR diversity reranking**:
```python
def mmr_rerank(self, query_vec, documents, lambda_param=0.7, top_k=10):
    selected = []
    candidates = list(range(len(documents)))
    while len(selected) < top_k and candidates:
        mmr_scores = []
        for i in candidates:
            relevance = cosine_sim(query_vec, documents[i].vector)
            if selected:
                diversity = max(cosine_sim(documents[i].vector, documents[j].vector) for j in selected)
            else:
                diversity = 0
            mmr_scores.append(lambda_param * relevance - (1 - lambda_param) * diversity)
        best = candidates[argmax(mmr_scores)]
        selected.append(best)
        candidates.remove(best)
    return [documents[i] for i in selected]
```

### Phase 5: Monitoring & Cost Optimization (Days 13-15)

**5.1 Wire all RAG Prometheus metrics**:
```python
# In QdrantVectorStore.search()
METRIC_RAG_QUERY_LATENCY.labels(collection=name, hybrid=is_hybrid).observe(elapsed)
METRIC_RAG_CHUNKS_RETRIEVED.labels(collection=name).observe(len(chunks))
METRIC_RAG_CACHE_HIT.labels(cache="search").inc()

# In RetrievalService.retrieve()
METRIC_RAG_RERANKER_USAGE.labels(reranker=type).inc()
```

**5.2 Add cost tracking per query**:
```python
class QueryCostTracker:
    def __init__(self):
        self.embedding_tokens = 0
        self.llm_input_tokens = 0
        self.llm_output_tokens = 0
        self.qdrant_points_scanned = 0
    
    async def record(self, db, org_id: str, query_id: UUID):
        estimated_cost = (
            self.llm_input_tokens * PRICES.INPUT_PER_1K / 1000 +
            self.llm_output_tokens * PRICES.OUTPUT_PER_1K / 1000 +
            self.embedding_tokens * PRICES.EMBEDDING_PER_1K / 1000 +
            self.qdrant_points_scanned * PRICES.QDRANT_PER_POINT
        )
        await cost_repo.record_query_cost(org_id, query_id, estimated_cost)
```

**5.3 Implement progressive loading for large documents**:
- Add streaming ingestion: parse chunks → embed → store in batches
- Report progress via SSE for user feedback during long ingestions

---

## Cost Optimization Strategy

| Technique | Savings | Implementation |
|-----------|---------|----------------|
| **Embedding cache (Redis)** | 40-60% fewer API calls | `md5(text)` key, 24h TTL, LRU eviction |
| **Search result cache** | 30% fewer Qdrant+LLM calls | `md5(query+mode+collection)` key, 300s TTL |
| **Cheap embedding model** | 90% cheaper than OpenAI | Use `text-embedding-3-small` (1536d, $0.02/M) vs `text-embedding-3-large` (3072d, $0.13/M) |
| **HyDE only for low-confidence** | 70% skip rate | Only generate hypothetical documents when `intent_confidence < 0.8` |
| **Multi-hop budget control** | 2x cheaper | Max 3 sub-questions; fail fast if first hop returns strong signal |
| **Context compression** | 50% fewer tokens to LLM | Strip irrelevant chunks before synthesis |
| **Reranker cache** | 80% reduction on repeated pairs | In-memory LRU for (query, doc) reranker scores |
| **Batch embedding** | 30% cheaper | Embed in batches of 20 via OpenAI API |

---

## Verification Criteria

- [ ] `graph_querier=None` bug fixed — `GraphEnhancedRetriever` no longer crashes
- [ ] All embedding calls use `await` — no synchronous blocking in async code
- [ ] `RetrievalServiceProtocol` matches actual `retrieve()` signature
- [ ] RAG metrics (`rag_query_latency_seconds`, `rag_retrieved_chunks_total`) emit real values
- [ ] Embedding cache returns cached results > 40% of the time under production workload
- [ ] Search cache has 30%+ hit rate for repeated queries within 5-minute window
- [ ] `/search/ask/stream` supports MULTI_HOP mode
- [ ] `ParentChildChunker` integrated into `DocumentProcessor` with `parent_child` strategy option
- [ ] `compress_documents` active in query reasoning pipeline (config toggle)
- [ ] Dedup uses Qdrant scroll with filter — no more O(n) Python iteration
- [ ] `RerankService` is a singleton, not created per-request
- [ ] Query guardrails enforce length limit (500 chars), rate limit, token budget
- [ ] MMR diversity step active in top-k retrieval (config toggle)
- [ ] Cost per query tracked and stored in DB
- [ ] `asyncio.CancelledError` not caught in blanket `except Exception` blocks
- [ ] `print()` statements removed from `reranker.py` — use `logger`
