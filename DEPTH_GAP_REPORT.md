# Synapse Depth & Quality Gap Report

**Date**: 2026-05-26
**Based on**: `docs/CODEBASE_AUDIT_REPORT.md`, `docs/features/*.md`, `docs/ARCHITECTURE.md`, actual code inspection

---

## Executive Summary

The codebase has **all the pieces** but the **depth doesn't match the docs**. Most features are implemented at CRUD/MVP level while the docs describe intelligent, reasoning-heavy systems. The frontend is structurally complete but visually and interaction-wise weak. The gap is not in what exists — it's in **how sophisticated the implementation is vs what's promised**.

---

## Section 1: Query Reasoning / Search

**Doc ambition**: Hybrid retrieval + multi-hop decomposition + graph-enhanced retrieval + answer synthesis + streaming + conversational workspace.

**Current reality**:

| Aspect | Doc Promise | Current | Gap |
|--------|------------|---------|-----|
| `/ask` | Full pipeline | ✅ Fixed — calls AnswerSynthesizer directly | Minor |
| `/ask/stream` | SSE streaming | ❌ Placeholder: `"streaming requires WebSocket integration"` | **Critical** |
| Multi-hop | Decompose → parallel sub-queries → merge | ❌ `MultiHopRetriever` exists but **never wired to any route** | **Major** |
| Graph-enhanced retrieval | Vector search + KG traversal | ❌ `GraphEnhancedRetriever` class exists but **completely unused** | **Major** |
| Query decomposition | LLM splits complex questions | ❌ Not implemented | **Major** |
| Conversational workspace | Answer panel + sources rail + entity rail + follow-ups + history + saved searches | ❌ Basic search box + answer text + basic citation list | **Major** |
| Frontend search page | Rich research workspace | ⚠️ Functional but minimal — single input, flat output | Partial |

**Why this hurts**: Search is the **flagship feature** of an "organizational memory" product. The service layer has all the abstractions (IntentClassifier, MultiHopRetriever, GraphEnhancedRetriever, AnswerSynthesizer) but none of them are wired end-to-end. The route just calls AnswerSynthesizer directly with a single vector search.

---

## Section 2: Knowledge Graph

**Doc ambition**: Full entity extraction pipeline, resolution with staging (exact → embedding → LLM verify), recursive graph queries, natural-language graph query endpoint, temporal versioning.

**Current reality**:

| Aspect | Doc Promise | Current | Gap |
|--------|------------|---------|-----|
| Entity extraction | LLM extraction with structured output | ✅ Good — extractor.py with chunking, typed schemas | Minor |
| Entity resolution | 3-stage: exact → embedding similarity → cross-encoder → LLM verify | ✅ Good — resolver.py has all 3 stages | Minor |
| Recursive graph queries | Cypher-style API with CTE | ⚠️ Exists but basic — querier.py has `find_path` but depth/complexity limited | Partial |
| NL graph query | "Find all services that depend on auth" | ❌ The route layer doesn't expose sophisticated NL-to-graph-query | **Significant** |
| Temporal versioning | Track entity changes over time | ⚠️ EntityVersion model exists, `get_entity_timeline` in querier — not exposed at route level meaningfully | Partial |
| Graph builder | Full extract → resolve → merge → store | ✅ Good — builder.py | Minor |
| Frontend KG explorer | Rich graph visualization, filtering, exploration | ⚠️ Functional — graph-visualization.tsx with D3, entity detail page. But no full exploration UX | Partial |

---

## Section 3: Connectors

**Doc ambition**: 6 production-grade connectors with OAuth, delta sync, webhook handlers, error handling with exponential backoff, full sync status visibility.

**Current reality**:

| Aspect | Doc Promise | Current | Gap |
|--------|------------|---------|-----|
| Connector classes | 6 providers | ✅ All 6 exist with OAuth flows | Minor |
| Delta sync | Only sync changes since last run | ⚠️ Implemented but quality varies per connector | Partial |
| Error handling | Exponential backoff, retry | ❌ Thin — base connector pattern exists but individual connectors have inconsistent error handling | **Moderate** |
| OAuth token refresh | Automatic refresh before expiry | ⚠️ Token exchange flow exists, but auto-refresh before expiry is not uniformly implemented | **Moderate** |
| Connector run history | Rich status, logs, error details | ⚠️ Basic — ConnectorRun model exists, API returns runs, but detail/analysis is thin | Partial |
| Frontend connector UX | Status board, sync progress, error details | ❌ Basic page with connection list and minimal status. Duplicate OAuth callback handlers, no sync progress visualization | **Significant** |

---

## Section 4: Conflict Detection

**Doc ambition**: LangGraph StateGraph with interrupt() for HITL, claim extraction → vector search similar claims → LLM contradiction detection → severity scoring → routing (auto-store / HITL) → alerts.

**Current reality**:

| Aspect | Doc Promise | Current | Gap |
|--------|------------|---------|-----|
| LangGraph workflow | Full StateGraph with interrupt | ⚠️ Code exists with `Command`, `interrupt`, typed state — triggered from a real pipeline? | **Moderate** |
| HITL routing | Human-in-the-loop for high-severity | ❌ interrupt() is called but there's no UI surface for human review/approval | **Major** |
| Alert integration | Slack/email/webhook on critical conflicts | ❌ Not implemented at the operational level | **Moderate** |
| Frontend triage UI | Triage console with severity filtering, resolution workflow | ⚠️ Basic list/detail page exists. No rich triage experience | **Significant** |
| Conflict → Decision linking | Auto-create decision from resolved conflict | ❌ Not wired | Minor |

---

## Section 5: Decision Memory

**Doc ambition**: Full decision capture with LLM extraction from documents/meetings, options, pros/cons, outcomes, timeline visualization, search.

**Current reality**:

| Aspect | Doc Promise | Current | Gap |
|--------|------------|---------|-----|
| Decision CRUD | Full backend | ✅ Good — models for Decision, DecisionOption, DecisionOutcome | Minor |
| Decision extraction | LLM auto-extract from documents | ⚠️ `DecisionExtractor` agent exists but is it triggered from any ingestion pipeline? | **Moderate** |
| Frontend creation | Rich form with options, pros/cons | ❌ **Mismatch**: frontend posts `{title, description, tags}` but backend `DecisionCreate` requires `organization_id` and expects `options` as nested relationship. Creation is likely broken. | **Critical** |
| Timeline visualization | Chronological view with filters | ❌ Not implemented — decisions page is a basic list | **Significant** |
| Decision search | Full-text + metadata search | ⚠️ Backend has `search_decisions` but frontend doesn't expose a search bar | Partial |

---

## Section 6: Staleness Detection

**Doc ambition**: Age-based scoring + contradiction detection + priority scoring + review queue + automated alerts.

**Current reality**:

| Aspect | Doc Promise | Current | Gap |
|--------|------------|---------|-----|
| Staleness scoring | Age + contradiction + priority | ⚠️ Simple age-based score exists. Contradiction integration is partial | **Moderate** |
| Review queue management | List, filter, resolve, dismiss | ⚠️ Basic CRUD exists | Partial |
| Automated alerts | Notify when documents go stale | ❌ Not implemented | **Moderate** |
| Frontend staleness page | Triage queue with actions | ❌ Not really a distinct page — it's a basic list | **Moderate** |

---

## Section 7: Onboarding Assistant

**Doc ambition**: Rich assistant-driven experience — role-based path generation, Q&A, guided walkthrough from KG.

**Current reality**:

| Aspect | Doc Promise | Current | Gap |
|--------|------------|---------|-----|
| Path generation | Role-based from KG entities | ⚠️ Simple entity search → step generation. Not the "assistant" experience described | **Significant** |
| Q&A interaction | Conversational onboarding | ❌ Not implemented | **Major** |
| Frontend | Guided walkthrough | ⚠️ A basic page showing paths/steps | Partial |

---

## Section 8: Analytics

**Doc ambition**: Heatmaps, popular queries, zero-result queries, trend views, knowledge gap detection, dashboard metrics.

**Current reality**:

| Aspect | Doc Promise | Current | Gap |
|--------|------------|---------|-----|
| Query logging | Basic | ✅ Good — SearchQueryLog, analytics_service | Minor |
| Dashboard aggregation | Rich metrics | ⚠️ Basic counters exist | Partial |
| Heatmaps | Visual query patterns | ❌ Not implemented | **Significant** |
| Trend views | Time-series visualization | ❌ Not implemented | **Significant** |
| Frontend analytics page | Rich dashboard | ❌ Very basic — minimal charting or data | **Significant** |

---

## Section 9: RBAC & Permissions

**Doc ambition**: Resource-level permissions (can_edit_entity, can_view_decisions, etc.), audit logging, role hierarchy.

**Current reality**:

| Aspect | Doc Promise | Current | Gap |
|--------|------------|---------|-----|
| Permission model | Resource-level | ❌ Only `RoleChecker` (role-level) exists | **Critical** |
| Audit logging | All destructive operations logged | ❌ Not implemented | **Major** |
| Org-access enforcement | Working | ⚠️ `_validate_org_access` exists with `await` (fixed). Done manually per route, not via middleware | Partial |

---

## Section 10: Webhook Reliability

**Doc ambition**: Rich retry behavior, circuit breaker semantics, delivery management, HMAC signing.

**Current reality**:

| Aspect | Doc Promise | Current | Gap |
|--------|------------|---------|-----|
| Outbound dispatcher | Retry + circuit breaker | ❌ Thin wrapper. Retry exists but circuit breaker does not | **Significant** |
| Delivery management | Dashboard, logs, retry UI | ⚠️ Basic WebhookDelivery model exists. No rich UI | **Moderate** |

---

## Section 11: Frontend — Visual & UX Quality

**Doc ambition** (and user's expectation): Polished product-grade UI with strong visual identity.

**Current reality**:

| Aspect | Doc Promise | Current | Gap |
|--------|------------|---------|-----|
| Visual identity | Purposeful design for org intelligence | ❌ Generic Tailwind — "default app chrome". Cards everywhere, no hierarchy, no differentiated page types | **Critical** |
| Page templates | Differentiated per domain | ❌ All pages look the same — card grid pattern repeated | **Critical** |
| Loading states | Consistent skeleton/loading | ⚠️ Some skeleton usage, but inconsistent | **Moderate** |
| Error handling | Retry, fallback, user-friendly messages | ❌ Basic error catch + message. No retry, no fallback UIs | **Significant** |
| React Query usage | Cache, mutations, invalidation | ❌ Installed + provider-wired but most pages still use `useState` + `useEffect` + raw `apiClient` | **Critical** |
| Search page | Research workspace | ⚠️ Basic — single input, loading spinner, text output with citation badges | **Major** |
| KG explorer | Interactive graph exploration | ⚠️ Graph visualization exists (D3), but limited filtering/exploration UX | **Moderate** |
| Conflict page | Triage console | ⚠️ Basic list + filter-by-severity | **Moderate** |
| Decision timeline | Rich chronological view | ❌ Basic list. No timeline visualization | **Major** |
| Connector page | Status dashboard | ⚠️ Connection list. OAuth callback has **duplicate useEffect blocks** | **Broken** |
| Analytics page | Metrics dashboard | ❌ Very basic | **Major** |
| E2E tests | Cover current routing | ❌ Stale — target `/dashboard`, `/chat` routes that no longer match current IA | **Stale** |

---

## Section 12: Testing & Verification

**Doc ambition**: Comprehensive unit + integration + E2E + eval test suite.

**Current reality**:

| Aspect | Doc Promise | Current | Gap |
|--------|------------|---------|-----|
| Backend unit tests | All services | ✅ 293 tests passing — genuinely good coverage | Minor |
| Integration tests | Per-domain API tests | ❌ Only search + auth + health + openapi API tests. No tests for connectors, decisions, conflicts, staleness, analytics API endpoints | **Major** |
| E2E / Playwright | Cover critical journeys | ❌ Stale specs target old routes. Not trustworthy | **Stale** |
| Eval dataset | 50 golden + 500 synthetic | ⚠️ Golden dataset (50) exists. Synthetic (500) missing | **Moderate** |
| Model validation tests | Test model creation + validation | ❌ No dedicated `test_models.py` | Minor |

---

## Prioritized Action Plan

### P0 — Fix broken or non-functional flows

| # | What | Where | Why |
|---|------|-------|-----|
| 1 | Align frontend decision creation with backend schema | `frontend/…/decisions/new/page.tsx` ↔ `backend/schemas/decision.py` | **Currently broken** — wrong payload shape |
| 2 | Wire SSE streaming for `/search/ask/stream` | `backend/app/api/routes/v1/search.py` | Flagship feature, current placeholder |
| 3 | Fix duplicate OAuth callback logic | `frontend/…/connectors/page.tsx` | Duplicate requests, brittle behavior |
| 4 | Add resource-level RBAC | New model + middleware | Docs promise, security gap |

### P1 — Bridge the depth gap in core features

| # | What | Where | Why |
|---|------|-------|-----|
| 5 | Wire MultiHopRetriever + GraphEnhancedRetriever into search route | `search.py`, `deps.py` | Service layer is ready, route doesn't use it |
| 6 | Add integration tests for connectors, decisions, conflicts, staleness APIs | `tests/api/` | 293 unit tests but no API integration coverage |
| 7 | Add 500-question synthetic eval dataset | `eval_service.py` | Docs promise |
| 8 | Surface conflict HITL flow in UI | Frontend conflicts page | Sophisticated backend agent has no user-facing triage |

### P2 — Deepen the remaining services

| # | What | Where | Why |
|---|------|-------|-----|
| 9 | Add retry + circuit breaker to WebhookDispatcher | `webhook_dispatcher.py` | Docs promise reliability features |
| 10 | Add connector error handling consistency pass | All connector classes | Production trust |
| 11 | Add stale document auto-notification | `staleness_service.py` | Docs promise |
| 12 | Make GraphQuerier NL endpoint more capable | `knowledge/entities.py` | Docs describe richer query experience |
| 13 | Add decision→entity linking + timeline | Frontend + backend | Timeline is a docs promise |

### P3 — Frontend product quality pass

| # | What | Why |
|---|------|------|
| 14 | Refactor pages to use React Query (`useQuery`/`useMutation`) properly | Currently mostly raw `apiClient` + `useState` |
| 15 | Design differentiated page templates per domain | Currently all card grids |
| 16 | Add consistent loading skeletons, error states, retry flows | Inconsistent today |
| 17 | Build proper search workspace (sources rail, entity rail, follow-ups) | Flagship feature deserves flagship UI |
| 18 | Add decision timeline visualization | Chronological view is a core UX need |
| 19 | Rewrite stale Playwright specs to match current IA | Tests don't test current product |
| 20 | Visual design pass — strong identity, hierarchy, typography, interaction | User's own feedback: "frontend is looking like shit" |

---

*Generated from `docs/CODEBASE_AUDIT_REPORT.md`, `docs/features/*.md`, and thorough codebase inspection.*
