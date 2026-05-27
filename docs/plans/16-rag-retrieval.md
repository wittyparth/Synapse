# Plan 16: RAG Retrieval Pipeline — Production-Quality Improvement

## Current State Analysis

The RAG Retrieval pipeline is the low-level retrieval infrastructure: vector store, embedding providers, chunking/document processing, ingestion, and reranking. This is distinct from the Query Reasoning layer (Plan 02) which orchestrates intent classification + multi-hop + synthesis on top of this.

### Files
| File | Lines | Role |
|------|-------|------|
| `backend/app/rag/vectorstore.py` | 379 | QdrantVectorStore with prefetch+RRF hybrid search |
| `backend/app/rag/retrieval.py` | 469 | Multi-stage pipeline: search→rerank→filter→dedup→compress |
| `backend/app/rag/reranker.py` | 433 | CohereReranker + CrossEncoderReranker + RerankService |
| `backend/app/rag/embeddings.py` | 245 | OpenAI/Gemini/Ollama — all synchronous |
| `backend/app/rag/documents.py` | 494 | Parsers, DocumentProcessor, ParentChildChunker (unused) |
| `backend/app/rag/ingestion.py` | 199 | Parse→dedup→embed→store — O(n) dedup |
| `backend/app/rag/config.py` | 192 | RAGSettings, model dimension maps |
| `backend/app/rag/models.py` | 105 | Pydantic document/search models |

### Critical Gaps

| # | Gap | File:Line | Impact |
|---|-----|-----------|--------|
| 1 | **All embedding providers are synchronous** — blocks event loop | `embeddings.py:76-78` | Every embed call freezes async I/O |
| 2 | **No embedding cache** — identical texts embedded repeatedly | — | Wasted API costs |
| 3 | **Parent-child chunking exists but not wired** | `documents.py:425-472` | Feature exists but unused |
| 4 | **`prepend_document_context` never called** | `documents.py:475-494` | Feature exists but unused |
| 5 | **Reranker model loaded per request** via DI chain | `deps.py:508` | Memory leak — model loaded N times |
| 6 | **O(n) dedup in ingestion** — loads all documents for hash search | `ingestion.py:54-85` | Doesn't scale |
| 7 | **Hybrid search toggle is dead code** — `enable_hybrid_search` in config never read | `rag/config.py:179` | Setting does nothing |
| 8 | **No search results cache** — same query hits Qdrant every time | — | Redundant latency and cost |
| 9 | **`print()` statements in reranker** | `reranker.py:124-126, 405-408` | Reranker.py:124-126: print() in production code → stdout pollution |
| 10 | **Fallback on hybrid error loses sparse** | `vectorstore.py:315-322` | Degraded to dense-only on query_points failure |

---

## Production Target State

| Dimension | Target |
|-----------|--------|
| **Performance** | All embedding calls async; embedding cache hit rate > 40%; search cache hit rate > 30% |
| **Cost** | Parent-child chunking reduces LLM costs by retrieving at right granularity |
| **Reliability** | Singletons for expensive models; graceful degradation on Qdrant/API failures |
| **Monitoring** | All RAG metrics wired (latency, cache hit rate, chunk counts, reranker usage) |
| **Functionality** | Parent-child chunking, contextual compression, and document context prep all active |

---

## Implementation Plan

### Phase 1: Fix Critical Bugs & Performance (Days 1-3)

**1.1 Make embedding providers async** — Two approaches:

Option A (Quick): Wrap sync calls in thread pool:
```python
class OpenAIEmbeddingProvider(BaseEmbeddingProvider):
    async def embed_query(self, text: str) -> list[float]:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self._sync_embed, text)
    
    def _sync_embed(self, text: str) -> list[float]:
        client = OpenAI()
        resp = client.embeddings.create(input=text, model=self.model)
        return resp.data[0].embedding
```

Option B (Better): Use async SDK:
```python
class OpenAIEmbeddingProvider(BaseEmbeddingProvider):
    def __init__(self, model: str, dimensions: int):
        self.client = AsyncOpenAI()  # async client
        self.model = model
        self.dimensions = dimensions
    
    async def embed_query(self, text: str) -> list[float]:
        resp = await self.client.embeddings.create(input=text, model=self.model)
        return resp.data[0].embedding
```

**1.2 Add embedding cache** — `backend/app/rag/cache.py`:
```python
class EmbeddingCache:
    def __init__(self, redis: Redis | None):
        self.redis = redis
        self._lru: OrderedDict[str, list[float]] = OrderedDict()
        self._lru_max = 1000
    
    async def get(self, text: str, provider: str, model: str) -> list[float] | None:
        key = self._key(text, provider, model)
        # Check local LRU first
        if key in self._lru:
            self._lru.move_to_end(key)
            METRIC_EMBEDDING_CACHE.labels(layer="lru", hit="true").inc()
            return self._lru[key]
        # Check Redis
        if self.redis:
            data = await self.redis.get(f"emb:{key}")
            if data:
                METRIC_EMBEDDING_CACHE.labels(layer="redis", hit="true").inc()
                emb = json.loads(data)
                self._lru[key] = emb
                return emb
        METRIC_EMBEDDING_CACHE.labels(layer="miss", hit="false").inc()
        return None
    
    async def set(self, text: str, provider: str, model: str, embedding: list[float]):
        key = self._key(text, provider, model)
        # LRU
        self._lru[key] = embedding
        if len(self._lru) > self._lru_max:
            self._lru.popitem(last=False)
        # Redis with 24h TTL
        if self.redis:
            await self.redis.setex(f"emb:{key}", 86400, json.dumps(embedding))
    
    def _key(self, text: str, provider: str, model: str) -> str:
        return f"{provider}:{model}:{md5(text.encode()).hexdigest()}"
```

**1.3 Wire parent-child chunking** — Integrate into `DocumentProcessor`:
```python
# In documents.py — add parent_child strategy
class DocumentProcessor:
    async def process(self, content: str, filename: str) -> ProcessedDocument:
        # ... existing parsing logic ...
        
        if self.settings.chunking_strategy == "parent_child":
            chunker = ParentChildChunker(
                parent_size=self.settings.parent_size or 2048,
                child_size=self.settings.child_size or 256,
                overlap=self.settings.chunk_overlap or 32,
                doc_id=doc_id
            )
            chunks = chunker.chunk(text)
        else:
            # existing chunking logic
            chunks = self._chunk_recursive(text)
        
        return ProcessedDocument(chunks=chunks, ...)
```

**1.4 Fix RerankService singleton** — `deps.py:508` and `main.py`:
```python
# In main.py lifespan:
async def lifespan(app):
    # Load expensive services once
    app.state.reranker = RerankService(settings.rag_settings)
    app.state.embedding_service = EmbeddingService(settings.rag_settings.embeddings_config)
    
    # Warm up cross-encoder if available
    if app.state.reranker.is_enabled:
        await app.state.reranker.warmup()
    
    yield
    # cleanup ...

# In deps.py — use app state:
def get_reranker_service(request: Request) -> RerankService:
    return request.app.state.reranker
```

### Phase 2: Scalability & Caching (Days 4-6)

**2.1 Fix O(n) dedup** — Use Qdrant scroll with filter instead of loading all docs:
```python
# Before: ingestion.py:54-73 — loads ALL documents and iterates
# After: use Qdrant payload index
async def _find_existing_by_source(self, collection: str, source_path: str) -> UUID | None:
    """Find existing document by source_path using Qdrant filter."""
    try:
        results = await self.store.client.scroll(
            collection_name=collection,
            scroll_filter=Filter(must=[
                FieldCondition(key="metadata.source_path", 
                               match=MatchValue(value=source_path))
            ]),
            limit=1
        )
        if results[0]:
            return UUID(results[0][0].id)
        return None
    except Exception as e:
        logger.warning(f"Failed to find by source_path: {e}")
        return None
```

**2.2 Add search results cache**:
```python
class SearchCache:
    def __init__(self, redis: Redis, ttl: int = 300):
        self.redis = redis
        self.ttl = ttl
    
    async def get(self, query: str, collection: str, top_k: int) -> list | None:
        key = f"search:{collection}:{md5(query.encode())}:{top_k}"
        data = await self.redis.get(key)
        if data:
            METRIC_SEARCH_CACHE.labels(hit="true").inc()
            return json.loads(data)
        METRIC_SEARCH_CACHE.labels(hit="false").inc()
        return None
    
    async def set(self, query: str, collection: str, top_k: int, results: list):
        key = f"search:{collection}:{md5(query.encode())}:{top_k}"
        await self.redis.setex(key, self.ttl, json.dumps(results, default=str))
```

### Phase 3: Monitoring & Reliability (Days 7-9)

**3.1 Wire all RAG Prometheus metrics**:
```python
# In QdrantVectorStore.search():
METRIC_RAG_QUERY_LATENCY.labels(collection=name, mode="hybrid" if is_hybrid else "dense").observe(elapsed)
METRIC_RAG_CHUNKS_RETRIEVED.labels(collection=name).observe(len(results))

# In EmbeddingService:
METRIC_EMBEDDING_CACHE.labels(layer="redis", hit=str(hit).lower()).inc()

# In RerankService.rerank():
METRIC_RAG_RERANKER_USAGE.labels(provider=type(self._reranker).__name__).inc()

# In RetrievalService.retrieve():
METRIC_RAG_COMPRESSION_USAGE.labels(used=str(compress).lower()).inc()
```

**3.2 Handle hybrid fallback gracefully** — `vectorstore.py:315-322`:
```python
# Before: fallback loses sparse
except Exception as e:
    logger.warning(f"Hybrid search failed, falling back to dense: {e}")
    results = await self.client.search(...)  # dense only

# After: still fall back but preserve sparse if possible
except Exception as e:
    logger.warning(f"query_points failed: {e}. Trying fallback...")
    try:
        # Try dense-only as fallback
        results = await self.client.search(
            collection_name=name,
            query_vector=query_vector,
            limit=limit,
            ...
        )
        METRIC_RAG_HYBRID_FALLBACK.labels(reason=type(e).__name__).inc()
    except Exception as e2:
        logger.error(f"Fallback search also failed: {e2}")
        return []
```

**3.3 Fix `print()` statements in reranker** — Reranker.py, replace print with logger:
```python
# Before:
print(f"Cohere reranker returned {len(results)} results")
# After:
logger.info(f"Cohere reranker returned {len(results)} results")

# Before:
print("Reranker not configured, returning original results")
# After:
logger.debug("Reranker not configured, returning original results")
```

---

## Cost Optimization Strategy

| Technique | Savings | Implementation |
|-----------|---------|----------------|
| **Embedding cache** | 40-60% fewer API calls | Redis LRU + local LRU, 24h TTL |
| **Search cache** | 30% fewer Qdrant + reranker calls | 5min TTL for identical queries |
| **Parent-child retrieval** | 50% fewer tokens to LLM | Retrieve parent context once, not all child chunks |
| **RerankService singleton** | Prevents duplicate model loading | Load model once at app startup |
| **Async embeddings** | No blocking — better throughput | Thread pool or AsyncOpenAI |

---

## Verification Criteria

- [ ] All embedding providers async (either `run_in_executor` or `AsyncOpenAI`)
- [ ] Embedding cache returns > 40% of repeated embeddings from cache
- [ ] Search results cache has > 30% hit rate for repeated queries
- [ ] Parent-child chunking integrated into `DocumentProcessor` with `parent_child` strategy
- [ ] `prepend_document_context` wired into document processing pipeline
- [ ] `RerankService` instantiated once at app startup, not per-request
- [ ] Dedup uses Qdrant scroll with filter (not in-memory iteration)
- [ ] Hybrid fallback logs metric and preserves dense search
- [ ] No `print()` statements in any production code
- [ ] `enable_hybrid_search` config toggle actively read by `QdrantVectorStore.search()`
- [ ] All 5 RAG metrics wired: `rag_query_latency_seconds`, `rag_retrieved_chunks_total`, `rag_reranker_usage_total`, `rag_cache_hit_total`, `rag_hybrid_fallback_total`
- [ ] `asyncio.CancelledError` not caught in blanket `except Exception` blocks
