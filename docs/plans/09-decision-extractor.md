# Plan 09: Decision Extractor Agent — Production-Quality Improvement

## Current State Analysis

The DecisionExtractorAgent extracts structured decisions from text (meeting transcripts, documents, chat logs) using a 3-strategy fallback chain: structured output → JSON schema → raw invoke. Standalone class (no LangGraph).

### File
- **`backend/app/services/agents/decision_extractor.py`** — 376 lines

### Architecture
```
extract(text) → 
  1. with_structured_output(ExtractedDecisionList)  [LangChain native]
  2. response_format=json_schema, model=gpt-4o-mini  [OpenAI native]
  3. invoke(prompt) → JSON.parse  [fallback]

For each decision found:
  → check_duplicate() → score_confidence() → persist → webhook dispatch → entity_link()
```

### Critical Gaps

| # | Gap | File:Line | Impact |
|---|-----|-----------|--------|
| 1 | **`gpt-4o-mini` hardcoded** for structured output path | `decision_extractor.py:266` | Can't use different model |
| 2 | **No LangGraph** — no state persistence, no streaming, no HITL | — | Can't resume interrupted extractions |
| 3 | **6000 char truncation** — arbitrary limit | `decision_extractor.py:96` | Large transcripts truncated |
| 4 | **Duplicate check only looks at last 50 decisions** | `decision_extractor.py:119` | Misses duplicates in older decisions |
| 5 | **No caching** — duplicate check hits DB + LLM every time | — | Redundant LLM calls for same content |
| 6 | **No streaming** — `extract()` blocks until complete | — | No visibility into long extractions |
| 7 | **No Prometheus metrics** wired | — | No decision extraction observability |
| 8 | **Confidence scoring is simplistic** — base 0.85 + adjustments | `decision_extractor.py:145-159` | No calibration against real outcomes |

---

## Production Target State

| Dimension | Target |
|-----------|--------|
| **Reliability** | LangGraph state persistence; model configurable |
| **Scalability** | Text truncation configurable; duplicate search across ALL historical decisions |
| **Observability** | Metrics: extraction count, confidence distribution, latency, duplicate rate |
| **Cost** | Extraction cache; duplicate check via embedding similarity (not LLM) |
| **Integration** | Entity linking accurate; webhook dispatch reliable |

---

## Architecture Changes

### 1. Optional LangGraph Integration
```
Current: Standalone class with method chain
New: Optional LangGraph StateGraph for long-running extractions:
  truncate → extract → validate → check_duplicate → link_entities → persist → emit
```

### 2. Embedding-based Duplicate Detection
```
Current: Load last 50 decisions → LLM semantic comparison
New: Embed new decision → vector search for similar → threshold-based dedup
  - Cheaper: embedding cost vs LLM cost per decision
  - Faster: ~100ms vs ~2s
  - More accurate: covers ALL historical decisions, not just last 50
```

---

## Implementation Plan

### Phase 1: Fix Critical Gaps (Days 1-2)

**1.1 Make model configurable**:
```python
class DecisionExtractorAgent:
    def __init__(self, ..., model_name: str = "gpt-4o-mini"):
        self.model_name = model_name  # Was hardcoded
    
    async def _run_structured_extraction(self, text: str) -> ExtractedDecisionList | None:
        model = get_chat_model_for_assistant(model=self.model_name)
        # ... rest of structured output logic
```

**1.2 Make truncation configurable** — Add `max_text_length: int = 6000`:
```python
class DecisionExtractorAgent:
    def __init__(self, ..., max_text_length: int = 16000):  # Was 6000
        self.max_text_length = max_text_length
    
    async def extract(self, text: str, org_id: UUID, db: AsyncSession, ...):
        if len(text) > self.max_text_length:
            logger.warning(f"Truncating text from {len(text)} to {self.max_text_length}")
            text = text[:self.max_text_length]
```

**1.3 Replace LLM duplicate check with embedding similarity**:
```python
class DecisionEmbeddingDedup:
    def __init__(self, embedder: EmbedderProtocol, qdrant: QdrantClientProtocol):
        self.embedder = embedder
        self.qdrant = qdrant
    
    async def find_duplicates(self, decision_title: str, org_id: UUID, 
                               threshold: float = 0.92) -> list[dict]:
        """Find duplicate decisions using embedding similarity."""
        
        # Embed the new decision title
        embedding = await self.embedder.aembed_query(decision_title)
        
        # Search Qdrant decisions collection
        results = await self.qdrant.search(
            collection_name=f"org_{org_id}_decisions",
            query_vector=embedding,
            limit=5,
            score_threshold=threshold
        )
        
        if results:
            logger.info(f"Found {len(results)} potential duplicates via embedding search")
            return results
        return []
```

### Phase 2: LangGraph Integration (Days 3-5)

**2.1 Create DecisionExtractionGraph** — Optional LangGraph wrapper:
```python
class DecisionExtractionGraph:
    """LangGraph for long-running decision extraction with state persistence."""
    
    class ExtractionState(TypedDict):
        text: str
        decisions: list[ExtractedDecision]
        validated: bool
        duplicate_check: dict
        entity_links: dict
        persisted_ids: list[UUID]
        errors: list[str]
        iteration: int
    
    def _build_graph(self) -> CompiledStateGraph:
        graph = StateGraph(ExtractionState)
        
        graph.add_node("truncate", self._truncate_node)
        graph.add_node("extract", self._extract_node)
        graph.add_node("validate", self._validate_node)
        graph.add_node("dedup", self._dedup_node)
        graph.add_node("link_entities", self._link_entities_node)
        graph.add_node("persist", self._persist_node)
        graph.add_node("emit_webhooks", self._emit_webhooks_node)
        
        graph.add_edge("truncate", "extract")
        graph.add_edge("extract", "validate")
        graph.add_conditional_edges("validate", 
            lambda s: "extract" if not s["validated"] and s["iteration"] < 3 else "dedup")
        graph.add_edge("dedup", "link_entities")
        graph.add_edge("link_entities", "persist")
        graph.add_edge("persist", "emit_webhooks")
        
        return graph.compile(checkpointer=MemorySaver())
```

**2.2 Add streaming for extraction progress**:
```python
async def extract_stream(self, text: str) -> AsyncIterator[ExtractionEvent]:
    """Stream extraction progress with per-decision events."""
    
    event = await self._extract_decisions(text)
    decisions = event.get("decisions", [])
    yield ExtractionEvent(type="found_decisions", count=len(decisions))
    
    for i, decision in enumerate(decisions):
        yield ExtractionEvent(type="processing_decision", index=i, title=decision.title)
        
        dup = await self._check_duplicate(decision)
        if dup:
            yield ExtractionEvent(type="duplicate_skipped", title=decision.title, existing_id=dup.id)
            continue
        
        persisted = await self._persist_decision(decision)
        yield ExtractionEvent(type="decision_created", id=persisted.id, title=decision.title)
    
    yield ExtractionEvent(type="done", total=sum(1 for d in decisions if not d.get("duplicate")))
```

### Phase 3: Observability & Cost Optimization (Days 6-7)

**3.1 Wire Prometheus metrics**:
```python
METRIC_DECISIONS_EXTRACTED = Counter(
    "synapse_decisions_extracted_total",
    "Decisions extracted by agent", ["status"]
)
METRIC_DECISIONS_EXTRACTION_LATENCY = Histogram(
    "synapse_decisions_extraction_latency_seconds",
    "Extraction latency", buckets=[1, 2.5, 5, 10, 30, 60]
)
METRIC_DECISIONS_CONFIDENCE = Histogram(
    "synapse_decisions_confidence",
    "Confidence scores for extracted decisions",
    buckets=[0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95, 1.0]
)
```

**3.2 Add extraction cache**:
```python
class ExtractionCache:
    async def get_extraction(self, text_hash: str) -> list[ExtractedDecision] | None:
        key = f"decision:extract:{text_hash}"
        data = await self.redis.get(key)
        if data:
            return [ExtractedDecision(**d) for d in json.loads(data)]
        return None
    
    async def set_extraction(self, text_hash: str, decisions: list[ExtractedDecision]):
        key = f"decision:extract:{text_hash}"
        await self.redis.setex(key, 86400, json.dumps([d.model_dump() for d in decisions]))
```

---

## Cost Optimization Strategy

| Technique | Savings | Implementation |
|-----------|---------|----------------|
| **Embedding-based dedup** | 90% cheaper than LLM | Vector search ($0.0001/query) vs LLM ($0.01/check) |
| **Extraction cache** | 80% on repeated content | Cache extracted decisions for 24h by content hash |
| **Configurable model** | 90% cheaper | Use `gpt-4o-mini` by default, `gpt-4o` only for complex docs |
| **Duplicate search across all** | Catches more duplicates | Embedding search is O(1) per query, scales to millions |
| **Confidence calibration** | Better accuracy | Track actual vs predicted confidence, adjust thresholds |

---

## Verification Criteria

- [ ] Model name configurable via constructor (not hardcoded `gpt-4o-mini`)
- [ ] Text truncation limit configurable (default 16000, was 6000)
- [ ] Duplicate detection uses embedding similarity, not LLM semantic comparison
- [ ] Extraction cache (Redis) implemented and active
- [ ] LangGraph wrapper available as alternative to standalone class
- [ ] Streaming extraction with per-decision progress events
- [ ] All 3 Prometheus metrics wired: `synapse_decisions_extracted_total`, `synapse_decisions_extraction_latency_seconds`, `synapse_decisions_confidence`
- [ ] Entity linking uses batch queries (not N individual lookups)
- [ ] `asyncio.CancelledError` not caught in blanket `except Exception` blocks
