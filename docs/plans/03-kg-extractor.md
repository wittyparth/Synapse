# Plan 03: Knowledge Graph Extractor — Production-Quality Improvement

## Current State Analysis

The KG Extractor extracts entities and relationships from document text via LLM with structured output. It uses Paragraph Group Chunking (PGC) with configurable `max_chunks` and `paragraphs_per_chunk`.

### File
- **`backend/app/services/knowledge_graph/extractor.py`** — 578 lines

### Architecture
```
Input → ParagraphGroupChunker → extract_batch / extract_parallel → ExtractedEntity[] + ExtractedRelationship[]
```

### Critical Gaps

| # | Gap | File:Line | Impact |
|---|-----|-----------|--------|
| 1 | **Silent chunk truncation** — `max_chunks=5` silently drops all paragraphs beyond 15 (at 3 paragraphs/chunk) | `extractor.py:170-171` | For a 100-paragraph doc, 85% of content is silently discarded |
| 2 | **No caching** per document — re-extraction on every call | — | Wasted LLM calls on unchanged content |
| 3 | **Fixed 4096 token limit** | `extractor.py:329` | Breaks on large batch extractions (>20 chunks) |
| 4 | **Relationship extraction has no temporal fields** | `ExtractedRelationship` lines 99-122 | Can't version or track relationship validity |
| 5 | **`valid_from`/`valid_until` are strings, not `datetime`** | `extractor.py:75-88` | String→datetime mismatch with DB model (`GraphEntity` uses `datetime`) |
| 6 | **Entity types are `Literal` enforced** | `extractor.py:52-68` | Not extensible without code changes |
| 7 | **No streaming endpoint** for long extractions | — | Users wait without feedback for 30s+ extractions |
| 8 | **No error recovery** on validation failure | `extract_with_retry` line 408 | Raises exception after retries — no graceful degradation |

---

## Production Target State

| Dimension | Target |
|-----------|--------|
| **Content coverage** | 100% of document processed — no silent truncation |
| **Reliability** | Graceful degradation on LLM failure; partial results preserved |
| **Extensibility** | Entity types configurable via settings, not code |
| **Freshness** | Skip re-extraction for unchanged content |
| **Observability** | Extraction latency, token cost, entity count tracked per document |
| **Streaming** | Real-time extraction progress via SSE for long documents |
| **Cost** | Cache-first approach; batch large documents into optimal LLM calls |

---

## Architecture Changes

### 1. Adaptive Chunking with Coverage Tracking
```
Current: Fixed max_chunks=5 → silently drops remainder
New:    AdaptiveChunker with configurable strategy:
        - full: Process ALL paragraphs, no limit (for small docs)
        - sample: First N chunks only (for large doc preview)
        - progressive: Process all, report progress
```

### 2. Caching Layer
```
Cache key:  "kg_extract:{org_id}:{md5(document_content)}"
Cache TTL:  86400s (24h) — or invalidate on document update
Cache skip: Force re-extract when document is updated
```

### 3. Configurable Entity Types
```
Move from Literal to settings-based ENUM + DB table:
  EntityTypeConfig(org_id, name, description, extraction_prompt_suffix)
```

---

## Implementation Plan

### Phase 1: Fix Critical Gaps (Days 1-2)

**1.1 Fix silent chunk truncation** — `extractor.py:170-171`:

Replace silent truncation with warning + configurable strategy:

```python
class ChunkingStrategy(enum.Enum):
    FULL = "full"           # Process all paragraphs (no max_chunks limit)
    SAMPLE = "sample"       # Process first N paragraphs (existing behavior but logged)
    PROGRESSIVE = "progressive"  # Process all with progress callback

class ParagraphGroupChunker:
    def __init__(self, max_chunks: int = 5, paragraphs_per_chunk: int = 3,
                 strategy: ChunkingStrategy = ChunkingStrategy.FULL):
        ...
    
    def chunk(self, text: str) -> list[str]:
        paragraphs = [p for p in text.split("\n\n") if p.strip()]
        total_paragraphs = len(paragraphs)
        
        if self.strategy == ChunkingStrategy.FULL:
            # Calculate chunks needed for ALL paragraphs
            chunks_needed = math.ceil(total_paragraphs / self.paragraphs_per_chunk)
            # OVERRIDE max_chunks — process everything
            actual_max = chunks_needed
        elif self.strategy == ChunkingStrategy.SAMPLE:
            actual_max = self.max_chunks
            if actual_max * self.paragraphs_per_chunk < total_paragraphs:
                logger.warning(
                    "Chunking truncated: %d paragraphs → only %d processed (%.1f%% loss)",
                    total_paragraphs, actual_max * self.paragraphs_per_chunk,
                    (1 - (actual_max * self.paragraphs_per_chunk / total_paragraphs)) * 100
                )
        ...
        
        chunks = []
        for i in range(0, min(total_paragraphs, actual_max * self.paragraphs_per_chunk), 
                       self.paragraphs_per_chunk):
            chunk_text = "\n\n".join(paragraphs[i:i + self.paragraphs_per_chunk])
            chunks.append(chunk_text)
        
        return chunks
```

**1.2 Make `max_chunks` and `strategy` configurable** via `RAGSettings` or extractor settings:
```python
class ExtractorSettings(BaseSettings):
    default_chunking_strategy: ChunkingStrategy = ChunkingStrategy.FULL
    default_max_chunks: int = 0  # 0 = unlimited (FULL mode)
    default_paragraphs_per_chunk: int = 3
    extractor_token_limit: int = 4096
```

**1.3 Fix temporal field types** — Convert `valid_from`/`valid_until` from strings to `datetime`:

```python
class ExtractedEntity(BaseModel):
    # ... existing fields ...
    valid_from: datetime | None = None  # Was: str | None
    valid_until: datetime | None = None  # Was: str | None
    
    @field_validator("valid_from", "valid_until", mode="before")
    @classmethod
    def parse_datetime(cls, v: str | None) -> datetime | None:
        if v is None:
            return None
        try:
            return datetime.fromisoformat(v)
        except (ValueError, TypeError):
            logger.warning(f"Could not parse datetime: {v}")
            return None
```

### Phase 2: Extensibility & Caching (Days 3-4)

**2.1 Add entity-type extensibility** — Create `EntityTypeConfig` model and dynamic validation:

```python
# In schemas/knowledge_graph.py or a new config model
class EntityTypeConfig(BaseModel):
    name: str
    display_name: str
    description: str
    extraction_hint: str  # e.g., "Look for project names, codebase references"
    compatible_types: list[str] = []  # for resolution type compatibility

# In extractor.py — generate dynamic Literal from config
def _build_entity_type_validator(self, org_id: UUID) -> type:
    """Build a dynamic Pydantic model with org-specific entity types."""
    types = self._get_org_entity_types(org_id)
    return Literal[tuple(types)]  # dynamic, not static literal
    
# Fallback: always accept unknown types with a warning
class ExtractedEntity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entity_type: str  # Was: Literal[15 types] — now str with runtime validation
```

**2.2 Add extraction cache**:

```python
class ExtractionCache:
    def __init__(self, redis: Redis):
        self.redis = redis
    
    async def get_extraction(self, org_id: UUID, doc_id: UUID) -> ExtractionResult | None:
        key = f"kg:extract:{org_id}:{doc_id}"
        data = await self.redis.get(key)
        if data:
            return ExtractionResult.model_validate_json(data)
        return None
    
    async def set_extraction(self, org_id: UUID, doc_id: UUID, result: ExtractionResult):
        key = f"kg:extract:{org_id}:{doc_id}"
        await self.redis.setex(key, 86400, result.model_dump_json())
    
    async def invalidate(self, org_id: UUID, doc_id: UUID):
        key = f"kg:extract:{org_id}:{doc_id}"
        await self.redis.delete(key)
```

**2.3 Integrate cache into `EntityExtractor`**:
```python
async def extract_from_document(self, doc: UnifiedDocument, org_id: UUID) -> ExtractionResult:
    # Check cache first
    cached = await self.cache.get_extraction(org_id, doc.id)
    if cached:
        logfire.info("Extraction cache hit", doc_id=str(doc.id))
        return cached
    
    # Perform extraction
    result = await self._do_extract(doc.content, org_id)
    
    # Cache result
    await self.cache.set_extraction(org_id, doc.id, result)
    return result
```

### Phase 3: Error Recovery & Resilience (Days 5-6)

**3.1 Graceful degradation on extraction failure**:

```python
async def extract_with_retry(self, text: str, org_id: UUID | None = None,
                            max_retries: int = 2) -> ExtractionResult:
    last_error = None
    for attempt in range(max_retries + 1):
        try:
            raw = await self.llm.invoke(...)
            parsed = self._parse_response(raw)
            return ExtractionResult(entities=parsed.entities, relationships=parsed.relationships)
        except ValidationError as e:
            last_error = e
            if attempt < max_retries:
                feedback = self._build_validation_feedback(e)
                messages.append({"role": "user", "content": feedback})
            continue
        except (OpenAIError, RateLimitError) as e:
            last_error = e
            if attempt < max_retries:
                await asyncio.sleep(2 ** attempt)  # exponential backoff
            continue
    
    # Graceful degradation: return partial results or empty
    logger.error(f"Extraction failed after {max_retries} retries: {last_error}")
    METRIC_EXTRACTION_FAILURES.labels(reason=type(last_error).__name__).inc()
    return ExtractionResult(entities=[], relationships=[])
```

**3.2 Add extraction progress tracking** for streaming:

```python
async def extract_parallel_stream(
    self, text: str, org_id: UUID | None = None,
    max_concurrent: int = 3
) -> AsyncIterator[ExtractionEvent]:
    chunks = self.chunker.chunk(text)
    total = len(chunks)
    yield ExtractionEvent(type="started", total_chunks=total)
    
    semaphore = asyncio.Semaphore(max_concurrent)
    
    async def process_chunk(i, chunk):
        async with semaphore:
            yield ExtractionEvent(type="chunk_start", chunk_index=i, chunk_num=i+1, total=total)
            result = await self.extract_with_retry(chunk, org_id)
            yield ExtractionEvent(type="chunk_done", chunk_index=i, 
                                  entities=len(result.entities), 
                                  relationships=len(result.relationships))
            return result
    
    # Process and yield progress as tasks complete
    tasks = [process_chunk(i, c) for i, c in enumerate(chunks)]
    for coro in asyncio.as_completed(tasks):
        async for event in await coro:
            yield event
```

### Phase 4: Cost Optimization (Days 7-8)

**4.1 Dynamic batching based on document size**:
```python
async def extract(self, doc_content: str) -> ExtractionResult:
    paragraphs = doc_content.split("\n\n")
    
    if len(paragraphs) <= 6:  # Small doc — single call
        return await self.extract_batch(doc_content)
    elif len(paragraphs) <= 30:  # Medium doc — parallel
        return await self.extract_parallel(doc_content)
    else:  # Large doc — parallel with progress
        return await self.extract_parallel_stream(doc_content)
```

**4.2 Add relationship temporal fields** with minimal cost impact:
```python
class ExtractedRelationship(BaseModel):
    # ... existing fields ...
    valid_from: datetime | None = None  # NEW
    valid_until: datetime | None = None  # NEW
    
    # The LLM already captures this context — just ask for it in the prompt
    # Cost: ~5 extra tokens per chunk in the system prompt — negligible
```

**4.3 LLM cost tracking per extraction**:
```python
async def extract_with_retry(self, ...):
    with logfire.span("extract_with_retry") as span:
        result = await self._do_extract(...)
        span.set_attributes({
            "llm_calls": attempt + 1,
            "input_tokens": last_response.usage_metadata.get("input_tokens", 0) if last_response else 0,
            "output_tokens": last_response.usage_metadata.get("output_tokens", 0) if last_response else 0,
        })
        METRIC_EXTRACTION_TOKENS.labels(outcome="success").inc(
            span.attributes.get("input_tokens", 0) + span.attributes.get("output_tokens", 0)
        )
        return result
```

---

## Cost Optimization Strategy

| Technique | Savings | Implementation |
|-----------|---------|----------------|
| **Extraction cache** | 80% on unchanged content | Redis keyed by `(org_id, doc_id)`, 24h TTL |
| **Adaptive batching** | 40% on medium docs | `extract_batch` for small, `extract_parallel` for medium |
| **Progressive loading** | User-perceived 0 wait | Yield partial results as chunks complete |
| **Content hash check** | 100% skip on identical | Skip re-extraction if content hasn't changed |
| **Structured output** | ~30% fewer retries | Schema-enforced JSON reduces validation failures |
| **Cheaper model for extraction** | 90% cheaper | `gpt-4o-mini` for entity extraction (good enough), `gpt-4o` only for complex relationships |

---

## Verification Criteria

- [ ] No silent truncation — `ChunkingStrategy.FULL` processes all paragraphs
- [ ] Truncation is logged with paragraph count and percentage loss when using SAMPLE mode
- [ ] `valid_from`/`valid_until` are `datetime` objects, not strings
- [ ] Relationship extraction includes `valid_from`/`valid_until` fields
- [ ] Extraction cache returns results for unchanged documents; invalidated on document update
- [ ] Entity types are configurable per-org via DB (not hardcoded `Literal`)
- [ ] Extraction gracefully degrades to empty result after retry exhaustion (doesn't crash pipeline)
- [ ] Exponential backoff on rate limit errors
- [ ] Async generator/SSE endpoint for long extractions with chunk-level progress events
- [ ] Token usage tracked per extraction and recorded in Prometheus
- [ ] Adaptive batching chooses strategy based on document size
- [ ] `asyncio.CancelledError` not caught in `except Exception` blocks
