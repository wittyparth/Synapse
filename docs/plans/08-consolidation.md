# Plan 08: Consolidation Agent — Production-Quality Improvement

## Current State Analysis

The ConsolidationAgent performs nightly cross-document knowledge graph consolidation via a 7-node LangGraph StateGraph. It processes unindexed documents, extracts entities, resolves, synthesizes summaries, cross-references, runs staleness checks, and emits events.

### File
- **`backend/app/services/agents/consolidation.py`** — 634 lines

### Architecture
```
fetch_unindexed_documents → batch_extract → resolve_entities → synthesize_entity_summaries →
  cross_reference → run_staleness_check → emit_events → END
```

### Critical Gaps

| # | Gap | File:Line | Impact |
|---|-----|-----------|--------|
| 1 | **No checkpointer** — `graph.compile()` called without checkpointer | `consolidation.py:591` | State lost on any interruption — 30min+ nightly run restart from scratch |
| 2 | **No streaming** — blocking `ainvoke()` with no progress events | `consolidation.py:619` | Ops team has no visibility into 30min+ run |
| 3 | **No Prometheus metrics** wired for any node | — | Observability blind spot |
| 4 | **No max iteration guard** — `ConsolidationState` has no iteration counter | — | Potential runaway |
| 5 | **`current_batch` field declared but never used** | `consolidation.py:62` | Dead state field |
| 6 | **No error accumulation** — `extract_one` returns `([], [])` silently on failure | — | Silent data loss |
| 7 | **`asyncio.run()` in Celery task** — sync wrapper for async code | `worker/tasks/agent_tasks.py` | No graceful cancellation support |
| 8 | **Staleness logic duplicated** — `compute_staleness_score()` in both `consolidation.py:77-95` and `staleness.py:48-67` with identical logic | — | Dual maintenance |
| 9 | **No caching anywhere** — each nightly run re-extracts everything | — | Wasted LLM calls |

---

## Production Target State

| Dimension | Target |
|-----------|--------|
| **Resilience** | Postgres checkpointer preserves state across interruptions |
| **Observability** | Real-time progress: "Processing doc 47/100"; Prometheus counters for each node |
| **Cost** | Content-hash skip avoids re-extraction of unchanged documents |
| **Maintainability** | Shared `compute_staleness_score()` in utility module |
| **Reliability** | Error accumulation — partial failures logged, not silently swallowed |

---

## Implementation Plan

### Phase 1: Data Integrity & Resilience (Days 1-2)

**1.1 Add Postgres checkpointer** — `consolidation.py:591`:
```python
class ConsolidationAgent:
    async def _setup_checkpointer(self) -> Checkpointer:
        try:
            conn_string = str(settings.DATABASE_URL)
            checkpointer = await AsyncPostgresSaver.from_conn_string(conn_string)
            await checkpointer.setup()  # ensure tables exist
            return checkpointer
        except Exception as e:
            logger.warning(f"Postgres checkpointer unavailable, using MemorySaver: {e}")
            return MemorySaver()
    
    def _build_graph(self) -> CompiledStateGraph:
        graph = StateGraph(ConsolidationState)
        # ... add nodes and edges ...
        return graph.compile(checkpointer=self.checkpointer)  # was: no checkpointer
```

**1.2 Add iteration guard** — `ConsolidationState`:
```python
class ConsolidationState(TypedDict):
    # ... existing fields ...
    iteration_count: int  # NEW
    max_iterations: int = 100  # NEW — safe limit for 10k documents
    errors: list[str]  # NEW — accumulate errors instead of silent swallow
```

**1.3 Add error accumulation** — Instead of silent `([], [])`:
```python
async def batch_extract(self, state: ConsolidationState) -> dict:
    errors = []
    for batch in batches:
        try:
            result = await self.extractor.extract_batch(batch)
        except Exception as e:
            errors.append(f"Batch extraction failed: {e}")
            result = ExtractionResult(entities=[], relationships=[])
    
    return {
        "extracted_entities": state.get("extracted_entities", []) + ...,
        "errors": state.get("errors", []) + errors  # propagate
    }
```

### Phase 2: Streaming & Observability (Days 3-4)

**2.1 Add streaming progress**:
```python
async def stream_run(self, org_id: UUID) -> AsyncIterator[ConsolidationEvent]:
    """Stream node-level progress during consolidation."""
    
    initial_state = {"org_id": str(org_id), "documents_to_process": [], 
                     "iteration_count": 0, "errors": []}
    
    async for event in self._graph.astream(initial_state, stream_mode="updates"):
        node_name = list(event.keys())[0]
        node_data = event[node_name]
        
        if node_name == "fetch_unindexed_documents":
            total = len(node_data.get("documents_to_process", []))
            yield ConsolidationEvent(type="found_documents", total=total)
        
        elif node_name == "batch_extract":
            processed = ...  # track progress
            yield ConsolidationEvent(type="extraction_progress", 
                                      done=processed, total=total_docs)
        
        elif node_name == "emit_events":
            yield ConsolidationEvent(type="complete", 
                                      entities=entity_count,
                                      relationships=rel_count)
    
    yield ConsolidationEvent(type="done")
```

**2.2 Wire Prometheus metrics**:
```python
METRIC_CONSOLIDATION_DURATION = Histogram(
    "synapse_consolidation_duration_seconds",
    "Total consolidation duration per org", buckets=[60, 120, 300, 600, 1800, 3600]
)
METRIC_CONSOLIDATION_DOCUMENTS = Counter(
    "synapse_consolidation_documents_total",
    "Documents processed per run", ["status"]
)
METRIC_CONSOLIDATION_ENTITIES = Counter(
    "synapse_consolidation_entities_total",
    "Entities created/updated per run"
)

# In run_consolidation():
start = time.monotonic()
try:
    result = await self._graph.ainvoke(initial_state, config)
    duration = time.monotonic() - start
    METRIC_CONSOLIDATION_DURATION.observe(duration)
    METRIC_CONSOLIDATION_DOCUMENTS.labels(status="success").inc(
        len(result.get("documents_to_process", []))
    )
except Exception:
    METRIC_CONSOLIDATION_DOCUMENTS.labels(status="failed").inc()
    raise
```

### Phase 3: Deduplication & Cost Optimization (Days 5-6)

**3.1 Extract shared staleness utility** — `backend/app/services/utils/staleness.py`:
```python
# Shared module — import by both consolidation.py and staleness.py

def compute_staleness_score(
    days_since_update: float,
    access_frequency: float,
    relationship_count: int,
    is_orphan: bool,
    content_type: str = "document"
) -> float:
    """Compute composite staleness score (0-100).
    
    Factors:
    - Age (days since last update): higher = more stale
    - Access frequency: rarely accessed = more stale  
    - Relationship count: fewer connections = more stale
    - Orphan status: no incoming links = more stale
    """
    age_score = min(100, days_since_update / 180 * 100)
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
```

**3.2 Add content-hash skip for consolidated entities**:
```python
async def _build_from_document_skip_if_unchanged(self, doc, org_id):
    """Skip extraction if document content hasn't changed since last processing."""
    
    current_hash = hashlib.sha256(doc.content.encode()).hexdigest()
    
    if doc.content_hash == current_hash and doc.last_kg_processed_at:
        logger.info(f"Skipping unchanged document {doc.id}")
        METRIC_CONSOLIDATION_SKIPPED.inc()
        return {"skipped": True}
    
    # Normal processing
    result = await self._builder.build_from_document(doc, org_id)
    
    # Update hash on success
    doc.content_hash = current_hash
    await db.flush()
    return result
```

**3.3 Fix `current_batch` dead field** — Remove or use it:
```python
class ConsolidationState(TypedDict):
    # Remove current_batch — was declared but never used
    # Or USE it for tracking:
    current_batch: int  # Track which batch we're on for resume
```

---

## Cost Optimization Strategy

| Technique | Savings | Implementation |
|-----------|---------|----------------|
| **Postgres checkpointer** | 100% skip restart | Resume graph from last checkpoint on crash |
| **Content-hash skip** | 80% on unchanged docs | Skip extraction if content unchanged |
| **Shared staleness utility** | Dev time savings | Single `compute_staleness_score` maintained |
| **Error accumulation** | 100% visibility | Partial failures logged, not silent |
| **Batch processing** | 40% fewer LLM calls | Process documents in batches of 5 |

---

## Verification Criteria

- [ ] Postgres checkpointer wired: `graph.compile(checkpointer=checkpointer)` with async `AsyncPostgresSaver`
- [ ] `ConsolidationState` has `iteration_count`, `max_iterations`, `errors` fields
- [ ] Errors accumulated in state, not silently swallowed as `([], [])`
- [ ] `stream_run()` method yields node-level progress events
- [ ] `compute_staleness_score()` extracted to `app/services/utils/staleness.py` — imported by both agents
- [ ] `current_batch` field either removed or actively used
- [ ] Content-hash tracking skips unchanged documents
- [ ] Prometheus metrics wired: `synapse_consolidation_duration_seconds`, `synapse_consolidation_documents_total`, `synapse_consolidation_entities_total`
- [ ] Celery task has graceful cancellation support (not just `asyncio.run()`)
- [ ] `asyncio.CancelledError` not caught in blanket `except Exception` blocks
