# Synapse Backend — Production-Grade Upgrade Plan

> **Goal:** Transform the Synapse backend from a well-scaffolded prototype into a production-level AI application — the caliber of Notion AI, Glean, or Guru — by identifying every gap, weakness, and missing depth and replacing them with best-in-class implementations. No small improvements — every section should reach the level a real enterprise user would trust with their institutional knowledge.

---

## Executive Summary of Findings

After deep analysis of every backend file against the architecture docs, here is the honest state:

| Area | Current State | Target State |
|------|--------------|--------------|
| LangGraph Assistant | Basic ReAct loop, model called TWICE per message (bug), no memory, no supervisor routing | Full supervisor → multi-agent dispatch, persistent memory, streaming tool events, HITL |
| Query Reasoning | Service classes exist but not wired to Qdrant prefetch API, BM25 is an in-memory hack | Real Qdrant hybrid search with prefetch+RRF, intent-aware weights, Cohere rerank-v4 |
| Knowledge Graph Extractor | Good Pydantic schema, PGC chunking, retry logic | Add async parallel batch extraction, streaming progress, more entity types |
| Knowledge Graph Resolver | 4-stage waterfall exists but cross-encoder is never instantiated | Wire real cross-encoder (sentence-transformers), add fuzzy match stage |
| Knowledge Graph Builder | Core pipeline good, nightly consolidation thin | Add parallel document processing, Celery task per document, SCD-2 versioning triggers |
| Knowledge Graph Querier | Recursive CTE good, find_by_name uses ILIKE only | Add full-text + embedding hybrid search, path-finding, temporal queries |
| Conflict Detection Agent | Pipeline exists but Slack alert is a log stub, HITL interrupt not wired to API | Real Slack HTTP call, email dispatch, DB-persisted HITL state, websocket notification |
| Consolidation Agent | 48-line stub that calls builder.nightly_consolidation | Full LangGraph StateGraph: fetch unindexed → extract → resolve → synthesize summaries → cross-ref → staleness |
| Decision Extractor Agent | Single LLM call, basic JSON parse | Structured output with Pydantic, confidence scoring, auto-link to entities in KG, timeline integration |
| Staleness Agent | Simple age threshold only | Multi-factor score (age + contradiction + update frequency + access pattern + source reliability), scheduled Celery beat |
| Supervisor Agent | Classifies intent, returns dict, never actually dispatches | Wire to real sub-agents, stream results back, track routing decisions |
| Webhook Dispatcher | 67-line wrapper: dispatch() returns 1 always | Full circuit breaker, exponential retry with Celery, delivery log, HMAC signing |
| Onboarding Service | Basic entity search → step creation | LLM-driven path synthesis, role-aware document surfacing, interactive Q&A agent |
| Analytics Service | Event counts from DB | Search insights (popular queries, zero-results), knowledge gap detection, trend analysis, heatmaps |
| Eval Service | RAGAS wrapper exists with golden dataset | Wire to real answer_fn (live query pipeline), persist EvaluationRun to DB, CI/CD integration |
| RAG Retrieval | Vector search + BM25 heuristic fusion | Replace with Qdrant native prefetch+RRF, contextual compression, parent-child chunking |
| Connector Tokens | Stored as plaintext in DB | Encrypt at rest with Fernet key, refresh token auto-rotation via Celery beat |
| Permission System | _validate_org_access called without await in multiple routes | Fix all await bugs, implement full RBAC matrix from ARCHITECTURE.md |
| Search Route | Wired but retrieves only by filename for "related", suggest limited | Full semantic suggest, graph-traversal-enhanced retrieval, query logging |

---

## Part 1: Critical Bugs to Fix First (Before Any Feature Work)

> [!CAUTION]
> These are correctness and security bugs. Fix before anything else.

### 1.1 — Missing `await` on org validation (security hole)

**Problem:** `_validate_org_access` is defined `async def` but called without `await` in several route files. The audit report identified: `knowledge/entities.py`, `decisions/endpoints.py`, `conflicts/endpoints.py`, `connectors.py`.

**Fix:** Audit every route file, add `await` everywhere. Add a ruff rule to catch un-awaited async calls.

### 1.2 — Double LLM call in langgraph_assistant.py

**Problem:** Lines 131–134 call `model.invoke(messages)` TWICE inside `_agent_node`. First call result is discarded, second call result is used. Every user message costs 2x tokens.

**Fix:** Remove the first `model.invoke(messages)` call at line 131, keep only the one inside the `logfire.span`.

### 1.3 — MemorySaver is in-memory (conversation history lost on restart)

**Problem:** `LangGraphAssistant.__init__` uses `MemorySaver()` — a non-persistent in-memory checkpointer. Every server restart wipes all conversation threads.

**Fix:** Replace with `AsyncPostgresSaver` (langgraph-checkpoint-postgres) using the existing DB connection pool. Conversation threads persist across restarts.

### 1.4 — BM25 is rebuilt from scratch per query (O(n) every request)

**Problem:** `_bm25_search` in `retrieval.py` fetches all documents then builds a `BM25Okapi` index per query call. For orgs with 10,000+ documents this is catastrophically slow.

**Fix:** Use Qdrant's built-in sparse vector / BM25 capabilities via the `prefetch` API (already documented in `03-query-reasoning.md`). Remove the `rank_bm25` implementation entirely.

---

## Part 2: AI Layer — Full Production Rewrite

### 2.1 — LangGraph Multi-Agent Architecture

**Current:** Single `LangGraphAssistant` ReAct loop. Supervisor exists but never dispatches to real agents.

**Target:** Full supervisor → sub-agent dispatch with shared Qdrant + DB context.

#### [REWRITE] `app/agents/langgraph_assistant.py`
- Fix double LLM call bug
- Add `AsyncPostgresSaver` checkpointer
- Wire agent to org_id context (filter Qdrant searches by org)
- Add `max_iterations` guard to prevent infinite tool loops (currently unbounded)
- Add structured streaming: emit `tool_start`, `tool_end`, `token`, `citations`, `done` events
- Add per-message token counting with cost tracking
- Persist tool calls to `tool_calls` table after each agent run

#### [NEW] `app/agents/graph.py` — Master Agent Graph

Production LangGraph architecture:
```
SupervisorNode
    ├── QueryAgentSubgraph (hybrid search + graph + synthesis)
    ├── ConflictAgentSubgraph (already exists, wire it)
    ├── DecisionExtractorSubgraph (extract + store + link)
    ├── ConsolidationSubgraph (full nightly pipeline)
    └── OnboardingAgentSubgraph (LLM path + Q&A)
```

Each subgraph shares:
- Org-scoped Qdrant collection
- PostgreSQL session via injected dependency
- LangSmith tracing via `LANGCHAIN_TRACING_V2`
- Logfire spans per node

#### [REWRITE] `app/services/agents/supervisor.py`
- Replace string return with `Command(goto=agent_name)`
- Add confidence score to routing decision
- Add fallback: if confidence < 0.6, default to QueryAgent
- Log routing decision to `analytics_events` table for dashboard

#### [REWRITE] `app/services/agents/consolidation.py`

Current is 48 lines wrapping one function call. Needs full LangGraph StateGraph:

**Nodes:**
1. `fetch_unindexed_documents` — query `unified_documents WHERE is_indexed = FALSE`
2. `batch_extract` — EntityExtractor.extract_with_retry (parallel, 5 docs at a time)
3. `resolve_entities` — EntityResolver waterfall per batch
4. `synthesize_entity_summaries` — LLM summary per new entity cluster
5. `cross_reference` — compare new entities vs existing → create conflicts if contradictory
6. `run_staleness_check` — compute staleness scores for affected entities
7. `emit_events` — fire `knowledge.graph.updated` webhook

**State:**
```python
class ConsolidationState(TypedDict):
    org_id: UUID
    documents_to_process: list[UUID]
    current_batch: int
    extracted_entities: list[ExtractedEntity]
    resolved_entities: list[ResolutionResult]
    new_conflicts: list[UUID]
    staleness_updates: list[dict]
    summary: dict[str, Any]
```

### 2.2 — Query Reasoning — Full Production Pipeline

**Current:** `HybridSearchService.search()` calls `retrieval.retrieve()` which does vector search + rebuilds BM25 per call.

**Target:** Qdrant native hybrid search + intent routing + Cohere rerank.

#### [REWRITE] `app/services/query_reasoning.py`

**`HybridSearchService`** — use Qdrant prefetch API (single network call):

```python
async def search(self, query: str, org_id: UUID, *, top_k: int = 8):
    points = await self.qdrant.query_points(
        collection_name=f"org_{org_id}_documents",
        prefetch=[
            Prefetch(query=Document(text=query, model="BAAI/bge-large-en-v1.5"), using="dense", limit=50),
            Prefetch(query=Document(text=query, model="Qdrant/bm25"), using="sparse", limit=50),
        ],
        query=FusionQuery(fusion=Fusion.RRF),
        filter=Filter(must=[FieldCondition(key="org_id", match=MatchValue(value=str(org_id)))]),
        limit=top_k * 3,
        with_payload=True,
    )
    return await self.reranker.rerank(query, points, top_k=top_k)
```

**`IntentClassifier`** — add Redis caching (same query = same intent for 60s):

```python
async def classify(self, query: str) -> IntentWeights:
    cache_key = f"intent:{hashlib.md5(query.encode()).hexdigest()}"
    cached = await self.redis.get(cache_key)
    if cached:
        return IntentWeights(**json.loads(cached))
    intent = await self.llm.invoke_structured(INTENT_PROMPT, response_model=IntentWeights)
    await self.redis.setex(cache_key, 60, intent.model_dump_json())
    return intent
```

**`MultiHopRetriever`** — add 3-way routing by complexity:
- ≤2 hops: hybrid search only
- 3-5 hops: decompose + parallel asyncio.gather + RRF merge
- ≥6 hops: graph DB traversal (recursive CTE) + vector retrieval

**`GraphEnhancedRetriever`** — complete the wiring:
- Extract entities from query (EntityExtractor)
- Find them in KG + expand 1-2 hops via GraphQuerier
- Retrieve their `source_document_ids` from `unified_documents`
- Merge with vector results and rerank

**`AnswerSynthesizer`** improvements:
- Add confidence score to response (based on citation relevance scores)
- Add `conflicting_information` flag if citations contradict each other (check conflicts table)
- Add `knowledge_gap` flag if 0 citations found
- Log every query to `search_query_logs` table (currently never inserts)

### 2.3 — Conflict Detection — Complete Production Wiring

**Current:** Full LangGraph pipeline exists, but Slack alert is `logger.info("Would send...")`, HITL interrupt is never surfaced to API, and the Qdrant claims collection is never created.

#### [MODIFY] `app/services/agents/conflict_detection.py`

1. **Real Slack dispatch:** Use `httpx.AsyncClient` with Slack Block Kit payload
2. **HITL surfacing:** When `interrupt()` fires, Celery task pauses and emits WebSocket event to org admins. Admin POSTs to `/api/v1/conflicts/{id}/approve` which resumes the graph via `graph.update_state(...)`
3. **Claims indexing:** After claim extraction, upsert each claim as a Qdrant point in `org_{id}_claims` collection
4. **Detection confidence:** Add numerical confidence score to each contradiction (not just severity label)
5. **False positive learning:** When user marks conflict as `false_positive`, record the claim pair in feedback table

#### [NEW] `app/api/routes/v1/conflicts/hitl.py`
- `POST /conflicts/{id}/approve` — resume interrupted LangGraph graph
- `POST /conflicts/{id}/dismiss` — mark conflict dismissed, resume with dismiss
- `GET /conflicts/{id}/pending-approval` — check if conflict awaits HITL

### 2.4 — Staleness Agent — Multi-Factor Scoring

**Current:** `compute_staleness_score` uses age only.

**Target:** Full multi-factor composite score:

```python
def compute_staleness_score(
    age_days: int,
    has_contradiction: bool = False,
    update_frequency_days: float | None = None,
    source_is_active: bool = True,
    access_count_30d: int = 0,
) -> float:
    age_score = min(1.0, math.log(age_days + 1, 2) / math.log(730 + 1, 2))  # 40%
    contradiction_score = 1.0 if has_contradiction else 0.0  # 30%
    if update_frequency_days and update_frequency_days > 0:
        freq_score = min(1.0, age_days / (update_frequency_days * 3))
    else:
        freq_score = 0.5 if not source_is_active else 0.0  # 15%
    source_score = 0.0 if source_is_active else 0.5  # 10%
    access_score = 1.0 - min(1.0, access_count_30d / 100) * (1 - min(1.0, age_days / 365))  # 5%
    return (
        age_score * 0.40 + contradiction_score * 0.30
        + freq_score * 0.15 + source_score * 0.10 + access_score * 0.05
    )
```

**StalenessAgent additions:**
- Run as Celery periodic task (daily at 2am via Celery beat)
- Process documents in batches of 100 (currently processes all at once, no pagination)
- Prioritize review queue by `staleness_score * access_count`
- Emit `staleness.flagged` webhook event per newly flagged document
- Support entity-level staleness (not just documents)

### 2.5 — Decision Extractor — Structured Output + KG Linking

**Current:** LLM call → regex JSON parse → return list.

#### [REWRITE] `app/services/agents/decision_extractor.py`

1. **Structured output:** Use OpenAI structured output with Pydantic model (no regex parsing):

```python
class ExtractedDecision(BaseModel):
    title: str = Field(description="Short title for the decision")
    description: str = Field(description="What was decided")
    rationale: str | None
    alternatives: list[str] = Field(default_factory=list)
    decided_by: str | None
    constraints: str | None
    decision_type: Literal["architectural", "process", "strategy", "technical", "hiring", "budget"]
    decided_at: date | None
    confidence: float = Field(ge=0.0, le=1.0)
```

2. **KG linking:** Resolve `decided_by` against KG entities, store `decided_by_entity_id`
3. **Tag extraction:** LLM extracts tags, stored in `decisions.tags` JSONB column
4. **Timeline event:** Every created decision fires `decision.created` webhook
5. **Deduplication:** Semantic search against existing decisions before creating (similarity > 0.92 → skip)

### 2.6 — Onboarding Agent — Full LLM-Driven Path

**Current:** 85-line service: entity search → basic step title generation.

#### [REWRITE] `app/services/onboarding_service.py` + `app/services/agents/onboarding.py`

**Path generation pipeline:**
1. **Role analysis:** LLM identifies critical knowledge domains for the role
2. **Knowledge gap assessment:** Query KG for entities per domain, find underrepresented areas
3. **Prioritized step generation:** LLM creates ordered learning steps with `title`, `query`, `expected_outcomes`, `relevant_entities`, `estimated_minutes`
4. **Interactive Q&A:** `OnboardingAgent.ask(path_id, question)` uses path entity context to answer with citations
5. **Progress tracking:** Re-score knowledge coverage as user completes steps

**New API endpoints:**
- `POST /onboarding/ask` — Q&A within a path context
- `GET /onboarding/paths/{id}/progress` — detailed progress with coverage metrics

### 2.7 — Analytics — Full Dashboard Data

**Current:** Basic event counts + recent decisions.

#### [REWRITE] `app/services/analytics_service.py`

**New dashboard metrics:**
- `popular_queries`: top 10 queries by frequency (30-day window from `search_query_logs`)
- `zero_result_queries`: queries returning 0 citations (knowledge gaps)
- `avg_response_time_ms`: p50, p95, p99 breakdown
- `knowledge_coverage`: ratio of entity types with ≥3 source documents
- `connector_health`: per-connector sync success rate (last 7 days)
- `conflict_resolution_rate`: conflicts resolved / total conflicts (30d)
- `staleness_distribution`: document counts by staleness bucket (fresh/aging/stale/critical)
- `entity_growth`: new entities per week (last 8 weeks)
- `decision_velocity`: decisions created per week (last 8 weeks)

**Knowledge Gap clustering:**
- Find zero-result queries in `search_query_logs`
- Cluster similar queries via embedding similarity
- Return `{topic, query_count, suggested_action}` per cluster

---

## Part 3: Knowledge Graph — Production Depth

### 3.1 — Extractor: Parallel Processing + More Entity Types

#### [MODIFY] `app/services/knowledge_graph/extractor.py`

1. **Parallel batch extraction** with semaphore-controlled concurrency:
```python
async def extract_parallel(self, chunks: list[str], llm, max_concurrent: int = 3):
    semaphore = asyncio.Semaphore(max_concurrent)
    async def extract_one(chunk: str):
        async with semaphore:
            return await self.extract_with_retry([chunk], llm)
    return await asyncio.gather(*[extract_one(c) for c in chunks])
```

2. **Additional entity types:** `meeting`, `decision`, `process`, `system`, `api_endpoint`, `repository`, `ticket`, `customer`
3. **Temporal extraction:** Extract `valid_from` / `valid_until` for time-bound claims
4. **Quote attribution:** Track which author/user made each claim from document metadata

### 3.2 — Resolver: Wire Real Cross-Encoder

#### [MODIFY] `app/services/knowledge_graph/resolver.py`

1. **Wire cross-encoder:** `CrossEncoderProtocol` is defined but never instantiated. Wire `sentence-transformers/cross-encoder/ms-marco-MiniLM-L-6-v2`:
```python
class CrossEncoderService:
    async def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
        return self._model.predict(pairs).tolist()
```

2. **Fuzzy match pre-filter:** Before embedding search, run Levenshtein distance (rapidfuzz). Edit distance < 3 + same entity_type → auto-merge without LLM
3. **Entity type consistency:** Never merge `person` with `team` even if names match exactly
4. **Resolution feedback loop:** Record manual merges as training examples for calibration

### 3.3 — Builder: Celery Integration + Incremental

#### [MODIFY] `app/services/knowledge_graph/builder.py`

1. **Celery task per document** instead of sequential processing in `nightly_consolidation`
2. **Incremental processing:** Track `last_kg_processed_at` on `unified_documents`. Skip if `source_updated_at <= last_kg_processed_at`
3. **Relationship deduplication:** Check existence before creating (same source+target+type → update metadata only)
4. **Entity description synthesis:** After resolution, run LLM to write/update `description` from all source_quotes

### 3.4 — Querier: Embedding-Enhanced Search

#### [MODIFY] `app/services/knowledge_graph/querier.py`

1. **`find_by_name` improvement:** Add Qdrant embedding search as Stage 2 after ILIKE
2. **Natural language graph query:** Implement properly — extract entities from query, traverse graph, return nodes+edges for visualization
3. **`search_by_query` entity_type filter:** Move from client-side to DB WHERE clause

---

## Part 4: Connector System — Production Hardening

### 4.1 — Token Encryption at Rest

#### [NEW] `app/services/token_encryption.py`

```python
from cryptography.fernet import Fernet

class TokenEncryptionService:
    def encrypt(self, token: str) -> str: ...
    def decrypt(self, encrypted: str) -> str: ...
```

Add `TOKEN_ENCRYPTION_KEY` (Fernet key) to settings. New Alembic migration to encrypt existing tokens.

### 4.2 — Token Auto-Refresh via Celery Beat

Add Celery beat task running every 30 minutes to refresh tokens expiring within 1 hour.

### 4.3 — Outbound Webhook Reliability Engine

#### [REWRITE] `app/services/webhook_dispatcher.py`

Replace 67-line stub with:
- Circuit breaker state in Redis (open after 5 consecutive failures, resets after 5 minutes)
- `WebhookDelivery` DB record per dispatch attempt (status: pending → delivered/failed)
- Queue delivery as Celery task with exponential retry (delays: 1s, 5s, 25s, 125s, 625s)
- HMAC-SHA256 payload signing on delivery

#### [NEW] `app/worker/tasks/webhook_tasks.py`

Celery task `deliver_webhook(delivery_id)` handles actual HTTP delivery with retry + circuit breaker logic.

### 4.4 — Incoming Webhook Event Processing

Per-connector event processors that trigger downstream actions:
- Notion page updated → re-ingest document → trigger KG processing task
- GitHub PR merged → extract decisions from PR description via DecisionExtractorAgent
- Slack message in designated channels → extract decisions + updates
- Jira issue resolved → update related entity properties in KG

---

## Part 5: RAG Pipeline — Qdrant Native Hybrid

### 5.1 — Replace BM25 Hack with Qdrant Prefetch

#### [REWRITE] `app/rag/retrieval.py`

Remove `_bm25_search` and `_bm25_index`. Add `retrieve_hybrid` method using Qdrant `query_points` with `prefetch` for native dense + sparse fusion via RRF in a single API call.

### 5.2 — Parent-Child Chunking Strategy

#### [MODIFY] `app/rag/documents.py`

- **Parent chunks:** 2048 tokens, stored with full context
- **Child chunks:** 256 tokens, indexed in Qdrant for retrieval precision
- When child chunk is retrieved, return its parent chunk as context for generation

### 5.3 — Contextual Embeddings

Before embedding each chunk, prepend document-level context (title, author, date, summary) to each chunk text. This dramatically improves retrieval for context-ambiguous chunks.

---

## Part 6: Permission System — Full RBAC Matrix

#### [NEW] `app/core/permissions.py`

Implement the RBAC matrix from ARCHITECTURE.md Part 6 as a `PERMISSION_MATRIX` dict mapping `(Resource, Action)` → `set[role_name]`. Replace all `_validate_org_access` calls with `await require_permission(db, user, org_id, resource, action)`.

Resources: `connector`, `knowledge_graph`, `decision`, `conflict`, `staleness_review`, `analytics`, `onboarding`, `eval`

Actions: `create`, `read`, `update`, `delete`, `trigger_sync`, `merge`, `resolve`, `archive`, `generate`

---

## Part 7: Observability — Complete Wiring

### 7.1 — LangSmith Per-Agent Projects

Tag every graph run with `org_id`, `user_id`, `conversation_id`, `agent_version`. Use separate LangSmith project per agent for clean cost tracking.

### 7.2 — Prometheus Latency Histograms

#### [MODIFY] `app/core/metrics.py`

Add `Histogram` metrics (not just counters) for:
- `synapse_agent_latency_seconds` by `agent_name`
- `synapse_rag_retrieval_latency_seconds` by `mode`
- `synapse_kg_extraction_latency_seconds` by `chunk_count`
- `synapse_connector_sync_duration_seconds` by `connector_type`

### 7.3 — Structured JSON Logging

#### [NEW] `app/core/logging_config.py`

Configure `structlog` with JSON output, context vars for `org_id` and `user_id`, propagated through all service calls.

---

## Part 8: Database — Schema Improvements

### 8.1 — Missing Performance Indexes

```sql
-- Analytics queries
CREATE INDEX CONCURRENTLY idx_search_logs_org_date
    ON search_query_logs(organization_id, created_at DESC);

-- Timeline queries
CREATE INDEX CONCURRENTLY idx_decisions_decided_at
    ON decisions(organization_id, decided_at DESC NULLS LAST);

-- Consolidation queries
CREATE INDEX CONCURRENTLY idx_unified_docs_not_indexed
    ON unified_documents(organization_id, is_indexed)
    WHERE is_indexed = FALSE;

-- Connector run status checks
CREATE INDEX CONCURRENTLY idx_connector_runs_status
    ON connector_runs(connector_id, status, created_at DESC);

-- Entity alias fast lookup
CREATE INDEX CONCURRENTLY idx_entity_aliases_normalized
    ON entity_aliases(organization_id, normalized_alias);
```

### 8.2 — Missing Table: extracted_claims

The conflict detection agent searches `org_{id}_claims` in Qdrant but there's no PostgreSQL tracking table. Add:

```sql
CREATE TABLE extracted_claims (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    document_id UUID REFERENCES unified_documents(id) ON DELETE CASCADE,
    claim_text TEXT NOT NULL,
    subject VARCHAR(512),
    predicate TEXT,
    certainty VARCHAR(20),    -- definitive|tentative|ambiguous
    vector_point_id UUID,     -- Qdrant point ID in org claims collection
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_claims_org_doc ON extracted_claims(organization_id, document_id);
```

### 8.3 — Wire Query Log Insertion

`search_query_logs` model exists but `QueryAnalyticsService.log_query` never actually inserts records. Wire the actual `db.add(SearchQueryLog(...))` + `await db.flush()` call, and add a knowledge gap `AnalyticsEvent` for zero-result queries.

---

## Part 9: Testing — Production Test Suite

### 9.1 — Fix Backend Tests

- Add `fastapi_pagination` to dev dependencies (declared but not installed)
- Add `pytest-asyncio` mode = `auto` to `pyproject.toml`

### 9.2 — New Tests Needed

**Unit Tests:**
- `test_staleness_scoring.py` — every factor combination
- `test_entity_resolver.py` — 4-stage waterfall with mocks
- `test_conflict_claim_extractor.py` — JSON parse failure cases
- `test_hybrid_search.py` — Qdrant mock + RRF fusion logic
- `test_decision_extractor.py` — structured output validation
- `test_permission_matrix.py` — every role + resource + action combination

**Integration Tests:**
- `test_search_pipeline.py` — full ask → retrieve → synthesize → log
- `test_conflict_pipeline.py` — document ingestion → conflict detection → alert
- `test_kg_pipeline.py` — document → extract → resolve → store → query
- `test_connector_oauth.py` — full OAuth flow mock

**Contract Tests:**
- Verify every `app/schemas/` model matches OpenAPI spec
- CI step that regenerates API types and fails on drift

---

## Implementation Priority Order

### Phase 1: Correctness (Week 1) — Fix the Bugs
1. Fix double LLM call bug in `langgraph_assistant.py`
2. Fix all missing `await` on org validation across routes
3. Implement `AsyncPostgresSaver` for LangGraph
4. Add `extracted_claims` table + Alembic migration
5. Wire real query log insertion in `QueryAnalyticsService`

### Phase 2: Core AI Layer (Weeks 2-3) — Make It Actually Work
6. Rewrite `HybridSearchService` with Qdrant prefetch API
7. Complete `ConsolidationAgent` as full LangGraph StateGraph (7 nodes)
8. Rewrite `DecisionExtractorAgent` with structured output + KG linking
9. Complete `StalenessAgent` multi-factor scoring + Celery beat schedule
10. Wire real Slack HTTP dispatch in ConflictAlertService

### Phase 3: Production Hardening (Weeks 3-4) — Make It Reliable
11. Token encryption with Fernet + migration
12. Webhook reliability engine (circuit breaker + exponential retry)
13. Full RBAC permission matrix implementation
14. Cross-encoder wiring for `EntityResolver`
15. Parent-child chunking in RAG pipeline

### Phase 4: Analytics and Observability (Week 4)
16. Complete analytics dashboard with all 9 new metrics
17. Knowledge gap detection and embedding-based clustering
18. LangSmith per-agent project tagging
19. Prometheus latency histograms for all critical paths
20. Structured JSON logging with structlog

### Phase 5: Test Suite (Week 5)
21. Fix pytest environment (fastapi_pagination)
22. Unit tests for all critical services
23. Integration tests for 4 flagship flows
24. Contract tests between frontend/backend schemas

---

## Open Questions

> [!IMPORTANT]
> Need answers before Phase 2 begins:

1. **LLM Provider:** Primary model for extraction — GPT-4o or GPT-4o-mini? Should we support Anthropic/Gemini as fallbacks via LangChain?

2. **Qdrant Collections:** Do `org_{id}_entities` and `org_{id}_claims` need to be separate Qdrant collections, or use the same collection with metadata filtering?

3. **Cross-encoder hosting:** `ms-marco-MiniLM-L-6-v2` needs ~500MB RAM. Deploy inside backend container or as a separate model service?

4. **Celery beat schedule:** Desired cadence for (a) nightly consolidation, (b) staleness scan, (c) token refresh check?

5. **HITL approval UX:** When a high-severity conflict requires human approval — real-time WebSocket notification to org admins, or periodic polling from frontend?

6. **Token encryption migration:** Existing connectors have plaintext tokens. Encrypt-on-read (lazy) or run a one-time migration script?
