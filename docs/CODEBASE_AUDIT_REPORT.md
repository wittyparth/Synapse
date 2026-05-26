# Synapse Codebase Audit Report

Date: 2026-05-26

## Scope

This report is based on:

- Reading the project docs in `docs/`
- Scanning the backend and frontend source tree
- Inspecting representative routes, services, models, workers, tests, and frontend pages
- Running lightweight verification commands where practical

This report does **not** inspect secret values in `backend/.env`; it assumes your LLM keys, reranker settings, OAuth apps, and connector credentials are configured as you described.

## Executive Summary

The codebase is no longer just a template. It contains a real Synapse-specific product surface:

- Multi-tenant backend with auth, org resolution, Redis, Celery, Prometheus, Sentry/Logfire hooks
- Synapse domain models for connectors, documents, entities, relationships, decisions, conflicts, staleness, analytics, webhooks, and evaluation
- Implemented connector classes for Notion, Slack, GitHub, Confluence, Google Drive, and Jira
- Knowledge graph CRUD, extraction/resolution/builder services, and a graph UI
- Decision, conflict, staleness, onboarding, analytics, and connectors pages in the frontend
- Existing AI agent/chat infrastructure with WebSocket streaming
- RAG ingestion/search infrastructure from the underlying template

However, the project is **not yet in a state where I would say “everything is working properly.”**

The biggest reasons are:

1. Several backend org-access checks are currently broken because async validation helpers are called without `await`.
2. The Synapse search/query reasoning API is largely a placeholder at the route layer.
3. Some frontend screens do not match the backend contract and are likely broken in normal usage.
4. Verification is mixed:
   - frontend production build passes
   - frontend type-check currently fails
   - backend tests do not start in the current environment because of a missing runtime dependency import
5. The docs describe a more complete system than what is fully wired today.

So the honest state is:

- **There is substantial real implementation here**
- **The platform is partially functional**
- **Some flagship Synapse flows are still incomplete, mismatched, or operationally fragile**

## Verification Results

### What I verified

- `bun run build` in `frontend/`:
  - Passed successfully
  - Produced one CSS optimization warning: invalid empty selector in generated CSS
- `bun run type-check` in `frontend/`:
  - Failed
  - Cause: `tsconfig.json` includes `.next/types/**/*.ts`, but those generated type files are missing/stale for current routes
- `pytest` in `backend/`:
  - Failed immediately before tests ran
  - Error: `ModuleNotFoundError: No module named 'fastapi_pagination'`

### What this means

- The frontend can be built for production, which is a positive sign.
- The frontend developer experience is unstable because type-checking is currently broken.
- The backend test suite is present and fairly large, but the local runtime/dependency state is not healthy enough to execute it from a clean starting point in this environment.
- I cannot honestly claim the system is fully working end to end.

## What Is Currently Built

## 1. Platform Foundation

The backend foundation is real and fairly complete.

Present in code:

- FastAPI app initialization in `backend/app/main.py`
- Lifespan-managed Redis, embedding service, reranker warmup, and Qdrant vector store initialization
- JWT auth and API key support
- WebSocket auth support
- Prometheus instrumentation
- Logfire and LangSmith integration points
- Sentry integration
- Rate limiting via `slowapi`
- Celery wiring for async/background tasks
- PostgreSQL models and Alembic migrations

Relevant files:

- `backend/app/main.py`
- `backend/app/api/deps.py`
- `backend/app/core/config.py`
- `backend/alembic/versions/2026-05-25_synapse_initial_schema.py`
- `backend/alembic/versions/2026-05-25_fix_connector_json_columns.py`

Assessment:

- The foundation is stronger than the frontend and stronger than the Synapse-specific “last mile” integrations.
- This is the part of the system that looks closest to production architecture.

## 2. Authentication, User, and Organization Model

Built:

- Login/register/me/logout/refresh flows
- User role model (`admin` and regular user handling)
- Automatic organization resolution via:
  - `organization_id` query param
  - `X-Organization-Id` header
  - first org membership
  - fallback personal org auto-creation
- Password strength validation now enforced in schema

Relevant files:

- `backend/app/api/deps.py`
- `backend/app/api/routes/v1/auth.py`
- `backend/app/schemas/user.py`
- `backend/tests/api/test_auth.py`

Assessment:

- This layer is implemented and useful.
- It is undermined by the org-validation bug described later.

## 3. RAG / Ingestion Layer

This area is largely inherited from the base template, but it is substantial and operationally meaningful.

Built:

- Collection CRUD
- Document ingest
- Search over collections
- File storage integration
- Download/delete/retry flows
- Sync source APIs
- Sync logs
- SSE stream for RAG status updates
- Celery task dispatch for ingestion and sync

Relevant files:

- `backend/app/api/routes/v1/rag.py`
- `backend/app/services/rag_document.py`
- `backend/app/services/rag_sync.py`
- `backend/app/worker/tasks/rag_tasks.py`

Assessment:

- This is one of the more complete subsystems.
- It gives you a real ingestion/search substrate even before Synapse-specific reasoning is fully mature.

## 4. Connector System

Built:

- Connector CRUD
- OAuth connect flow
- Token exchange callback
- Disconnect
- Trigger sync
- Sync run listing
- Connector classes for:
  - Notion
  - Slack
  - GitHub
  - Confluence
  - Google Drive
  - Jira
- Incoming webhook endpoints for external services
- Celery dispatch for webhook processing

Relevant files:

- `backend/app/api/routes/v1/connectors.py`
- `backend/app/services/connector_service.py`
- `backend/app/services/connectors/*.py`
- `backend/app/api/routes/v1/webhooks/incoming.py`
- `backend/app/worker/tasks/connector_tasks.py`

What is good:

- The connector surface is broad.
- OAuth app credentials can now be loaded from settings, not just per-connector config.
- Incoming webhook endpoints exist for connector-specific events.

What is weaker:

- I did not verify each connector end to end against live provider APIs.
- Outbound webhook dispatch is much thinner than the docs promise.
- The frontend connector UX is basic and has wiring issues.

Assessment:

- Connector infrastructure exists and is one of the stronger Synapse-specific areas.
- I would classify it as **implemented but not fully proven**.

## 5. Knowledge Graph

Built:

- Graph entity model
- Relationship model
- Alias model
- Entity versioning support
- CRUD routes for entities, relationships, aliases
- Entity graph/subgraph endpoints
- Resolver/merge endpoints
- Graph builder service
- Extraction service
- Resolution service
- Query helper service
- Knowledge graph React visualization

Relevant files:

- `backend/app/api/routes/v1/knowledge/entities.py`
- `backend/app/repositories/entity_repo.py`
- `backend/app/services/knowledge_graph/extractor.py`
- `backend/app/services/knowledge_graph/resolver.py`
- `backend/app/services/knowledge_graph/querier.py`
- `backend/app/services/knowledge_graph/builder.py`
- `frontend/src/app/[locale]/(dashboard)/synapse/knowledge/page.tsx`
- `frontend/src/components/synapse/knowledge-graph/graph-visualization.tsx`

What is good:

- This is not just a CRUD mock. There is real extraction/resolution/builder code and a usable UI.
- The schema layer is fairly rich.
- There are dedicated tests for extractor/resolver/querier.

What is weaker:

- The “natural language graph query” endpoint is not as sophisticated as the docs imply.
- The docs describe a fuller graph-query experience than is clearly wired at the route layer.

Assessment:

- This is one of the most substantial product-specific parts of the codebase.
- I would call it **meaningfully built, partially advanced, but not fully polished end to end**.

## 6. Query Reasoning / Search

This is one of the biggest gaps between architecture intent and actual route behavior.

Built in backend service layer:

- Intent classifier
- Hybrid search abstraction
- Multi-hop retriever abstraction
- Answer synthesizer
- Graph-enhanced retriever abstraction

Relevant file:

- `backend/app/services/query_reasoning.py`

But the actual API route layer currently does this:

- `/search/ask` returns a placeholder response
- `/search/ask/stream` returns a placeholder status
- `/search/suggest` returns an empty suggestions array
- `/search/related` returns empty items

Relevant file:

- `backend/app/api/routes/v1/search.py`

Assessment:

- The **design exists**
- The **service scaffolding exists**
- The **user-facing Synapse search feature is not actually finished**

This is a major reason I cannot say the product is fully working.

## 7. Conflict Detection

Built:

- Conflict models, schemas, repository, service, API routes
- Conflict detection agent code exists
- Conflict dashboard/list/detail/update/resolve endpoints
- Frontend conflicts page with filtering and resolution actions

Relevant files:

- `backend/app/api/routes/v1/conflicts/endpoints.py`
- `backend/app/services/conflict.py`
- `backend/app/services/agents/conflict_detection.py`
- `frontend/src/app/[locale]/(dashboard)/synapse/conflicts/page.tsx`

Assessment:

- The data model and management UI exist.
- The advanced LangGraph/HITL conflict flow described in docs is not clearly surfaced as a complete, verified operational product flow from UI to worker to alerting.
- This feels **partially built and operational at CRUD/dashboard level**, but not obviously fully realized as an intelligent contradiction platform.

## 8. Decision Memory

Built:

- Decision model, option model, outcome model
- Create/list/get/update/search/timeline endpoints
- Frontend decisions list page
- Frontend new decision page
- Decision extractor agent code exists

Relevant files:

- `backend/app/api/routes/v1/decisions/endpoints.py`
- `backend/app/services/decision.py`
- `backend/app/services/agents/decision_extractor.py`
- `frontend/src/app/[locale]/(dashboard)/synapse/decisions/page.tsx`
- `frontend/src/app/[locale]/(dashboard)/synapse/decisions/new/page.tsx`

Assessment:

- The backend domain is real.
- The frontend “new decision” flow appears mismatched with backend expectations, which likely breaks actual creation.
- This is therefore **implemented at the backend core but not reliably finished in the UI**.

## 9. Staleness Detection

Built:

- Staleness review model and service
- Scan endpoint
- Dashboard/list/detail/update endpoints
- Scoring function
- Frontend onboarding-style queue/list page

Relevant files:

- `backend/app/api/routes/v1/staleness.py`
- `backend/app/services/staleness_service.py`
- `backend/app/services/agents/staleness.py`

Assessment:

- This looks real and useful at a service level.
- The implementation is simpler than the docs’ richer spec, but it exists.
- This is **present and partially operational**.

## 10. Onboarding Assistant

Built:

- Path generation endpoint
- Path list/detail/update endpoints
- Onboarding service
- Onboarding page
- Separate onboarding agent code exists

Relevant files:

- `backend/app/api/routes/v1/onboarding.py`
- `backend/app/services/onboarding_service.py`
- `backend/app/services/agents/onboarding.py`
- `frontend/src/app/[locale]/(dashboard)/synapse/onboarding/page.tsx`

Assessment:

- There is a usable feature shell.
- The service currently generates paths via basic entity search and step creation, not the richer assistant experience described in docs.
- This is **implemented at an MVP level, not at the documented “assistant” level**.

## 11. Analytics and Evaluation

Built:

- Analytics event tracking
- Query logs
- Dashboard aggregation
- Knowledge gap reporting
- Eval service with RAGAS-style wrapper/fallback heuristic
- Prometheus metrics wiring

Relevant files:

- `backend/app/api/routes/v1/analytics.py`
- `backend/app/services/analytics_service.py`
- `backend/app/services/eval_service.py`
- `backend/app/core/metrics.py`

Assessment:

- Analytics exists, but the frontend dashboard is lighter than the docs promise.
- Evaluation logic exists in code but is not yet clearly surfaced as a regular operational workflow.
- This is **partly built and useful for backend instrumentation, but not fully productized**.

## 12. AI Agent / Chat

Built:

- WebSocket agent endpoint
- Streaming event model for tool calls and text deltas
- Conversation persistence
- Message storage
- File linking to messages
- Admin ratings/conversation browsing routes remain in backend
- Frontend template chat infrastructure still exists in API/test surface

Relevant files:

- `backend/app/api/routes/v1/agent.py`
- `backend/app/services/agent.py`
- `backend/app/agents/langgraph_assistant.py`
- `backend/app/services/conversation.py`

Assessment:

- The agent/chat subsystem is deeper than the Synapse frontend currently exposes.
- The frontend product direction has shifted toward Synapse pages and away from the original template chat shell.
- This area is **implemented but no longer coherently represented in the current frontend IA**.

## 13. Frontend

Built:

- Auth pages
- Synapse pages for:
  - Analytics
  - Conflicts
  - Connectors
  - Connect connector
  - Decisions
  - New decision
  - Knowledge graph
  - Entity detail
  - Onboarding
  - Search
- Header/sidebar shell
- API proxy routes
- Generated API types workflow

Relevant files:

- `frontend/src/app/[locale]/(dashboard)/synapse/*`
- `frontend/src/components/layout/*`
- `frontend/src/lib/api/index.ts`
- `frontend/scripts/fetch-openapi.sh`
- `frontend/scripts/generate-api-types.sh`

Assessment:

- The frontend is materially built, but it is not product-grade yet.
- The current UI is functional in structure, but weak in coherence, interaction depth, and polish.
- Your complaint that “frontend is looking like shit” is blunt, but directionally fair. The issue is not just visual styling; it is also information architecture, data fidelity, and incomplete behavior.

## What Is Missing or Incomplete Relative to the Docs

## 1. Query reasoning is not actually shipped

The docs describe hybrid retrieval, multi-hop reasoning, graph-enhanced retrieval, and answer synthesis as a flagship feature.

Current reality:

- route layer is mostly placeholder
- autocomplete is placeholder
- related documents is placeholder
- streaming route is placeholder

This is a major gap.

## 2. Fine-grained Synapse permission model is not evident

The docs describe extended Synapse resource permissions and audit logging.

Current reality:

- base auth and org resolution exist
- I did not find a concrete `SynapsePermission` implementation or meaningful audit-log subsystem in active app code

This looks underbuilt relative to the docs.

## 3. Webhook reliability features are thinner than documented

The docs promise:

- rich retry behavior
- circuit breaker semantics
- stronger delivery management

Current reality:

- inbound webhook handlers exist
- outbound dispatcher exists
- outbound dispatcher is currently a thin wrapper, not a clearly complete reliability engine

## 4. Onboarding assistant is simpler than documented

The docs describe a richer assistant-driven onboarding experience.

Current reality:

- onboarding paths exist
- generation is currently simple entity-driven step generation

## 5. Analytics dashboard is lighter than documented

The docs promise:

- heatmaps
- popular queries
- zero-result queries
- trend views

Current reality:

- basic counters and gap reporting exist
- the frontend dashboard is much more minimal

## 6. Frontend UX spec is only partially realized

The docs describe a stronger UX system than what is in the code right now.

Missing or weak areas:

- no strong visual identity
- no clearly differentiated page templates
- limited feedback/loading/error UX
- little evidence of polished connector run history or rich decision timeline
- search experience is shallow because backend support is shallow
- docs mention React Query as the state strategy, but page code still mostly uses direct `useEffect` + local state + raw `apiClient`

## 7. Testing is not aligned with the current product shape

There are frontend tests, but some appear stale relative to the current routing structure.

Examples:

- Playwright specs still target removed or shifted routes like `/chat` and `/dashboard`
- `frontend/e2e/synapse.spec.ts` still expects a “Synapse” sidebar section and `/dashboard` path shape that no longer matches the simplified current shell

So tests exist, but they are not fully trustworthy as a current safety net.

## Does Everything Work Properly?

Short answer: **No, not yet.**

More precise answer:

### What appears to work reasonably well

- Frontend production build
- Core app/bootstrap architecture
- Auth and org resolution scaffolding
- RAG collection/document operations
- Large parts of connector infrastructure
- Knowledge graph CRUD and visualization shell
- Basic analytics/staleness/onboarding/conflict/decision backend domains

### What appears incomplete or risky

- Synapse search/query reasoning
- Frontend/backend contract alignment on some pages
- Permission enforcement on many org-scoped routes
- Frontend type-check hygiene
- Test reliability

### What is definitely broken or highly suspect

#### A. Async org validation is called without `await`

This is the highest-risk issue I found.

Affected route groups include:

- `backend/app/api/routes/v1/search.py`
- `backend/app/api/routes/v1/knowledge/entities.py`
- `backend/app/api/routes/v1/decisions/endpoints.py`
- `backend/app/api/routes/v1/conflicts/endpoints.py`
- `backend/app/api/routes/v1/connectors.py`

The helper is defined as:

- `async def _validate_org_access(...)`

But many routes call it like:

- `_validate_org_access(db, user, organization_id)`

instead of:

- `await _validate_org_access(db, user, organization_id)`

Impact:

- org membership checks likely never execute
- access control can silently fail open
- this is both a correctness and security problem

#### B. Search API is mostly placeholder

`backend/app/api/routes/v1/search.py` currently returns placeholder or empty results for key endpoints.

Impact:

- the flagship “organizational memory search” experience is not truly shipped

#### C. Frontend decision creation likely does not match backend schema

The page:

- `frontend/src/app/[locale]/(dashboard)/synapse/decisions/new/page.tsx`

posts fields like:

- `decided_by`
- `chosen_option`
- inline `options`

But backend `DecisionCreate` in:

- `backend/app/schemas/decision.py`

requires:

- `organization_id`

and does not match that inline payload shape.

Impact:

- new decision creation is likely broken or only partially accepted

#### D. Frontend search likely does not match backend request shape

The search page posts JSON to:

- `/v1/search/ask`

But the backend route currently accepts `query: str` as a simple function parameter, not an explicit request body model.

Impact:

- search submission may not behave as intended
- even if request binding succeeds in some cases, the handler still returns placeholder output

#### E. Connectors page duplicates OAuth callback logic

In:

- `frontend/src/app/[locale]/(dashboard)/synapse/connectors/page.tsx`

there are two nearly identical `useEffect` blocks handling OAuth callback completion.

Impact:

- duplicate requests
- brittle behavior
- sign of rushed UI integration

#### F. Frontend type-check is broken

`bun run type-check` fails because `frontend/tsconfig.json` includes stale `.next/types/**/*.ts` references.

Impact:

- local DX is poor
- CI can become noisy or flaky
- type safety is weaker than it should be

#### G. Backend tests do not currently start in this environment

`pytest` fails on import because `fastapi_pagination` is missing at runtime in the current environment, despite being declared in `backend/pyproject.toml`.

Impact:

- current local verification is not healthy
- contributors will not trust the test setup

## Frontend Quality Assessment

## What is wrong with the frontend today

This is not just about colors or spacing.

The frontend has four broader problems:

### 1. The information architecture is not fully coherent

The app has shifted from the original chat/dashboard template into a Synapse-first product, but some of the codebase still reflects the old template worldview.

Symptoms:

- stale README references to `/chat`
- stale Playwright specs
- API surfaces that still assume the old app shape
- simplified header/sidebar that removed old sections but did not replace them with a strong product narrative

### 2. The visual system is too generic

The current shell feels like “default Tailwind app chrome” instead of a purposeful product for organizational intelligence.

Symptoms:

- standard card grids everywhere
- little hierarchy between insight pages
- limited typography contrast
- weak differentiation between analytical, graph, decision, and connector surfaces
- minimal interaction storytelling

### 3. Data fidelity is inconsistent

Several pages clearly had to adapt to incomplete backend contracts, so the UI often displays thinner information than the docs imply.

Examples:

- conflicts page shows reduced details
- analytics page is much lighter than intended
- onboarding is list-based rather than guided
- search results cannot be rich if backend is placeholder

### 4. State and async UX are still basic

Even though React Query is installed, much of the page code is still local-state `useEffect` loading with muted fallback comments like `// noop`.

Symptoms:

- weak loading/error/retry flows
- inconsistent optimistic behavior
- little cache invalidation strategy
- inconsistent user feedback after mutation

## Suggested Improvements Beyond the Docs

These are not just “missing features from the spec.” These are the changes I would recommend to make the product materially better.

## 1. Fix correctness before adding more features

Highest-priority engineering tasks:

1. Add `await` to every async org-access validation call.
2. Replace placeholder search endpoints with the real query reasoning pipeline.
3. Align frontend request payloads with backend schemas using generated OpenAPI types only.
4. Fix frontend type-check so it passes consistently.
5. Make backend tests executable in a clean dev environment.

Without this, more product work will pile on top of unstable foundations.

## 2. Redesign the frontend around a real product narrative

Right now the UI is a collection of pages. It needs to feel like a system.

What I would do:

- Reframe the app around 4 top-level product jobs:
  - Search
  - Knowledge Graph
  - Decisions
  - Connectors / Freshness / Health
- Use a denser desktop shell with a persistent sidebar, not only a mobile sheet pattern
- Create page-specific visual languages:
  - Search: command-center / research workspace
  - Graph: spatial exploration
  - Decisions: timeline + review narrative
  - Conflicts: triage console
  - Connectors: operational status board
  - Analytics: trust/coverage cockpit

Today the shell is too flat for the product ambition.

## 3. Introduce a stronger design system for Synapse specifically

The existing UI primitives are fine, but Synapse needs higher-level product components.

Recommended additions:

- Insight cards with evidence density and confidence indicators
- Source/citation panels
- Entity pills with type-aware styling
- Relationship legends
- Timeline blocks for decisions and document changes
- Triage rows for conflicts and stale content
- Connector health blocks with sync status, errors, and action affordances

This would immediately improve product legibility.

## 4. Make search the hero feature

If Synapse is about organizational memory, search must feel exceptional.

What I’d add:

- conversational search workspace with:
  - answer panel
  - sources rail
  - entity rail
  - follow-up question suggestions
  - query history
  - saved searches
- visible confidence and coverage indicators
- “why this answer” and “what’s missing” blocks
- direct jump from answer to decision/conflict/entity

This is more important than polishing secondary pages first.

## 5. Create a real “operational trust” layer

You already have connectors, staleness, analytics, and webhooks. They should combine into a trust surface.

Add:

- org-wide “knowledge health” page
- connector freshness summary
- failed sync investigation flow
- stale document triage queue
- unresolved conflict queue
- coverage map by source/team/topic

This would make Synapse feel like a living system, not just a graph CRUD app.

## 6. Use React Query properly across the Synapse frontend

It is installed and provider-wired, but page code still behaves like hand-rolled fetch state.

Recommended changes:

- move page loading into `useQuery` hooks
- normalize mutations with `useMutation`
- invalidate caches on create/update actions
- centralize loading/error handling
- add retry and suspense-like patterns for important screens

This will improve reliability and reduce repetitive page code.

## 7. Add route-contract tests generated from OpenAPI assumptions

Because the frontend now depends on generated API types, contract mismatches should be caught automatically.

Add:

- smoke tests for every Synapse page action against the current backend contract
- CI step that regenerates OpenAPI types and fails on drift
- API-level tests for decision creation, connector auth callback, search ask, onboarding list, and analytics dashboard

## 8. Rebuild the test strategy around the current product

The current tests are not useless, but parts of them are stale.

Recommended:

- keep unit tests for pure backend logic
- add small integration tests for each Synapse domain route
- rewrite Playwright specs to match the current locale-aware Synapse-first routing
- add one golden E2E flow per critical user journey:
  - login
  - connect a connector
  - sync source
  - inspect entities
  - create decision
  - resolve conflict
  - run search

## 9. Add “explainability everywhere”

This is not explicitly emphasized enough in the docs, but it would make the product much stronger.

I would add:

- confidence scores on extraction/resolution/conflict decisions
- provenance chains for decisions and graph edges
- “last updated from source” on connector-derived artifacts
- “why this entity matched” on resolution flows
- “why this conflict was flagged” on conflict cards

This is especially important if the product will be used by teams making real decisions from the data.

## 10. Separate MVP shortcuts from production intent

There are places where the code and docs mix “planned architecture” with “current implementation.”

I strongly recommend adding:

- a “Current State” section in docs
- a “Known Gaps” section
- a feature maturity label per domain:
  - Prototype
  - Functional
  - Productionizing
  - Production-ready

That will help avoid false confidence.

## Suggested Feature Maturity Snapshot

My practical assessment:

| Area | Status |
|---|---|
| Core backend foundation | Strong |
| Auth and org model | Strong but permission bug present |
| RAG template features | Strong |
| Connector infrastructure | Good, not fully proven |
| Knowledge graph backend | Good |
| Knowledge graph frontend | Good MVP |
| Decision memory backend | Good |
| Decision memory frontend | Partial / mismatched |
| Conflict management | MVP to partial |
| Staleness | MVP to partial |
| Onboarding | MVP |
| Analytics | Partial |
| Query reasoning/search | Incomplete |
| Webhook reliability | Partial |
| Frontend UX quality | Weak to MVP |
| Test reliability | Mixed |

## Final Verdict

This codebase has a real product core and a lot more substance than a scaffold. The strongest areas are:

- backend platform foundation
- RAG/template infrastructure
- connector coverage
- knowledge graph domain model

The weakest areas are:

- search/query reasoning as an actually delivered user feature
- permission correctness
- frontend/backend contract consistency
- frontend product quality and coherence
- verification hygiene

If your environment variables, LLM keys, reranker model, and OAuth apps are all configured, that improves readiness a lot, but configuration alone does not overcome the current code-level gaps.

My honest conclusion:

- **This is a serious in-progress product, not a fake demo**
- **It is not fully working end to end yet**
- **It has enough real implementation that a focused stabilization and frontend product pass could make it very good**

The next best move is not adding more breadth. It is:

1. fix the correctness issues
2. finish the real search experience
3. align contracts
4. rebuild the frontend as a deliberate product, not a stitched template

