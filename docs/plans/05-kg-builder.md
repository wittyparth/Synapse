# Plan 05: Knowledge Graph Builder — Production-Quality Improvement

## Current State Analysis

The GraphBuilder orchestrates the pipeline: document → chunk → extract → resolve → merge/store → relationships. Includes `build_from_document()` for single-doc processing and `nightly_consolidation()` for batch processing.

### File
- **`backend/app/services/knowledge_graph/builder.py`** — ~900 lines

### Architecture
```
build_from_document(doc, org_id):
  1. Load document content
  2. Chunk via PGC
  3. Batch extraction (per-batch error handled)
  4. Entity resolution & storage (per-entity error handled)
  5. Relationship creation with dedup
  6. Description synthesis

nightly_consolidation(org_id):
  1. Find unprocessed documents (by last_kg_processed_at vs source_updated_at)
  2. Process each with build_from_document
  3. Celery dispatch (optional)
  4. Update last_kg_processed_at
```

### Critical Gaps

| # | Gap | File:Line | Impact |
|---|-----|-----------|--------|
| 1 | **Hardcoded `_BATCH_SIZE=5`** | `builder.py:162` | Not configurable per document |
| 2 | **No parallel entity resolution** | `builder.py:293-327` | Sequential bottleneck — resolves each entity one-at-a-time |
| 3 | **Properties comparison uses direct `!=`** — doesn't handle nested dicts | `builder.py:756-768` | False SCD-2 versioning triggers on deep-equal but not `==`-equal dicts |
| 4 | **`last_kg_processed_at` set on partial failure** | `builder.py:624` | Won't retry failed extractions |
| 5 | **Fetches ALL relationships** without pagination for description synthesis | `builder.py:861` | Memory crash for hub entities with 10k+ relationships |
| 6 | **Uses `extract_with_retry` not `extract_batch`** | `builder.py:256` | Per-call LLM overhead for batch processing |
| 7 | **No caching** for extraction or resolution results | — | Redundant work across nightly runs |
| 8 | **Duplicated EntityRepoProtocol** | `builder.py:34-117` | Fragile — different shape from resolver's protocol |

---

## Production Target State

| Dimension | Target |
|-----------|--------|
| **Reliability** | Partial failures don't mark documents as complete; retry logic for transient failures |
| **Performance** | Parallel entity resolution; paginated relationship queries |
| **Configurability** | Batch size, concurrency limits, and retry policies configurable |
| **Freshness** | Content-hash-based re-extraction detection (skip unchanged) |
| **Observability** | Per-document progress tracking; Prometheus counters for extraction/resolution/relationship counts |
| **Cost** | Use `extract_batch` for smaller docs; skip re-extraction for unchanged content |

---

## Architecture Changes

### 1. Parallel Pipeline
```
Current: Sequential: chunk → extract → resolve (N sequential) → relationships (M sequential)
New: Parallel:
  chunk → extract_parallel (batches in parallel) → 
    resolve_batch (all entities in batch call) → 
    relationships (batched upsert)
    description synthesis (paginated, async)
```

### 2. Content Hash Tracking
```
Add content_hash field to tracking:
  doc.content_hash == current_hash? → skip extraction (use cached)
  doc.content_hash != current_hash? → re-extract, update hash
```

### 3. State Machine per Document
```
DocumentExtractionState:
  pending → extracting → resolving → relationships → synthesis → completed
                                                  ↘ (partial) → failed
```

---

## Implementation Plan

### Phase 1: Fix Critical Gaps (Days 1-2)

**1.1 Make batch size configurable** — `builder.py:162`:
```python
class GraphBuilder:
    def __init__(self, ..., batch_size: int = 5):
        self._batch_size = batch_size  # was: _BATCH_SIZE = 5 (hardcoded class var)
```

**1.2 Add pagination to relationship queries** — `builder.py:861`:
```python
async def _synthesize_entity_description(self, entity_id: UUID, db: AsyncSession):
    # Before: no limit — fetch ALL relationships
    # After: paginated
    all_relationships = []
    offset = 0
    limit = 500
    while True:
        batch = await entity_repo.get_relationships_for_entity(entity_id, db, 
                                                               limit=limit, offset=offset)
        if not batch:
            break
        all_relationships.extend(batch)
        offset += limit
        if offset > 5000:  # safety limit
            logger.warning(f"Entity {entity_id} has >5000 relationships, truncating")
            break
    # ... rest of synthesis
```

**1.3 Fix `last_kg_processed_at` on partial failure** — `builder.py:624`:
```python
# Before: Always sets last_kg_processed_at at end of nightly_consolidation
# After: Only set if ALL documents succeeded

success_count = 0
fail_count = 0
for doc in documents:
    try:
        await self.build_from_document(doc, org_id)
        success_count += 1
    except Exception as e:
        logger.error(f"Failed to process document {doc.id}: {e}")
        fail_count += 1

metadata["success_count"] = success_count
metadata["fail_count"] = fail_count

# Only update last_kg_processed_at if no failures
if fail_count == 0 and success_count > 0:
    doc.last_kg_processed_at = datetime.now(UTC)
    await db.flush()
```

**1.4 Fix properties comparison** — `builder.py:756-768`:
```python
def _properties_changed(self, old_props: dict, new_props: dict) -> bool:
    """Deep comparison handling nested dicts."""
    if old_props is None and new_props is None:
        return False
    if old_props is None or new_props is None:
        return True
    return json.dumps(old_props, sort_keys=True, default=str) != \
           json.dumps(new_props, sort_keys=True, default=str)
```

### Phase 2: Parallel Processing (Days 3-5)

**2.1 Parallel entity resolution** — Replace sequential loop with `resolve_batch`:
```python
async def _process_extracted_entities(self, entities: list[ExtractedEntity], 
                                       doc_id: UUID, org_id: UUID, db: AsyncSession):
    """Process entities with batch resolution."""
    
    # Batch resolve all entities at once
    resolution_results = await self.resolver.resolve_batch(entities, org_id)
    
    # Process batch results in parallel (I/O-bound DB writes)
    async def store_result(entity, result):
        if result.action == "create_new":
            return await entity_repo.create_entity(db, ...)
        elif result.action == "merge":
            return await self._merge_entity(entity, result.existing_id, db)
        elif result.action == "alias":
            return await entity_repo.create_alias(db, ...)
    
    stored = await asyncio.gather(*[
        store_result(e, r) for e, r in zip(entities, resolution_results)
    ], return_exceptions=True)
    
    # Collect errors
    for i, result in enumerate(stored):
        if isinstance(result, Exception):
            logger.error(f"Failed to store entity {entities[i].name}: {result}")
    
    return [r for r in stored if not isinstance(r, Exception)]
```

**2.2 Use `extract_batch` for small docs**:
```python
async def _extract_from_document(self, doc: UnifiedDocument, org_id: UUID):
    paragraphs = doc.content.split("\n\n")
    
    # Small doc: single batch LLM call (cheaper than parallel)
    if len(paragraphs) <= 6:
        return await self.extractor.extract_batch(doc.content, org_id)
    
    # Medium/large doc: parallel extraction
    return await self.extractor.extract_parallel(doc.content, org_id, max_concurrent=3)
```

### Phase 3: Content Hash & Idempotency (Days 6-7)

**3.1 Add content hash tracking**:

```python
async def build_from_document(self, doc: UnifiedDocument, org_id: UUID) -> dict:
    """Build KG from document, skipping if content unchanged."""
    
    current_hash = hashlib.sha256(doc.content.encode()).hexdigest()
    
    if doc.content_hash == current_hash and doc.last_kg_processed_at:
        logger.info(f"Document {doc.id} unchanged since last extraction, skipping")
        METRIC_BUILDER_SKIPPED_UNCHANGED.inc()
        return {"skipped": True, "reason": "content_unchanged"}
    
    # Proceed with extraction
    ...
    
    # On success, update content hash
    doc.content_hash = current_hash  # Add this field to model
```

**3.2 Add idempotency keys** — Prevent duplicate processing:
```python
# In build_from_document
async def build_from_document(self, doc: UnifiedDocument, org_id: UUID, 
                               idempotency_key: str | None = None):
    if idempotency_key:
        processed = await self._check_idempotency(org_id, idempotency_key)
        if processed:
            return processed
    
    # ... normal processing ...
    
    if idempotency_key:
        await self._mark_idempotent(org_id, idempotency_key, result)
```

### Phase 4: Observability & Monitoring (Days 8-9)

**4.1 Add per-document progress tracking**:

```python
class BuildProgress:
    def __init__(self, doc_id: UUID):
        self.doc_id = doc_id
        self.steps = []
    
    def step_start(self, name: str):
        self._current = {"step": name, "start": time.monotonic()}
    
    def step_end(self, result: dict = None):
        self._current["duration"] = time.monotonic() - self._current["start"]
        self._current["result"] = result
        self.steps.append(self._current)
    
    def to_metrics(self):
        for step in self.steps:
            METRIC_BUILDER_STEP_DURATION.labels(step=step["step"]).observe(step["duration"])
```

**4.2 Wire Prometheus metrics**:
```python
METRIC_BUILDER_STEP_DURATION = Histogram(
    "synapse_builder_step_duration_seconds",
    "Duration of each builder pipeline step",
    ["step"], buckets=[.1, .5, 1, 2, 5, 10, 30]
)
METRIC_BUILDER_EXTRACTIONS = Counter(
    "synapse_builder_extractions_total",
    "Total extractions processed", ["status"]
)
METRIC_BUILDER_ENTITIES_STORED = Counter(
    "synapse_builder_entities_stored_total",
    "Entities stored per run", ["action"]
)
```

---

## Cost Optimization Strategy

| Technique | Savings | Implementation |
|-----------|---------|----------------|
| **Content hash skip** | 90%+ on unchanged docs | Skip entire pipeline if `content_hash` matches |
| **Batch extraction** | 40% fewer LLM calls | `extract_batch` for small docs, `extract_parallel` for large |
| **Batch resolution** | 60% fewer LLM calls | `resolve_batch` processes all entities in one LLM call |
| **Parallel DB writes** | 50% faster persistence | `asyncio.gather` for entity/relationship creation |
| **Paginated relationship queries** | Prevents OOM | Limit 500 per query, max 5000 total |
| **Idempotency keys** | 100% skip on retry | Prevent duplicate processing on Celery retry |

---

## Verification Criteria

- [ ] `_BATCH_SIZE` configurable via constructor parameter (not hardcoded class var)
- [ ] Relationship queries for description synthesis paginated (limit 500, max 5000)
- [ ] `last_kg_processed_at` only set when ALL documents in nightly run succeed
- [ ] Properties comparison uses `json.dumps(sort_keys=True)` for deep equality
- [ ] `extract_batch` used for small docs (≤6 paragraphs) instead of always `extract_with_retry`
- [ ] Batch resolution (`resolve_batch`) processes all entities in parallel
- [ ] Content hash tracked and unchanged documents skipped
- [ ] Idempotency keys prevent duplicate processing on retry
- [ ] All 5 Prometheus metrics wired (step_duration, extractions, entities_stored, skipped, duration)
- [ ] `asyncio.CancelledError` not caught in blanket `except Exception` blocks
- [ ] Step-level progress tracking per document
