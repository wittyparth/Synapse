# Plan 04: Knowledge Graph Resolver — Production-Quality Improvement

## Current State Analysis

The EntityResolver performs 4-stage entity resolution: exact match → embedding similarity → cross-encoder reranking → LLM verification. Uses Protocol-based dependency injection for full testability.

### File
- **`backend/app/services/knowledge_graph/resolver.py`** — ~480 lines

### Architecture
```
Input → Stage 1 (Exact) → Stage 2 (Embedding) → Stage 3 (Cross-encoder) → Stage 4 (LLM) → Decision
         |─── optional ───|─── optional ───|───── optional ─────|──── optional ───|
         
Output: MERGE | ALIAS | CREATE_NEW
```

### Critical Gaps

| # | Gap | File:Line | Impact |
|---|-----|-----------|--------|
| 1 | **Stage 1 fuzzy pre-filter is dead code** — `pass` at line 278 instead of actual rapidfuzz logic | `resolver.py:278` | Missed merge opportunities |
| 2 | **Cross-encoder loaded at constructor time** | `resolver.py:182-189` | Slows DI instantiation by 2-5s |
| 3 | **Hardcoded Qdrant score_threshold=0.7** | `resolver.py:311` | Not configurable per org/use case |
| 4 | **Collection name hardcoded**: `f"org_{org_id}_entities"` | `resolver.py:307` | Brittle if convention changes |
| 5 | **Duplicated EntityRepoProtocol** — defined in both `resolver.py:76` and `builder.py:34` with different method signatures | `resolver.py:76`, `builder.py:34` | Dual maintenance burden |
| 6 | **No batch resolution** — resolves each entity one at a time | — | Sequential bottleneck in builder pipeline |
| 7 | **No caching** for embedding search or cross-encoder results | — | Redundant Qdrant calls for same entity |
| 8 | **Type compatibility only has 3 denials** | `resolver.py:465-479` | Misses many incompatible merge pairs |

---

## Production Target State

| Dimension | Target |
|-----------|--------|
| **Speed** | Batch resolution (10-20 entities/LLM call) instead of sequential |
| **Coverage** | Fuzzy pre-filter active and catching 90%+ of obvious merges before LLM |
| **Configurability** | Score thresholds, compatible types, collection names all configurable |
| **Efficiency** | Embedding results cached; cross-encoder scores cached; LLM bypassed for unambiguous cases |
| **Maintainability** | Single `EntityRepoProtocol` shared between resolver and builder |
| **Accuracy** | Wider type compatibility matrix; ML-based confidence calibration |

---

## Architecture Changes

### 1. Batch Resolution Pipeline
```python
# Current: resolve_entity(self, entity, org_id) → called N times sequentially
# New: resolve_batch(self, entities: list[ExtractedEntity], org_id) → list[ResolutionResult]
```

Batch pipeline:
1. Collect all names → deduplicate within batch
2. Stage 1: Bulk exact lookup (names + aliases) via `SELECT WHERE normalized_name IN (...)`
3. Stage 2: Bulk embedding search (multiple vectors in one Qdrant call)
4. Stage 3: Batch cross-encoder scoring (pairs across all candidates)
5. Stage 4: Batch LLM verification (resolve all ambiguous cases in one prompt)

### 2. Unified Protocol
Move `EntityRepoProtocol` to a shared module (`app/repositories/protocols.py`):
```python
# Single source of truth
class EntityRepoProtocol(Protocol):
    async def get_by_normalized_name(self, name: str, org_id: UUID, ...) -> GraphEntity | None: ...
    async def get_alias(self, name: str, org_id: UUID) -> EntityAlias | None: ...
    async def get_by_id(self, entity_id: UUID) -> GraphEntity | None: ...
    async def search_entities(self, query: str, org_id: UUID, limit: int = 10) -> list[GraphEntity]: ...
    async def create_entity(self, db, *, organization_id, name, ...) -> GraphEntity: ...
    async def update_entity(self, db, entity_id, **kwargs) -> GraphEntity: ...
    async def create_alias(self, db, *, entity_id, name, ...) -> EntityAlias: ...
    async def create_relationship(self, db, *, source_id, target_id, ...) -> GraphRelationship: ...
```

### 3. Caching
```
Entity Embedding Cache (Redis):
  key: "emb:entity:{org_id}:{md5(name)}"
  ttl: 86400s (24h)

Cross-encoder Score Cache (Redis):
  key: "ce:{md5(entity_a)}:{md5(entity_b)}"
  ttl: 3600s (1h)
```

---

## Implementation Plan

### Phase 1: Fix Dead Code & Bottlenecks (Days 1-2)

**1.1 Implement Stage 1 fuzzy pre-filter** — Fill in the `pass` at line 278:

```python
async def _stage1_exact_match(...):
    # ... existing code: check canonical name, alias table ...
    
    # Stage 1b: Fuzzy pre-filter (currently dead code)
    if self._rapidfuzz_available:
        # Get all canonical entity names for this org
        # Cache this list with Redis for performance
        all_entities = await self.repo.get_all_entity_names(org_id)  # NEW method needed
        
        matches = []
        for existing_name, existing_id, existing_type in all_entities:
            if not self._is_compatible_type(entity_type, existing_type):
                continue
            distance = Levenshtein.normalized_similarity(normalized_name, normalized_existing)
            if distance >= 0.85:  # threshold
                matches.append((existing_id, existing_name, distance))
        
        matches.sort(key=lambda x: x[2], reverse=True)
        if matches and matches[0][2] >= 0.95:
            # High-confidence fuzzy match → treat as exact match
            entity = await self.repo.get_by_id(matches[0][0])
            if entity:
                return ("merge", entity, 0.99)
```

**1.2 Fix cross-encoder lazy loading**:

```python
class EntityResolver:
    def __init__(self, ..., cross_encoder: CrossEncoderProtocol | None = None):
        self._cross_encoder = cross_encoder  # Accept as parameter, don't auto-wire
    
    async def _get_cross_encoder(self) -> CrossEncoderProtocol | None:
        """Lazy-load cross-encoder only when needed (Stage 3)."""
        if self._cross_encoder is not None:
            return self._cross_encoder.for_resolution() if hasattr(self._cross_encoder, 'for_resolution') else self._cross_encoder
        
        if CROSS_ENCODER_AVAILABLE:
            # Load only on first Stage 3 use
            encoder = CrossEncoderService()
            if await encoder.is_available():
                self._cross_encoder = encoder
        return self._cross_encoder
```

**1.3 Add configurable thresholds**:

```python
class ResolverConfig(BaseModel):
    qdrant_score_threshold: float = 0.7  # Was hardcoded
    embedding_search_limit: int = 10     # Was hardcoded
    llm_bypass_score: float = 0.95       # Was hardcoded 0.95
    llm_bypass_margin: float = 0.15      # Was hardcoded 0.15
    merge_threshold: float = 0.85        # Heuristic fallback
    alias_threshold: float = 0.70        # Heuristic fallback
    collection_naming: str = "org_{org_id}_entities"  # Was hardcoded format string
```

### Phase 2: Batch Resolution (Days 3-5)

**2.1 Build batch resolution pipeline**:

```python
async def resolve_batch(self, entities: list[ExtractedEntity], org_id: UUID) -> list[ResolutionResult]:
    """Resolve multiple entities in batch for efficiency."""
    
    with logfire.span("resolve_batch") as span:
        span.set_attribute("entity_count", len(entities))
        
        # Stage 1: Bulk exact match
        names_to_resolve = [(e.name, e.entity_type, normalized) for e in entities]
        exact_matches = await self._batch_stage1(names_to_resolve, org_id)
        
        # Stage 2-4 for remaining unresolved entities
        unresolved = [e for i, e in enumerate(entities) if exact_matches[i] is None]
        
        # Batch embedding search (multiple queries in one call)
        embedding_candidates = await self._batch_stage2(unresolved, org_id)
        
        # Batch cross-encoder (pairs across all unresolved)
        ce_scores = await self._batch_stage3(unresolved, embedding_candidates)
        
        # Batch LLM verification (all ambiguous cases in one prompt)
        batch_decisions = await self._batch_stage4(unresolved, ce_scores)
        
        # Merge results
        results = []
        em_idx = 0
        ue_idx = 0
        for i, entity in enumerate(entities):
            if exact_matches[i] is not None:
                results.append(ResolutionResult(action="merge", entity=exact_matches[i], confidence=1.0))
            else:
                results.append(batch_decisions[ue_idx])
                ue_idx += 1
        
        METRIC_RESOLVER_BATCH_SIZE.observe(len(entities))
        METRIC_RESOLVER_LLM_CALLS.inc(sum(1 for r in results if r.llm_used))
        
        return results
```

**2.2 Batch LLM verification** — Multiple entities in one prompt:

```python
async def _batch_stage4(self, entities, candidate_pairs) -> list[ResolutionResult]:
    """Resolve multiple entities in a single LLM call."""
    
    # Build a single prompt with multiple cases
    prompt_parts = []
    for i, (entity, candidates) in enumerate(zip(entities, candidate_pairs)):
        prompt_parts.append(f"""
CASE {i+1}:
  New entity: "{entity.name}" (type: {entity.entity_type}, context: {entity.description[:200]})
  Existing entity: "{candidates[0].name}" (type: {candidates[0].entity_type}, context: {candidates[0].description[:200]})
  Cross-encoder similarity: {candidates[0].ce_score:.3f}
""")

    prompt = BATCH_RESOLUTION_PROMPT + "\n\n".join(prompt_parts)
    
    response = await self.llm.invoke(prompt)
    
    # Parse structured output with all case decisions
    decisions = self._parse_batch_decisions(response)
    return [self._decision_to_result(decisions[i], candidates) for i, candidates in enumerate(candidate_pairs)]
```

### Phase 3: Caching & Observability (Days 6-7)

**3.1 Add caching to resolver**:

```python
class ResolverCache:
    def __init__(self, redis: Redis):
        self.redis = redis
    
    async def get_embedding(self, text: str) -> list[float] | None:
        key = f"emb:entity:{md5(text)}"
        data = await self.redis.get(key)
        return data  # Assume pickle or JSON
    
    async def set_embedding(self, text: str, embedding: list[float]):
        key = f"emb:entity:{md5(text)}"
        await self.redis.setex(key, 86400, embedding)
    
    async def get_resolution(self, entity_name: str, org_id: str) -> ResolutionResult | None:
        key = f"resolved:{org_id}:{md5(entity_name)}"
        data = await self.redis.get(key)
        return ResolutionResult.model_validate_json(data) if data else None
```

**3.2 Add Prometheus metrics**:
```python
METRIC_RESOLVER_STAGE1_HITS = Counter("synapse_resolver_stage1_hits", "Stage 1 exact match hits")
METRIC_RESOLVER_LLM_CALLS = Counter("synapse_resolver_llm_calls", "LLM calls for Stage 4")
METRIC_RESOLVER_DURATION = Histogram("synapse_resolver_duration_seconds", "Resolver pipeline duration",
                                     buckets=[.01, .05, .1, .25, .5, 1, 2.5, 5])
```

### Phase 4: Accuracy Improvements (Days 8-10)

**4.1 Expand type compatibility matrix**:
```python
# Current: Only 3 incompatible pairs (person/team, person/organization, person/company)
# New: Full compatibility matrix

ENTITY_COMPATIBILITY: dict[str, set[str]] = {
    "person": {"person", "customer"},  # Can merge person↔person, person↔customer
    "team": {"team", "system", "repository"},
    "project": {"project", "product", "system"},  # project≈product≈system
    "product": {"product", "project", "system"},
    "technology": {"technology", "system", "repository"},
    "system": {"system", "technology", "project", "product", "repository"},
    "organization": {"organization", "team"},
    "customer": {"customer", "person", "organization"},
    # Default: same type only
}

# Fallback: Same-type is ALWAYS compatible
@staticmethod
def _is_compatible_type(t1: str, t2: str) -> bool:
    if t1 == t2:
        return True
    return t2 in ENTITY_COMPATIBILITY.get(t1, set())
```

**4.2 Add confidence calibration** — Track resolution outcomes and calibrate:
```python
class ConfidenceCalibrator:
    """Adjust confidence thresholds based on historical resolution accuracy."""
    
    def __init__(self):
        self.history: list[dict] = []
    
    def record(self, action: str, confidence: float, outcome: str):
        """Record a resolution decision and its actual outcome (from manual review)."""
        self.history.append({"action": action, "confidence": confidence, "outcome": outcome})
    
    def get_calibrated_threshold(self, p_target: float = 0.95) -> float:
        """Find the confidence threshold that achieves target precision."""
        if len(self.history) < 50:
            return 0.95  # default until enough data
        # Sort by confidence, find threshold where precision >= p_target
        ...
```

---

## Cost Optimization Strategy

| Technique | Savings | Implementation |
|-----------|---------|----------------|
| **Batch resolution** | 60% fewer LLM calls | Resolve 10 entities in 1 prompt instead of 10 separate calls |
| **Stage 1 fuzzy pre-filter** | 40% bypassed LLM | Catches obvious merges (Levenshtein ≥ 0.95) before Stage 2 |
| **LLM bypass heuristics** | 50% Stage 4 bypass | If top score ≥ 0.95 or margin ≥ 0.15, skip LLM |
| **Caching** | 60% on repeated names | Embedding cache (24h) + resolution cache (1h) |
| **Cheap model for Stages 1-3** | 90% cheaper | Only Stage 4 needs reasoning; Stages 1-3 are vector ops |
| **Unified protocol** | 20% dev time savings | Single `EntityRepoProtocol` maintained in one place |

---

## Verification Criteria

- [ ] `resolver.py:278` has real rapidfuzz logic instead of `pass`
- [ ] Cross-encoder loads lazily on first Stage 3 use, not at constructor time
- [ ] All score thresholds, limits, and collection names configurable via `ResolverConfig`
- [ ] Single `EntityRepoProtocol` in `app/repositories/protocols.py`, used by both resolver and builder
- [ ] `resolve_batch()` processes 10+ entities in < 30% of sequential time
- [ ] Embedding cache returns cached results for previously resolved entities
- [ ] All 6 Prometheus metrics wired (stage1_hits, llm_calls, duration, batch_size, cache_hit, cache_miss)
- [ ] Type compatibility matrix covers all 15 entity types with reasonable combinations
- [ ] Resolution results are cached and invalidated on entity updates
- [ ] `asyncio.CancelledError` not caught in blanket `except Exception` blocks
- [ ] Batch LLM verification resolves all ambiguous cases in one prompt (when batch > 1)
