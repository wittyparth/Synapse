# Synapse Build Order — Phased Execution Plan for OpenCode Agents

This document defines the exact build sequence for Synapse. It is designed for the **Sisyphus agent** to orchestrate, delegating to sub-agents (visual-engineering, ultrabrain, quick, etc.) per phase.

**Critical rule:** Each phase builds on the previous. Never jump ahead. Each feature file must be `docs/features/` verified before delegating implementation.

---

## Phase 0: Template Scaffolding (1 task)

**Goal:** Generate the base project from the vstorm template with all required components.

### 0.1 Generate Project

**Action:** Run the template generator:
```bash
pip install fastapi-fullstack
fastapi-fullstack create synapse \
  --database postgresql \
  --orm sqlmodel \
  --ai-framework langgraph \
  --llm-provider openai \
  --rag \
  --vector-store qdrant \
  --reranker cohere \
  --task-queue celery \
  --frontend nextjs \
  --enable-teams \
  --tenancy multi_org \
  --enable-billing \
  --enable-redis \
  --enable-rate-limiting \
  --enable-webhooks \
  --enable-sentry \
  --enable-prometheus \
  --enable-logfire \
  --enable-langsmith \
  --enable-email \
  --enable-file-storage \
  --enable-pagination \
  --enable-websockets \
  --enable-google-drive-ingestion \
  --enable-s3-ingestion \
  --pdf-parser pymupdf \
  --brand-color blue
```

**Delegation:** Self-execute (single command)

**Verification:**
- `cd synapse && make dev` starts all services
- Backend API accessible at `http://localhost:8000/docs`
- Frontend at `http://localhost:3000`
- Admin panel at `http://localhost:8000/admin`
- `make seed` creates admin user

---

## Phase 1: Foundation — Database Schema & Core Models

**Goal:** Add all Synapse-specific database models with migrations. No business logic yet. Just models + schemas + repositories.

**Dependencies:** Phase 0 complete

### Phase 1 Tasks

| # | File | What | Delegate To | Skill |
|---|---|------|-----------|-----|
| 1.1 | `backend/app/db/models/connector.py` | Connector + ConnectorRun models | `quick` | — |
| 1.2 | `backend/app/db/models/document.py` | UnifiedDocument + DocumentChunk models | `quick` | — |
| 1.3 | `backend/app/db/models/entity.py` | GraphEntity + EntityAlias models | `ultrabrain` | — |
| 1.4 | `backend/app/db/models/relationship.py` | GraphRelationship model | `quick` | — |
| 1.5 | `backend/app/db/models/decision.py` | Decision + DecisionOption + DecisionOutcome models | `quick` | — |
| 1.6 | `backend/app/db/models/conflict.py` | Conflict + ConflictEvidence models | `quick` | — |
| 1.7 | `backend/app/db/models/staleness.py` | StalenessReview model | `quick` | — |
| 1.8 | `backend/app/db/models/evaluation.py` | EvaluationRun + EvaluationResult models | `quick` | — |
| 1.9 | `backend/app/db/models/analytics.py` | SearchQueryLog + AnalyticsEvent + OnboardingPath models | `quick` | — |
| 1.10 | `backend/app/schemas/` all files | Pydantic schemas for all new models | `quick` | — |
| 1.11 | Alembic migration | `alembic revision --autogenerate -m "synapse_core_models"` | self | — |
| 1.12 | `backend/tests/unit/test_models.py` | Model creation + validation tests | `quick` | — |

**Verification Gates:**
- [ ] `alembic upgrade head` succeeds
- [ ] All model unit tests pass
- [ ] `lsp_diagnostics` clean on all new files
- [ ] Database tables created with correct indexes

---

## Phase 2: Connector Infrastructure

**Goal:** Implement all 6 connector services with OAuth flows, delta sync, and webhook handlers.

**Dependencies:** Phase 1 complete (need Connector model)

### Phase 2 Tasks

| # | File | What | Delegate To | Skill |
|---|---|------|-----------|-----|
| 2.1 | `backend/app/services/connectors/base.py` | BaseConnector abstract class with full interface | `ultrabrain` | — |
| 2.2 | `backend/app/services/connectors/notion.py` | Notion OAuth + search + block retrieval + webhook handler | `unspecified-high` | — |
| 2.3 | `backend/app/services/connectors/slack.py` | Slack OAuth + conversations.list/history + Events API handler | `unspecified-high` | — |
| 2.4 | `backend/app/services/connectors/github.py` | GitHub App/OAuth + issues, PRs, code search + webhook handler | `unspecified-high` | — |
| 2.5 | `backend/app/services/connectors/confluence.py` | Confluence OAuth 2.0 (3LO) + CQL search + webhook handler | `unspecified-high` | — |
| 2.6 | `backend/app/services/connectors/google_drive.py` | Extend template's connector with changes.watch delta sync | `ultrabrain` | — |
| 2.7 | `backend/app/services/connectors/jira.py` | Jira OAuth + JQL search + webhook handler | `unspecified-high` | — |
| 2.8 | `backend/app/services/connector_service.py` | Connector lifecycle management (connect, disconnect, reauth) | `ultrabrain` | — |
| 2.9 | `backend/app/services/sync_service.py` | Full/incremental sync orchestrator with Celery dispatch | `ultrabrain` | — |
| 2.10 | `backend/app/services/document_service.py` | UnifiedDocument creation from connector output + dedup | `ultrabrain` | — |
| 2.11 | `backend/app/repositories/connector_repo.py` | Connector + Run data access | `quick` | — |
| 2.12 | `backend/app/api/routes/v1/connectors.py` | Connector OAuth + sync API endpoints | `quick` | — |
| 2.13 | `backend/app/worker/tasks/connector_tasks.py` | Celery tasks for all connector sync jobs | `quick` | — |
| 2.14 | `backend/app/api/routes/v1/webhooks/incoming.py` | Incoming webhook receivers with HMAC verification | `ultrabrain` | — |
| 2.15 | `backend/tests/unit/test_connectors.py` | Connector service tests (mocked HTTP) | `quick` | — |
| 2.16 | `backend/tests/integration/test_connector_api.py` | Connector API integration tests | `quick` | — |

**Verification Gates:**
- [ ] Each connector can connect via OAuth (mocked)
- [ ] Full sync produces UnifiedDocuments
- [ ] Incremental sync only processes new/changed items
- [ ] Incoming webhooks verified and queued
- [ ] All connector unit tests pass
- [ ] All connector API integration tests pass
- [ ] `lsp_diagnostics` clean

---

## Phase 3: Knowledge Graph Layer

**Goal:** Entity extraction, relationship building, entity resolution, graph query engine.

**Dependencies:** Phase 2 complete (need documents to extract from)

### Phase 3 Tasks

| # | File | What | Delegate To | Skill |
|---|---|------|-----------|-----|
| 3.1 | `backend/app/services/knowledge_graph/extractor.py` | LLM-based entity + relationship extraction with structured output | `ultrabrain` | — |
| 3.2 | `backend/app/services/knowledge_graph/resolver.py` | Entity resolution: embedding similarity + cross-encoder + LLM verify | `ultrabrain` | — |
| 3.3 | `backend/app/services/knowledge_graph/querier.py` | Graph query engine: recursive CTE traversals + Cypher-style API | `ultrabrain` | — |
| 3.4 | `backend/app/services/knowledge_graph/builder.py` | Full KG construction: extract → resolve → merge → store | `ultrabrain` | — |
| 3.5 | `backend/app/repositories/entity_repo.py` | Entity + Relationship CRUD with graph queries | `quick` | — |
| 3.6 | `backend/app/api/routes/v1/knowledge/` | Knowledge graph query + search + merge endpoints | `quick` | — |
| 3.7 | `backend/app/worker/tasks/kg_tasks.py` | Celery tasks: extract_entities_from_document, nightly_consolidation | `quick` | — |
| 3.8 | `backend/tests/unit/test_kg_extractor.py` | Extraction unit tests with sample documents | `ultrabrain` | — |
| 3.9 | `backend/tests/unit/test_kg_resolver.py` | Entity resolution unit tests | `quick` | — |
| 3.10 | `backend/tests/unit/test_kg_querier.py` | Graph query unit tests | `quick` | — |

**Verification Gates:**
- [ ] Entity extraction produces correct entities from sample documents
- [ ] Entity resolution correctly merges "Auth System" == "Authentication Service"
- [ ] Graph queries return correct results (tested with seeded data)
- [ ] Recursive CTE traversals work at depth 3 with 10K nodes
- [ ] All KG tests pass

---

## Phase 4: AI Agent Layer

**Goal:** All Synapse agents: Query, Conflict Detection, Consolidation, Decision Extractor.

**Dependencies:** Phase 3 complete (need KG to query) + template's existing LangGraph setup

### Phase 4 Tasks

| # | File | What | Delegate To | Skill |
|---|---|------|-----------|-----|
| 4.1 | `backend/app/services/agents/supervisor.py` | Supervisor agent — routes to sub-agents based on query type | `ultrabrain` | — |
| 4.2 | `backend/app/services/agents/query_agent.py` | Query agent: hybrid search + graph query + Cohere rerank + synthesis | `ultrabrain` | — |
| 4.3 | `backend/app/services/agents/conflict_agent.py` | Conflict agent: claim extraction → similarity search → contradiction detection → severity scoring → HITL interrupt | `ultrabrain` | — |
| 4.4 | `backend/app/services/agents/consolidation_agent.py` | Consolidation agent: nightly entity extraction → resolution → summary synthesis | `ultrabrain` | — |
| 4.5 | `backend/app/services/agents/decision_extractor.py` | Decision extractor: LLM-based decision extraction from text → structured output | `ultrabrain` | — |
| 4.6 | `backend/app/services/agents/staleness_agent.py` | Staleness agent: age-based scoring → contradiction check → priority scoring | `quick` | — |
| 4.7 | `backend/app/services/agents/onboarding_agent.py` | Onboarding agent: role-based path generation from KG | `quick` | — |
| 4.8 | `backend/app/api/routes/v1/search.py` | /search/ask endpoint with streaming + citations | `quick` | — |
| 4.9 | `backend/app/worker/tasks/agent_tasks.py` | Celery: nightly consolidation, staleness check, decision extraction | `quick` | — |
| 4.10 | `backend/tests/unit/test_agents.py` | Agent unit tests with mocked dependencies | `ultrabrain` | — |
| 4.11 | `backend/tests/evals/test_query_agent_evals.py` | Query agent eval harness (golden dataset) | `ultrabrain` | — |
| 4.12 | `backend/tests/evals/test_conflict_agent_evals.py` | Conflict agent eval harness | `ultrabrain` | — |

**Verification Gates:**
- [ ] Query agent returns cited answers for factual questions
- [ ] Query agent handles multi-hop (decompose → parallel → merge)
- [ ] Conflict agent detects contradictions between documents
- [ ] Conflict agent correctly routes to HITL for high-severity
- [ ] Consolidation agent produces meaningful entity summaries
- [ ] Decision extractor captures decisions from meeting transcripts
- [ ] All agent unit tests pass
- [ ] Eval harness assertions pass (faithfulness ≥ 0.90, answer_relevancy ≥ 0.85)

---

## Phase 5: Platform Features

**Goal:** RBAC extension, webhooks, staleness, decisions API, onboarding, analytics.

**Dependencies:** Phase 4 complete

### Phase 5 Tasks

| # | File | What | Delegate To | Skill |
|---|---|------|-----------|-----|
| 5.1 | RBAC extension: resource-level permissions | `ultrabrain` | — |
| 5.2 | `backend/app/services/decision_service.py` | Decision CRUD + search + auto-extraction trigger | `quick` | — |
| 5.3 | `backend/app/services/conflict_service.py` | Conflict CRUD + resolution workflow | `quick` | — |
| 5.4 | `backend/app/services/staleness_service.py` | Staleness scoring + review queue management | `quick` | — |
| 5.5 | `backend/app/services/onboarding_service.py` | Onboarding path generation + Q&A | `quick` | — |
| 5.6 | `backend/app/services/analytics_service.py` | Dashboard metrics + knowledge gap detection | `ultrabrain` | — |
| 5.7 | `backend/app/services/webhook_dispatcher.py` | Outbound webhooks: HMAC signing, exponential backoff, circuit breaker | `ultrabrain` | — |
| 5.8 | All remaining API routes | Decisions, conflicts, staleness, onboarding, analytics endpoints | `quick` | — |
| 5.9 | `backend/tests/integration/` all | Integration tests for all new endpoints | `quick` | — |
| 5.10 | `backend/tests/unit/` all services | Unit tests for all new services | `quick` | — |

**Verification Gates:**
- [ ] RBAC restricts access per resource type correctly
- [ ] Webhooks deliver with correct HMAC signatures
- [ ] Webhook retry with exponential backoff works (tested)
- [ ] Staleness scores correctly identify old documents
- [ ] Knowledge gap reports identify thin topic coverage
- [ ] All integration tests pass
- [ ] All unit tests pass

---

## Phase 6: Observability & Evals

**Goal:** Full observability with Logfire + LangSmith, eval harness with CI/CD gates.

**Dependencies:** Phase 4 complete (agents need to be instrumented)

### Phase 6 Tasks

| # | File | What | Delegate To | Skill |
|---|---|------|-----------|-----|
| 6.1 | Instrument agents | Logfire traces on every agent invocation + LangSmith on LangGraph nodes | `ultrabrain` | — |
| 6.2 | Instrument connectors | Logfire on every sync run with duration, items, errors | `quick` | — |
| 6.3 | `backend/app/services/eval_service.py` | Eval harness: run evaluations, compute metrics, track over time | `ultrabrain` | — |
| 6.4 | `backend/tests/evals/datasets/` | Golden dataset (50 questions) + synthetic dataset (500 questions) | `ultrabrain` | — |
| 6.5 | `backend/tests/evals/test_rag_evals.py` | RAG eval pipeline with RAGAS metrics | `ultrabrain` | — |
| 6.6 | CI/CD eval gate | GitHub Actions: run evals on PR, block merge if metrics below threshold | `quick` | — |
| 6.7 | Prometheus metrics | Export query latency, agent success rate, connector sync stats | `quick` | — |
| 6.8 | Dashboards | Grafana dashboard JSON for Synapse metrics | `quick` | — |

**Verification Gates:**
- [ ] Logfire traces visible for all agent invocations
- [ ] LangSmith captures LangGraph node transitions
- [ ] Eval harness runs and reports metrics
- [ ] CI/CD blocks merge when faithfulness < 0.85
- [ ] Prometheus metrics visible at `/metrics`

---

## Phase 7: Frontend

**Goal:** Complete Synapse dashboard UI: knowledge graph explorer, decision timeline, conflict dashboard, analytics, admin.

**Dependencies:** Phase 5 + 6 complete (stable APIs)

### Phase 7 Tasks

| # | What | Delegate To | Skill |
|---|---|---|------|-----|
| 7.1 | Knowledge Graph Explorer page | `visual-engineering` | `frontend-ui-ux` |
| 7.2 | Decision Timeline page | `visual-engineering` | `frontend-ui-ux` |
| 7.3 | Conflict Dashboard page | `visual-engineering` | `frontend-ui-ux` |
| 7.4 | Connector Management page | `visual-engineering` | `frontend-ui-ux` |
| 7.5 | Search/Query Interface page | `visual-engineering` | `frontend-ui-ux` |
| 7.6 | Analytics Dashboard page | `visual-engineering` | `frontend-ui-ux` |
| 7.7 | Onboarding Flow page | `visual-engineering` | `frontend-ui-ux` |
| 7.8 | Admin Panel extensions | `visual-engineering` | `frontend-ui-ux` |
| 7.9 | Graph visualization component (D3/ReactFlow) | `visual-engineering` | `frontend-ui-ux` |
| 7.10 | E2E tests (Playwright) | `visual-engineering` | `playwright` |

**Verification Gates:**
- [ ] All pages render without errors
- [ ] Graph explorer visualizes entities + relationships
- [ ] Decision timeline shows chronological decisions
- [ ] Conflict dashboard shows open conflicts by severity
- [ ] Search interface produces cited answers
- [ ] Connector management shows sync status
- [ ] All E2E tests pass

---

## Delegation Patterns for OpenCode Agent (Sisyphus)

### For each Phase:
```
1. Read this BUILD_ORDER.md → know what phase we're in
2. Read docs/features/{feature}.md for detailed spec
3. Read docs/ARCHITECTURE.md for schema/API contracts
4. Delegate tasks to appropriate sub-agents using task()
5. Verify with lsp_diagnostics, tests, and manual checks
```

### Delegation Rules:
- **visual-engineering**: ALWAYS for any UI, CSS, layout, component work
- **ultrabrain**: Complex logic, agent design, architecture decisions
- **unspecified-high**: Medium complexity backend (connectors, services)
- **quick**: Simple models, schemas, repositories, tests
- **Self**: CLI commands, migrations, verification, orchestration

---

## Summary: Task Count

| Phase | Tasks | Complexity |
|-------|-------|-----------|
| 0: Template | 1 | Trivial |
| 1: Foundation | 12 | Medium |
| 2: Connectors | 16 | High |
| 3: Knowledge Graph | 10 | Very High |
| 4: AI Agents | 12 | Very High |
| 5: Platform Features | 10 | Medium-High |
| 6: Observability | 8 | Medium |
| 7: Frontend | 10 | Medium-High |
| **Total** | **79** | — |

---

*For detailed implementation specs per feature, see `/docs/features/*.md`.*
