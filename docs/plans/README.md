# Synapse Production-Quality Improvement Plans

This directory contains 19 improvement plans covering every section of the Synapse backend. Each plan provides:

- **Current State Analysis** with specific file paths and line numbers
- **Critical Gaps** prioritized by severity
- **Production Target State** going beyond stated targets
- **Architecture Changes** with diagrams
- **Phased Implementation Plan** (1-3 phases per plan)
- **Cost Optimization Strategy** with estimated savings
- **Verification Criteria** for sign-off

---

## Index

| # | Plan | File | Key Focus | Lines of Analysis |
|---|------|------|-----------|-------------------|
| 01 | **LangGraph Assistant** | `01-langgraph-assistant.md` | Fix 2 critical bugs (broken import, sync-in-async), unify 3 graph implementations, add AgentBase, Prometheus, streaming, HITL | ~15,000 |
| 02 | **Query Reasoning & RAG** | `02-query-reasoning-rag.md` | Fix 5 critical bugs (graph_querier=None, sync embedding, protocol mismatch), add 3 cache layers, HyDE, MMR, guardrails | ~12,000 |
| 03 | **KG Extractor** | `03-kg-extractor.md` | Fix silent chunk truncation, add caching, configurable entity types, adaptive batching, temporal fields | ~2,500 |
| 04 | **KG Resolver** | `04-kg-resolver.md` | Fix dead code Stage 1 fuzzy pre-filter, batch resolution, caching, expanded type compatibility matrix | ~2,000 |
| 05 | **KG Builder** | `05-kg-builder.md` | Parallel entity resolution, content hash skip, paginated relationship fetch, step-level progress tracking | ~3,500 |
| 06 | **KG Querier** | `06-kg-querier.md` | Fix NL query memory explosion, push CTE filter down, 5 new API routes, subgraph cache, Pydantic serialization | ~2,200 |
| 07 | **Conflict Detection** | `07-conflict-detection.md` | Fix data integrity (records AFTER approval), remove dead code, real SMTP email, streaming, Slack circuit breaker | ~4,500 |
| 08 | **Consolidation Agent** | `08-consolidation.md` | Add Postgres checkpointer, shared staleness utility, streaming progress, content-hash skip | ~2,500 |
| 09 | **Decision Extractor** | `09-decision-extractor.md` | Configurable model, embedding-based dedup, extraction cache, optional LangGraph wrapper, streaming | ~1,500 |
| 10 | **Staleness Agent** | `10-staleness.md` | Extract shared staleness utility, fix pagination (process ALL items), caching, configurable thresholds | ~1,300 |
| 11 | **Supervisor Agent** | `11-supervisor.md` | Remove if-elif chain → AgentRegistry, structured output routing, unified streaming, dynamic threshold | ~2,000 |
| 12 | **Webhook Dispatcher** | `12-webhook-dispatcher.md` | Consolidate circuit breaker, event batching, dead letter queue, HMAC key rotation, per-webhook config | ~700 |
| 13 | **Onboarding Service** | `13-onboarding.md` | Streaming path generation, path/domain caching, LLM role detection, retrieval singleton | ~1,300 |
| 14 | **Analytics Service** | `14-analytics.md` | Embedding-based gap clustering, dashboard caching, materialized views, trend detection | ~1,000 |
| 15 | **Eval Service** | `15-eval-service.md` | 3 new metrics, async RAGAS, online eval pipeline, A/B testing, user feedback integration | ~4,000 |
| 16 | **RAG Retrieval** | `16-rag-retrieval.md` | Async embeddings, embedding cache, wire parent-child chunking, fix O(n) dedup, Rerank singleton | ~3,500 |
| 17 | **Connector Tokens** | `17-connector-tokens.md` | Token rotation policy, revocation on delete, expiry dashboard, targeted refresh, audit trail | ~800 |
| 18 | **Permission System** | `18-permission-system.md` | Permission cache, resource-level permissions, ABAC conditions, audit trail, rate limiting, DB policies | ~1,200 |
| 19 | **Search Route** | `19-search-route.md` | MULTI_HOP streaming, numpy vector ops, guardrails, MMR diversity, feedback endpoint, cost tracking | ~2,000 |

---

## Cross-Cutting Themes

### Critical Bugs to Fix First

| Priority | Bug | Affects Plans |
|----------|-----|---------------|
| P0 | `graph.py:70` — broken import `from app.tools import ALL_TOOLS` | 01 |
| P0 | `langgraph_assistant.py:134` — sync `model.invoke()` in async context | 01 |
| P0 | `conflicts/endpoints.py:136` — sync DB URL for `AsyncPostgresSaver` | 07 |
| P0 | `deps.py:605-609` — `graph_querier=None` crashes `GraphEnhancedRetriever` | 02 |
| P0 | `conflict_detection.py:851-884` — records created before HITL approval | 07 |

### Architecture Consolidation

| Current | Target | Plan |
|---------|--------|------|
| 3 independent StateGraph implementations | Single `AgentBase` with shared patterns | 01 |
| 2 competing routing systems | Unified Supervisor → MasterAgent → sub-agents | 01, 11 |
| Massive if-elif chain in supervisor | `AgentRegistry` with lazy-loaded agents | 11 |
| Duplicated `compute_staleness_score()` | Shared `utils/staleness.py` | 08, 10 |
| Duplicated circuit breaker | Shared `utils/circuit_breaker.py` | 12 |
| Duplicated `EntityRepoProtocol` | Single `repositories/protocols.py` | 04, 05 |

### Observability (Prometheus)

All 32 Prometheus metrics are defined in `core/metrics.py` but only `eval_run_counter` and `eval_metric_gauge` are currently wired. Every plan includes wiring the relevant metrics.

### Cost Optimization

Top 5 cost-saving opportunities:
1. **Embedding cache** (Redis LRU, 24h TTL) — 40-60% fewer API calls — Plans 02, 16
2. **Extraction cache** — 80% fewer LLM calls — Plans 03, 05, 09
3. **Batch resolution** — 60% fewer LLM calls — Plan 04
4. **Content-hash skip** — 90% skip on unchanged docs — Plans 05, 08
5. **Search result cache** — 30% fewer Qdrant+LLM calls — Plans 02, 16

### Implementation Order

```
Phase 1 (Days 1-5): Fix 5 P0 critical bugs + wire basic metrics
Phase 2 (Days 6-12): Add caching layers (embedding, search, extraction)
Phase 3 (Days 13-20): Architecture consolidation (AgentBase, AgentRegistry, shared utilities)
Phase 4 (Days 21-30): Streaming, HITL, and API completeness
Phase 5 (Days 31-40): Advanced features (ABAC, A/B testing, guardrails, online eval)
Phase 6 (Days 41-50): Testing, hardening, and performance optimization
```

---

> **Total Analysis**: ~62,000 lines of code analyzed across 100+ files  
> **Critical Bugs Found**: 7 (P0 - must fix before anything else)  
> **High Priority Issues**: 42  
> **Medium Priority Issues**: 35  
> **Architecture Improvements**: 15  
> **Estimated Implementation Time**: 7-8 weeks for full rollout
