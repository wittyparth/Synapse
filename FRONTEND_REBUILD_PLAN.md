# Synapse Frontend: Complete Product Rebuild Plan (v2)

## Background

The current frontend is a **collection of disconnected pages that doesn't use the backend**. After auditing all 127 backend endpoints against the frontend, the picture is stark:

**What the backend has vs what the frontend exposes:**

| Backend Feature Area | Endpoints | Frontend Coverage |
|---|---|---|
| Search (ask, stream, suggest, related) | 4 | ⚠️ 1/4 — basic POST only |
| Knowledge Graph (entities, relationships, graph queries, versions, aliases) | 18 | ⚠️ 4/18 — list + detail only |
| Decisions (CRUD, options, outcomes, timeline, search) | 10 | ⚠️ 2/10 — list + broken create |
| Conflicts (CRUD, resolve, dashboard) | 6 | ⚠️ 3/6 — list + resolve, noop errors |
| Connectors (CRUD, OAuth, sync, runs) | 8 | ⚠️ 4/8 — list + connect, duplicate effect |
| Analytics (dashboard, gaps, query logs, events) | 4 | ⚠️ 2/4 — basic counters only |
| Onboarding (generate, list, get, update) | 4 | ⚠️ 2/4 — list only, no step detail |
| **Staleness (list, dashboard, detail, update, scan)** | **5** | ❌ **0/5 — NO PAGE AT ALL** |
| **RAG / Document Library (collections, ingest, sync, search)** | **16** | ❌ **0/16 — NO PAGE AT ALL** |
| **Webhooks (CRUD, test, deliveries, regenerate secret)** | **8** | ❌ **0/8 — NO PAGE AT ALL** |
| **Conversations (list, detail, share, archive, rating)** | **12** | ❌ **0/12 — NO PAGE AT ALL** |
| **User Settings (profile, avatar, org context)** | **4** | ❌ **0/4 — NO PAGE AT ALL** |
| **Admin Panel (ratings, conversations browser, user management)** | **7** | ❌ **0/7 — NO PAGE AT ALL** |
| **Files (upload, download, info)** | **3** | ❌ **0/3 — NO UI AT ALL** |
| Auth, Health | 6 | ✅ Handled by template |

**The frontend is missing ~6 entire sections of the product.**

---

## What This Plan Builds

This plan delivers the frontend as a **complete organizational intelligence product** with:
- Every backend endpoint wired to UI
- 6 entirely new pages/sections that currently don't exist
- Proper sub-flows for all resource relationships (options, outcomes, aliases, runs, deliveries, shares)
- Premium visual identity — not generic Tailwind boilerplate
- Production error handling, loading states, React Query throughout

---

> [!IMPORTANT]
> **Persistent Desktop Sidebar**: Replaces mobile-only Sheet with 240px fixed sidebar on `lg+`. Significant layout change — approved in v1 plan.

> [!IMPORTANT]
> **6 New Pages Added**: Staleness Queue, Document Library (RAG), Webhooks Manager, Settings, Admin Panel, and Conversations History. These have full backend support but zero frontend.

> [!WARNING]
> **Decision sub-flows**: Options and Outcomes have their own POST endpoints. The detail page must support adding options and logging outcomes — not just viewing.

> [!NOTE]
> **Scope boundary**: This is frontend-only work. The backend placeholder on `/search/ask/stream` still returns a placeholder — we handle it gracefully. We do NOT fix backend bugs.

---

## Complete Page Inventory (Before vs After)

### Existing Pages — Rewrite Required

| Route | Current State | After This Plan |
|---|---|---|
| `/synapse/search` | Basic input + raw fetch | 3-panel research workspace: answer + citations + entity rail |
| `/synapse/knowledge` | D3 graph + entity list, monolithic | Split-view: enhanced graph + entity grid + type filters |
| `/synapse/knowledge/[entityId]` | Basic entity detail | Full detail: aliases, versions timeline, relationship graph, sources |
| `/synapse/decisions` | Basic list cards | Timeline view grouped by month + filter bar + stats |
| `/synapse/decisions/new` | Broken form (schema mismatch) | Fixed multi-step form: details → options → outcome |
| `/synapse/conflicts` | noop error handlers | Triage console: severity dashboard + resolve dialog |
| `/synapse/connectors` | Duplicate useEffect bug | Status board: health summary + sync history drawer |
| `/synapse/connectors/connect` | Emoji icons | Proper connector picker with SVG logos |
| `/synapse/analytics` | 4 counters only | Full dashboard: metric cards + gap heatmap + query log table |
| `/synapse/onboarding` | Path list, no steps | Guided flow: generate path + accordion steps + completion |

### New Pages — Currently Missing Entirely

| Route | What It Is | Key Endpoints Used |
|---|---|---|
| `/synapse/decisions/[id]` | Decision detail + options + outcomes | GET `/decisions/{id}`, `/decisions/{id}/options`, `/decisions/{id}/outcomes` |
| `/synapse/staleness` | Review queue for stale content | GET `/staleness`, `/staleness/dashboard`, POST `/staleness/scan` |
| `/synapse/documents` | Document library + ingestion + RAG search | GET `/rag/documents`, `/rag/collections`, POST `/rag/sync/local`, `/files/upload` |
| `/synapse/webhooks` | Webhook management: create, test, delivery logs | GET `/webhooks`, POST `/webhooks`, `/webhooks/{id}/test`, GET `/webhooks/{id}/deliveries` |
| `/synapse/conversations` | Conversation history browser | GET `/conversations`, GET `/conversations/{id}`, POST `/conversations/{id}/shares` |
| `/settings` | User profile + avatar + preferences | GET/PATCH `/users/me`, POST `/users/me/avatar` |
| `/admin/synapse` | Admin panel: ratings, conversations browser | GET `/admin/summary`, `/admin/conversations`, `/admin/conversations/users` |

---

## Proposed Changes

---

### Phase 1 — Design System & Shell Foundation

#### [MODIFY] [globals.css](file:///Users/parthu/Coding/synapse/frontend/src/app/globals.css)

Extend the existing OKLCH token system with:
- Synapse semantic tokens per product surface: `--synapse-search-*`, `--synapse-graph-*`, `--synapse-decision-*`, `--synapse-conflict-*`, `--synapse-connector-*`, `--synapse-analytics-*`, `--synapse-staleness-*`, `--synapse-doc-*`
- Sidebar tokens: `--sidebar-width`, `--sidebar-width-collapsed`
- Animation variables + keyframes: `fadeInUp`, `shimmer`, `pulse-dot`, `spin-subtle`, `slideInRight`
- Glass/gradient card utility classes
- Premium typography scale

#### [NEW] [synapse-sidebar.tsx](file:///Users/parthu/Coding/synapse/frontend/src/components/layout/synapse-sidebar.tsx)

Persistent desktop sidebar (240px), collapsible to icon-only (64px):

```
┌──────────────────────────────┐
│  ◉ Synapse        [⌘K]      │  ← Logo + command palette
├──────────────────────────────┤
│  🔍 Search                   │
│  🕸  Knowledge Graph          │
│  ⚡ Decisions                │
│  ⚠️  Conflicts        3      │  ← Live badge from React Query
│  🔌 Connectors      1 err   │
│  📊 Analytics                │
│  🎓 Onboarding               │
│  📁 Documents                │  ← NEW
│  🔁 Staleness         2      │  ← NEW
│  🔔 Webhooks                 │  ← NEW
├──────────────────────────────┤
│  ─── System Health ─────────│
│  ● 4/6 sources synced       │
│  ● 3 items need review      │
├──────────────────────────────┤
│  [Avatar] user@email.com    │
│  [Settings]  [Admin] [↗]   │
└──────────────────────────────┘
```

- Mobile: existing Sheet behavior preserved
- `useSidebarStore` for collapse state
- Per-section accent color on active route
- Live badge counts from React Query

#### [MODIFY] [header.tsx](file:///Users/parthu/Coding/synapse/frontend/src/components/layout/header.tsx)

Slim 48px top bar on desktop: breadcrumb + `⌘K` trigger + notification bell + org context + avatar.
Mobile: hamburger + app name (preserved).

#### [MODIFY] [(dashboard)/layout.tsx](file:///Users/parthu/Coding/synapse/frontend/src/app/[locale]/(dashboard)/layout.tsx)

```tsx
<div className="flex h-screen overflow-hidden">
  <SynapseSidebar />
  <main className="flex-1 overflow-y-auto">
    <Header />
    <div className="px-6 py-6 max-w-screen-xl mx-auto">
      {children}
    </div>
  </main>
</div>
```

---

### Phase 2 — React Query Hooks (All Domains)

> [!IMPORTANT]
> This phase covers ALL 127 backend endpoints, not just the ones already partially used.

#### [NEW] `src/hooks/synapse/` — Per-domain hook files

**[NEW] [use-search.ts](file:///Users/parthu/Coding/synapse/frontend/src/hooks/synapse/use-search.ts)**
```ts
useSearchAsk()              // useMutation → POST /search/ask
useSearchStream()           // SSE hook → POST /search/ask/stream  
useSearchSuggestions(q)     // useQuery → GET /search/suggest (debounced)
useRelatedDocuments(docId)  // useMutation → POST /search/related
useSearchHistory()          // localStorage hook
```

**[NEW] [use-knowledge.ts](file:///Users/parthu/Coding/synapse/frontend/src/hooks/synapse/use-knowledge.ts)**
```ts
useEntities(filters?)        // useQuery → GET /knowledge/entities
useEntity(id)                // useQuery → GET /knowledge/entities/{id}
useEntityGraph(id)           // useQuery → GET /knowledge/entities/{id}/graph
useEntityRelationships(id)   // useQuery → GET /knowledge/entities/{id}/relationships
useEntityAliases(id)         // useQuery → GET /knowledge/entities/{id}/aliases
useEntityVersions(id)        // useQuery → GET /knowledge/entities/{id}/versions
useRelationships(filters?)   // useQuery → GET /knowledge/relationships
useSearchEntities(q)         // useQuery → GET /knowledge/search
useCreateEntity()            // useMutation → POST /knowledge/entities
useUpdateEntity()            // useMutation → PATCH /knowledge/entities/{id}
useDeleteEntity()            // useMutation → DELETE /knowledge/entities/{id}
useCreateRelationship()      // useMutation → POST /knowledge/relationships
useMergeEntities()           // useMutation → POST /knowledge/entities/merge
useQueryGraph()              // useMutation → POST /knowledge/graph/query
useCreateAlias()             // useMutation → POST /knowledge/entities/{id}/aliases
useDeleteAlias()             // useMutation → DELETE /knowledge/aliases/{id}
```

**[NEW] [use-decisions.ts](file:///Users/parthu/Coding/synapse/frontend/src/hooks/synapse/use-decisions.ts)**
```ts
useDecisions(filters?)       // useQuery → GET /decisions
useDecision(id)              // useQuery → GET /decisions/{id}
useDecisionTimeline(range?)  // useQuery → GET /decisions/timeline
useDecisionSearch(q)         // useQuery → GET /decisions/search
useDecisionOptions(id)       // useQuery → GET /decisions/{id}/options
useDecisionOutcomes(id)      // useQuery → GET /decisions/{id}/outcomes
useCreateDecision()          // useMutation → POST /decisions
useUpdateDecision()          // useMutation → PATCH /decisions/{id}
useAddDecisionOption()       // useMutation → POST /decisions/{id}/options
useAddDecisionOutcome()      // useMutation → POST /decisions/{id}/outcomes
```

**[NEW] [use-conflicts.ts](file:///Users/parthu/Coding/synapse/frontend/src/hooks/synapse/use-conflicts.ts)**
```ts
useConflicts(filters?)       // useQuery → GET /conflicts
useConflictDashboard()       // useQuery → GET /conflicts/dashboard
useConflict(id)              // useQuery → GET /conflicts/{id}
useResolveConflict()         // useMutation → POST /conflicts/{id}/resolve
useUpdateConflict()          // useMutation → PATCH /conflicts/{id}
```

**[NEW] [use-connectors.ts](file:///Users/parthu/Coding/synapse/frontend/src/hooks/synapse/use-connectors.ts)**
```ts
useConnectors()              // useQuery → GET /connectors
useConnector(id)             // useQuery → GET /connectors/{id}
useConnectorRuns(id)         // useQuery → GET /connectors/{id}/runs
useConnectorAuthUrl(id)      // useQuery → GET /connectors/{id}/auth-url
useCreateConnector()         // useMutation → POST /connectors
useSyncConnector()           // useMutation → POST /connectors/{id}/sync
useDisconnectConnector()     // useMutation → POST /connectors/{id}/disconnect
useDeleteConnector()         // useMutation → DELETE /connectors/{id}
```

**[NEW] [use-analytics.ts](file:///Users/parthu/Coding/synapse/frontend/src/hooks/synapse/use-analytics.ts)**
```ts
useAnalyticsDashboard()      // useQuery → GET /analytics/dashboard
useKnowledgeGaps()           // useQuery → GET /analytics/gaps
useQueryLogs(params?)        // useQuery → GET /analytics/queries
useTrackEvent()              // useMutation → POST /analytics/events
```

**[NEW] [use-onboarding.ts](file:///Users/parthu/Coding/synapse/frontend/src/hooks/synapse/use-onboarding.ts)**
```ts
useOnboardingPaths()         // useQuery → GET /onboarding
useOnboardingPath(id)        // useQuery → GET /onboarding/{id}
useGeneratePath()            // useMutation → POST /onboarding/generate
useUpdatePath()              // useMutation → PATCH /onboarding/{id}
```

**[NEW] [use-staleness.ts](file:///Users/parthu/Coding/synapse/frontend/src/hooks/synapse/use-staleness.ts)**
```ts
useStalenessDashboard()      // useQuery → GET /staleness/dashboard
useStalenessReviews(filters?)// useQuery → GET /staleness
useStalenessReview(id)       // useQuery → GET /staleness/{id}
useUpdateStalenessReview()   // useMutation → PATCH /staleness/{id}
useRunStalenessScan()        // useMutation → POST /staleness/scan
```

**[NEW] [use-documents.ts](file:///Users/parthu/Coding/synapse/frontend/src/hooks/synapse/use-documents.ts)**
```ts
useRagDocuments(filters?)    // useQuery → GET /rag/documents
useRagCollections()          // useQuery → GET /rag/collections
useRagCollection(name)       // useQuery → GET /rag/collections/{name}/info
useCollectionDocuments(name) // useQuery → GET /rag/collections/{name}/documents
useSyncSources()             // useQuery → GET /rag/sync/sources
useSyncLogs()                // useQuery → GET /rag/sync/logs
useUploadFile()              // useMutation → POST /files/upload (multipart)
useIngestFile()              // useMutation → POST /rag/collections/{name}/ingest
useTriggerLocalSync()        // useMutation → POST /rag/sync/local
useSearchDocuments()         // useMutation → POST /rag/search
useDeleteDocument()          // useMutation → DELETE /rag/documents/{id}
useRetryIngestion()          // useMutation → POST /rag/documents/{id}/retry
useCreateSyncSource()        // useMutation → POST /rag/sync/sources
useTriggerSyncSource()       // useMutation → POST /rag/sync/sources/{id}/trigger
```

**[NEW] [use-webhooks.ts](file:///Users/parthu/Coding/synapse/frontend/src/hooks/synapse/use-webhooks.ts)**
```ts
useWebhooks()                // useQuery → GET /webhooks
useWebhook(id)               // useQuery → GET /webhooks/{id}
useWebhookDeliveries(id)     // useQuery → GET /webhooks/{id}/deliveries
useCreateWebhook()           // useMutation → POST /webhooks
useUpdateWebhook()           // useMutation → PATCH /webhooks/{id}
useDeleteWebhook()           // useMutation → DELETE /webhooks/{id}
useTestWebhook()             // useMutation → POST /webhooks/{id}/test
useRegenerateWebhookSecret() // useMutation → POST /webhooks/{id}/regenerate-secret
```

**[NEW] [use-conversations.ts](file:///Users/parthu/Coding/synapse/frontend/src/hooks/synapse/use-conversations.ts)**
```ts
useConversations()           // useQuery → GET /conversations
useConversation(id)          // useQuery → GET /conversations/{id}
useConversationMessages(id)  // useQuery → GET /conversations/{id}/messages
useConversationShares(id)    // useQuery → GET /conversations/{id}/shares
useSharedWithMe()            // useQuery → GET /conversations/shared-with-me
useCreateConversation()      // useMutation → POST /conversations
useShareConversation()       // useMutation → POST /conversations/{id}/shares
useArchiveConversation()     // useMutation → POST /conversations/{id}/archive
useRateMessage()             // useMutation → POST /conversations/{id}/messages/{msgId}/rate
```

**[NEW] [use-user.ts](file:///Users/parthu/Coding/synapse/frontend/src/hooks/synapse/use-user.ts)**
```ts
useCurrentUser()             // useQuery → GET /users/me
useUpdateCurrentUser()       // useMutation → PATCH /users/me
useUploadAvatar()            // useMutation → POST /users/me/avatar (multipart)
useAllUsers()                // useQuery → GET /users (admin)
```

**[NEW] [use-admin.ts](file:///Users/parthu/Coding/synapse/frontend/src/hooks/synapse/use-admin.ts)**
```ts
useRatings(filters?)         // useQuery → GET /admin
useRatingSummary(days?)      // useQuery → GET /admin/summary
useAdminConversations()      // useQuery → GET /admin/conversations
useAdminUsers()              // useQuery → GET /admin/conversations/users
useAdminConversation(id)     // useQuery → GET /admin/conversations/{id}
useExportRatings()           // useMutation → GET /admin/export
```

All hooks:
- `staleTime: 30_000`, `retry: 1`
- Expose `isLoading`, `isError`, `error`
- Mutations invalidate related queries and trigger toasts

---

### Phase 3 — Shared Component Library

All `components/synapse/` directories are currently **empty**. This phase builds the product's visual vocabulary.

#### [NEW] `components/synapse/shared/` — Universal building blocks

| Component | Purpose |
|---|---|
| `entity-pill.tsx` | Type-colored pill: icon + name, clickable |
| `confidence-bar.tsx` | Thin progress bar for relevance/confidence 0–1 |
| `source-badge.tsx` | Connector type icon + name badge |
| `timeline-item.tsx` | Vertical timeline row: dot + date + content |
| `stat-card.tsx` | Premium counter: icon + value + label + trend |
| `empty-state.tsx` | Consistent empty: icon + title + description + CTA |
| `error-state.tsx` | Error display with retry button (replaces all `// noop`) |
| `page-header.tsx` | Standardized header: title + subtitle + action slot |
| `filter-bar.tsx` | Tab row with badge counts |
| `data-table.tsx` | Generic sortable table for list views |
| `status-dot.tsx` | Animated status indicator: green/yellow/red with pulse |
| `copy-button.tsx` | Click-to-copy utility with confirmation animation |
| `file-drop-zone.tsx` | Drag-and-drop file upload area (used in Documents) |
| `code-block.tsx` | Syntax-highlighted code display (used in Webhooks) |

#### [NEW] `components/synapse/search/`
- `search-bar.tsx` — Command-center input with animated placeholder, shortcuts display
- `answer-panel.tsx` — Streaming text render, inline citations, conflict warnings, feedback buttons
- `citation-card.tsx` — Source card: connector icon + doc title + excerpt + confidence + link
- `entity-rail.tsx` — Right rail: related entities extracted from answer
- `search-history.tsx` — Recent queries from localStorage
- `suggested-queries.tsx` — Example query chips for empty state

#### [NEW] `components/synapse/knowledge-graph/`
- `graph-visualization.tsx` — Enhanced D3 force graph: type colors, edge labels, minimap, zoom controls, legend
- `entity-card.tsx` — Type-aware card with colored border, icon, description, source count
- `entity-detail-panel.tsx` — Side panel on node click: name, type, description, relationships, sources
- `entity-form.tsx` — Create/edit entity modal (name, type, description)
- `relationship-form.tsx` — Create relationship: source + target entity picker + type
- `alias-list.tsx` — Entity aliases display with add/remove actions
- `version-timeline.tsx` — Entity change history timeline

#### [NEW] `components/synapse/decisions/`
- `decision-card.tsx` — Status badge, type, date, options count, tag pills, lift animation
- `decision-timeline.tsx` — Vertical timeline grouped by month
- `decision-form.tsx` — 3-step: details → options (with pros/cons) → outcome (fixed schema)
- `decision-detail.tsx` — Full view: options comparison table, outcomes log, related entities
- `options-list.tsx` — Options with pros/cons; inline "Add Option" form
- `outcomes-log.tsx` — Outcomes with date, author, description; inline "Log Outcome" form

#### [NEW] `components/synapse/conflicts/`
- `conflict-row.tsx` — Severity dot, title, source A vs B, detection method, Resolve/Dismiss actions
- `conflict-stats-bar.tsx` — Summary: `N open | N HIGH | N resolved`
- `conflict-dashboard.tsx` — Stats cards from `/conflicts/dashboard`
- `resolve-dialog.tsx` — Modal: resolution type dropdown + resolution note textarea

#### [NEW] `components/synapse/connectors/`
- `connector-card.tsx` — SVG logo, status dot, last sync time, 7-run mini history, actions
- `sync-history-drawer.tsx` — Slide-in: run timestamp, status, docs synced, duration, errors
- `connector-grid.tsx` — Picker: logos, descriptions, Connect CTA, status if already connected
- `connector-health-summary.tsx` — Banner: `N/6 synced · N needs attention · Last sync: Xm ago`
- `sync-source-form.tsx` — Create/edit sync source form

#### [NEW] `components/synapse/analytics/`
- `metric-card.tsx` — Stat card with sparkline chart, trend indicator, icon
- `gap-heatmap.tsx` — Horizontal bar chart of topics with unanswered query counts
- `query-log-table.tsx` — Recent queries: text, answered ✓/✗, response time, date
- `coverage-donut.tsx` — Donut chart: docs by source type

#### [NEW] `components/synapse/onboarding/`
- `path-card.tsx` — Role, description, steps accordion, progress, Generate CTA
- `step-item.tsx` — Checkbox, title, description, linked entities, completion toggle
- `generate-path-form.tsx` — Role input + Generate button

#### [NEW] `components/synapse/staleness/`
- `staleness-dashboard.tsx` — Stats cards from `/staleness/dashboard`
- `review-row.tsx` — Content title, staleness score, reason, status, Review/Dismiss actions
- `review-detail-drawer.tsx` — Full review: content excerpt, staleness breakdown, resolution form
- `scan-button.tsx` — Trigger staleness scan with loading animation

#### [NEW] `components/synapse/documents/`
- `document-card.tsx` — Doc title, collection, status (indexed/pending/failed), actions
- `document-upload-dialog.tsx` — Drag-and-drop zone + collection picker + upload progress
- `collection-list.tsx` — Collections: name, doc count, size, ingest status
- `sync-source-row.tsx` — Source name, type, last sync, status, trigger button
- `ingestion-status.tsx` — Real-time ingestion progress using SSE from `/rag/status/stream`
- `doc-search-bar.tsx` — RAG document search via POST `/rag/search`

#### [NEW] `components/synapse/webhooks/`
- `webhook-row.tsx` — URL, events subscribed, status (active/failed), actions
- `webhook-form.tsx` — Create/edit: URL + events checkboxes + secret display
- `delivery-log.tsx` — Delivery attempt: timestamp, status code, response, retry
- `webhook-test-dialog.tsx` — Test payload sender with response viewer
- `secret-display.tsx` — Masked secret with reveal + copy + regenerate

#### [NEW] `components/synapse/conversations/`
- `conversation-list-item.tsx` — Title, last message preview, date, archived badge
- `conversation-detail.tsx` — Full message thread with ratings display
- `share-dialog.tsx` — Create shareable link, list existing shares, revoke
- `message-bubble.tsx` — User/assistant bubbles with thumbs rating

#### [NEW] `components/synapse/admin/`
- `rating-table.tsx` — Ratings list: user, message excerpt, rating, comment, date
- `rating-summary-card.tsx` — Total ratings, avg rating, like/dislike breakdown, daily chart
- `conversation-browser.tsx` — Admin view of all conversations with user filter
- `user-list.tsx` — All users with role badges, conversation counts

---

### Phase 4 — Existing Page Rewrites

#### [MODIFY] [search/page.tsx](file:///Users/parthu/Coding/synapse/frontend/src/app/[locale]/(dashboard)/synapse/search/page.tsx)

3-panel research workspace:
```
┌─────────────────────────────────────────────────────────┐
│  Ask your organization anything...             [⏎ Ask]  │
│  💡 Suggested: "How does auth work?" "Last deploy..."   │
│  🕐 Recent: [query 1] [query 2]                         │
├──────────────────────────────┬──────────────────────────┤
│  ANSWER                      │  SOURCES [3]             │
│  ─────────────────────       │  [1] Notion: Auth Doc    │
│  Streaming answer text       │       excerpt... 85%     │
│  with [1] citations [2]      │  [2] GitHub #142         │
│                              │       excerpt... 72%     │
│  ⚠️ Conflicting info found   │  RELATED ENTITIES        │
│  [👍] [👎] [Copy]            │  ● Auth System           │
│                              │  ● JWT Token             │
└──────────────────────────────┴──────────────────────────┘
```

Hooks: `useSearchAsk()`, `useSearchSuggestions()`. Handles placeholder response gracefully.

#### [MODIFY] [knowledge/page.tsx](file:///Users/parthu/Coding/synapse/frontend/src/app/[locale]/(dashboard)/synapse/knowledge/page.tsx)

Split-view: entity grid left + enhanced graph right. Type filter chips. Entity click → `EntityDetailPanel` side panel (no navigation). Hooks: `useEntities()`, `useRelationships()`, `useSearchEntities()`.

#### [MODIFY] [knowledge/[entityId]/page.tsx](file:///Users/parthu/Coding/synapse/frontend/src/app/[locale]/(dashboard)/synapse/knowledge/[entityId]/page.tsx)

Full entity detail: description + sources + aliases list + version timeline + relationships table + 1-hop subgraph. Hooks: `useEntity()`, `useEntityAliases()`, `useEntityVersions()`, `useEntityGraph()`, `useEntityRelationships()`.

#### [MODIFY] [decisions/page.tsx](file:///Users/parthu/Coding/synapse/frontend/src/app/[locale]/(dashboard)/synapse/decisions/page.tsx)

Timeline view: `DecisionTimeline` grouped by month + filter bar (All/Active/Draft/Superseded) + tag filter + stats panel. Hooks: `useDecisions()`, `useDecisionTimeline()`.

#### [MODIFY] [decisions/new/page.tsx](file:///Users/parthu/Coding/synapse/frontend/src/app/[locale]/(dashboard)/synapse/decisions/new/page.tsx)

3-step `DecisionForm` with **correct backend schema** (removes broken `decided_by`/`chosen_option`, adds `organization_id`). Hook: `useCreateDecision()`.

#### [MODIFY] [conflicts/page.tsx](file:///Users/parthu/Coding/synapse/frontend/src/app/[locale]/(dashboard)/synapse/conflicts/page.tsx)

Triage console: `ConflictDashboard` stats → `ConflictStatsBar` → `ConflictRow` list + `ResolveDialog`. Hooks: `useConflicts()`, `useConflictDashboard()`, `useResolveConflict()`.

#### [MODIFY] [connectors/page.tsx](file:///Users/parthu/Coding/synapse/frontend/src/app/[locale]/(dashboard)/synapse/connectors/page.tsx)

Status board: `ConnectorHealthSummary` banner → `ConnectorCard` grid with `SyncHistoryDrawer`. **Fix duplicate `useEffect`**. Hooks: `useConnectors()`, `useConnectorRuns()`, `useSyncConnector()`.

#### [MODIFY] [connectors/connect/page.tsx](file:///Users/parthu/Coding/synapse/frontend/src/app/[locale]/(dashboard)/synapse/connectors/connect/page.tsx)

`ConnectorGrid` with SVG logos (Notion, GitHub, Slack, Google Drive, Jira, Confluence). Hook: `useCreateConnector()`.

#### [MODIFY] [analytics/page.tsx](file:///Users/parthu/Coding/synapse/frontend/src/app/[locale]/(dashboard)/synapse/analytics/page.tsx)

Full dashboard: 4 `MetricCard` (with sparklines) → `GapHeatmap` → `QueryLogTable` → `CoverageDonut`. Hooks: `useAnalyticsDashboard()`, `useKnowledgeGaps()`, `useQueryLogs()`.

#### [MODIFY] [onboarding/page.tsx](file:///Users/parthu/Coding/synapse/frontend/src/app/[locale]/(dashboard)/synapse/onboarding/page.tsx)

Guided flow: intro panel → `GeneratePathForm` → `PathCard` list with accordion `StepItem`s + completion toggles. Hooks: `useOnboardingPaths()`, `useGeneratePath()`, `useUpdatePath()`.

---

### Phase 5 — New Pages (Missing Entirely)

#### [NEW] [decisions/[id]/page.tsx](file:///Users/parthu/Coding/synapse/frontend/src/app/[locale]/(dashboard)/synapse/decisions/[id]/page.tsx)

Full decision detail:
- Header: title + status badge + type + decided-at date
- Options section: comparison cards with pros/cons; "Add Option" inline form
- Chosen option highlighted (if status is active/superseded)
- Outcomes log: chronological list of logged outcomes; "Log Outcome" form
- Related entities rail: entity pills linked from decision context
- Breadcrumb: Decisions > Decision Title

Hooks: `useDecision()`, `useDecisionOptions()`, `useDecisionOutcomes()`, `useAddDecisionOption()`, `useAddDecisionOutcome()`.

---

#### [NEW] [staleness/page.tsx](file:///Users/parthu/Coding/synapse/frontend/src/app/[locale]/(dashboard)/synapse/staleness/page.tsx)

**Staleness Review Queue** — this entire section is missing:

```
┌─────────────────────────────────────────────────────┐
│  Content Staleness Queue            [▶ Run Scan]    │
│  ─────────────────────────────────────────────────  │
│  📊 17 items need review · 4 HIGH · 8 MEDIUM · 5 LOW│
├─────────────────────────────────────────────────────┤
│  Filter: [All] [Pending] [Under Review] [Resolved]  │
│  Sort: [Score ↓] [Date ↓]                           │
├─────────────────────────────────────────────────────┤
│  ● "Auth Architecture Doc"   Score: 0.89  HIGH      │
│    Last updated: 14 months ago · Connector: Notion  │
│    [Review] [Dismiss]                               │
│  ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─  │
│  ● "Deployment Pipeline v2"  Score: 0.72  MEDIUM   │
│    Last updated: 8 months ago · Connector: GitHub   │
│    [Review] [Dismiss]                               │
└─────────────────────────────────────────────────────┘
```

Hooks: `useStalenessDashboard()`, `useStalenessReviews()`, `useRunStalenessScan()`, `useUpdateStalenessReview()`.

---

#### [NEW] [documents/page.tsx](file:///Users/parthu/Coding/synapse/frontend/src/app/[locale]/(dashboard)/synapse/documents/page.tsx)

**Document Library** — full RAG document management:

```
┌─────────────────────────────────────────────────────┐
│  Document Library              [↑ Upload] [↻ Sync]  │
│  ─────────────────────────────────────────────────  │
│  Collections: [default ▾] [engineering ▾] [+ New]  │
├──────────────────────────────┬──────────────────────┤
│  🔍 Search documents...      │  INGESTION STATUS    │
├──────────────────────────────┤  ✅ 247 indexed      │
│  📄 Auth System Design.pdf   │  ⏳ 3 processing     │
│     indexed · Notion · 2d ago│  ❌ 1 failed         │
│  📄 Deployment Runbook.md    │  ─────────────────   │
│     indexed · GitHub · 5d ago│  SYNC SOURCES        │
│  📄 Q1 Architecture Review   │  ● Notion (daily)    │
│     ⏳ processing...         │  ● GitHub (hourly)   │
│  📄 Incident Report #47      │  [+ Add Source]      │
│     ❌ failed to index       │                      │
└──────────────────────────────┴──────────────────────┘
```

Includes:
- `DocumentUploadDialog` with drag-and-drop
- `IngestionStatus` real-time component (SSE from `/rag/status/stream`)
- Retry failed ingestion
- Collection management
- Sync source creation and trigger
- Document search via POST `/rag/search`

Hooks: `useRagDocuments()`, `useRagCollections()`, `useSyncSources()`, `useUploadFile()`, `useIngestFile()`, `useTriggerLocalSync()`, `useRetryIngestion()`, `useDeleteDocument()`, `useSearchDocuments()`.

---

#### [NEW] [webhooks/page.tsx](file:///Users/parthu/Coding/synapse/frontend/src/app/[locale]/(dashboard)/synapse/webhooks/page.tsx)

**Webhook Manager** — this entire section is missing:

```
┌─────────────────────────────────────────────────────┐
│  Webhooks                              [+ Add Webhook│
│  ─────────────────────────────────────────────────  │
│  ✅ https://myapp.com/hooks/synapse                 │
│     Events: conflict.detected, decision.created     │
│     Last delivery: 2h ago — 200 OK                  │
│     [Test] [Edit] [Deliveries] [Delete]             │
│  ─────────────────────────────────────────────────  │
│  ❌ https://legacy.internal/webhook                 │
│     Events: all                                     │
│     Last delivery: 3d ago — 500 Error               │
│     [Test] [Edit] [Deliveries] [Delete]             │
└─────────────────────────────────────────────────────┘
```

`WebhookForm` for creating webhooks:
- URL field
- Events checkboxes (conflict.detected, decision.created, connector.sync_failed, staleness.detected, etc.)
- Secret display (masked, copy button)

`DeliveryLog` drawer:
- Each delivery: timestamp, status code, request payload, response body, retry button

Hooks: `useWebhooks()`, `useCreateWebhook()`, `useTestWebhook()`, `useWebhookDeliveries()`, `useRegenerateWebhookSecret()`, `useDeleteWebhook()`.

---

#### [NEW] [conversations/page.tsx](file:///Users/parthu/Coding/synapse/frontend/src/app/[locale]/(dashboard)/synapse/conversations/page.tsx)

**Conversation History Browser** — chat history is currently not accessible anywhere in the Synapse UI:

```
┌─────────────────────────────────────────────────────┐
│  Conversation History                [🔍 Search]    │
│  ─────────────────────────────────────────────────  │
│  [All] [Shared with me] [Archived]                  │
├──────────────────────────────┬──────────────────────┤
│  "How does auth work?"       │  SELECTED CONV       │
│  5 messages · 2h ago         │  ─────────────────   │
│  ─────────────────────────── │  [Message thread     │
│  "Deploy process for v2?"    │   with full          │
│  12 messages · Yesterday     │   message history,   │
│  ─────────────────────────── │   thumbs ratings,    │
│  "Q1 architecture review"    │   and share link]    │
│  3 messages · 3 days ago     │                      │
│  [archived]                  │  [Share] [Archive]   │
└──────────────────────────────┴──────────────────────┘
```

Hooks: `useConversations()`, `useConversation()`, `useConversationMessages()`, `useShareConversation()`, `useArchiveConversation()`, `useRateMessage()`, `useSharedWithMe()`.

---

#### [NEW] Settings Page (`/settings` or via profile menu)

**User Profile & Settings** — PATCH `/users/me` and avatar upload exist but no UI:

```
┌─────────────────────────────────────────────────────┐
│  Settings                                           │
│  ─────────────────────────────────────────────────  │
│  PROFILE                                            │
│  [Avatar image]  [Upload new photo]                 │
│  Full name: [________________]                      │
│  Email: [________________________]                  │
│  [Save Changes]                                     │
│  ─────────────────────────────────────────────────  │
│  PREFERENCES                                        │
│  Theme: [Light] [Dark] [System]                     │
│  Notifications: [__] Conflict alerts               │
│                 [__] Staleness alerts               │
└─────────────────────────────────────────────────────┘
```

Hooks: `useCurrentUser()`, `useUpdateCurrentUser()`, `useUploadAvatar()`.

---

#### [NEW] Admin Panel Extension (`/admin/synapse`)

Extends the template's admin area with Synapse-specific panels:

**Tabs:**
1. **AI Ratings** — table of all message ratings, summary stats card, like/dislike breakdown, daily chart. Export to CSV button.
2. **Conversations Browser** — all users' conversations with user filter, read-only message view.
3. **Users** — user list with role badges, conversation counts. Role assignment.
4. **System** — `/health/ready` status check, service dependency health grid.

Hooks: `useRatings()`, `useRatingSummary()`, `useAdminConversations()`, `useAdminUsers()`, `useExportRatings()`.

---

### Phase 6 — Contract Fixes

#### Decision creation schema fix
- Remove `decided_by`, `chosen_option` from initial POST
- Add `organization_id` from org context
- Use proper sequential flow: POST decision → POST options → POST outcome

#### Connectors OAuth fix
- Consolidate duplicate `useEffect` OAuth handlers to one
- Use Next.js `useSearchParams()` hook

#### All pages — replace `// noop` with `<ErrorState>`
- Use `isError` / `error.message` from React Query hooks
- Show retry button that calls `refetch()`
- Toast notifications for all mutations

---

### Phase 7 — Global UX Polish

#### [NEW] Command Palette (`components/synapse/command-palette.tsx`)
`⌘K` global shortcut. Searches: nav items, recent queries, entity names, actions (New Decision, Sync All, Run Scan).

#### Toast Notifications System
Wire `sonner` for all mutation outcomes:
- ✅ "Conflict resolved"
- ✅ "Sync started for Notion..."
- ✅ "Decision created"
- ❌ "Failed to load — [Retry]"

#### Micro-animations
- `fadeInUp` on page transitions
- Card hover: `translateY(-2px)` lift
- Sidebar active: colored left-border slide-in
- Status dots: CSS pulse animation
- Skeleton shimmer animation
- Ingestion progress: animated progress bar

---

### Phase 8 — Routes & Constants

#### [MODIFY] [constants.ts](file:///Users/parthu/Coding/synapse/frontend/src/lib/constants.ts)
Add new route constants:
```ts
SYNAPSE_DECISION_DETAIL: (id: string) => `/synapse/decisions/${id}`,
SYNAPSE_ENTITY_DETAIL: (id: string) => `/synapse/knowledge/${id}`,
SYNAPSE_STALENESS: '/synapse/staleness',
SYNAPSE_DOCUMENTS: '/synapse/documents',
SYNAPSE_WEBHOOKS: '/synapse/webhooks',
SYNAPSE_CONVERSATIONS: '/synapse/conversations',
SYNAPSE_CONVERSATION_DETAIL: (id: string) => `/synapse/conversations/${id}`,
SETTINGS: '/settings',
ADMIN_SYNAPSE: '/admin/synapse',
```

---

### Phase 9 — Type Safety

- Fix `bun run type-check` (stale `.next/types` references in tsconfig)
- Regenerate OpenAPI types: `./scripts/generate-api-types.sh`
- All hooks use generated types from `src/lib/api/index.ts`

---

## Verification Plan

### Automated
```bash
cd frontend
bun run type-check   # Must pass
bun run build        # Must pass (no regression)
bun run lint         # All new files clean
```

### Manual Verification Matrix

| Section | Key Checks |
|---|---|
| Shell | Sidebar visible desktop ≥lg, Sheet on mobile, badges update live |
| Search | Query submits, answer loads, citations show, empty handled |
| Knowledge | List + graph both load, type filter, entity click → panel |
| Entity Detail | Aliases, versions, relationships, 1-hop graph all load |
| Decisions | Timeline view, filter, cards clickable to detail |
| Decision Detail | **NEW** — options + outcomes + add forms work |
| Conflicts | Triage list, resolve dialog, mutation invalidates list |
| Connectors | OAuth callback once, sync works, history drawer opens |
| Analytics | All 4 metrics + gap heatmap + query log load |
| Onboarding | Generate path, step accordion, completion toggle |
| **Staleness** | **NEW** — list loads, scan triggers, review resolves |
| **Documents** | **NEW** — upload works, sync triggers, ingestion status live |
| **Webhooks** | **NEW** — create, test, delivery log all work |
| **Conversations** | **NEW** — list + detail + share link generation |
| **Settings** | **NEW** — profile edit + avatar upload save correctly |
| **Admin** | **NEW** — ratings table + conversations browser + user list |

---

## Execution Order

```
Phase 1  →  Phase 2  →  Phase 3  →  Phase 4  →  Phase 5  →  Phase 6  →  Phase 7  →  Phase 8  →  Phase 9
 Shell       Hooks     Components   Rewrites    New Pages   Contracts    Polish      Routes     TypeCheck
```

**New pages in Phase 5 build order** (dependency-aware):
1. `decisions/[id]` — uses existing hooks + components
2. `staleness` — uses new `use-staleness.ts` hooks + staleness components
3. `documents` — uses new `use-documents.ts` hooks + document components
4. `webhooks` — uses new `use-webhooks.ts` hooks + webhook components
5. `conversations` — uses new `use-conversations.ts` hooks + conversation components
6. `settings` — uses new `use-user.ts` hooks
7. `admin/synapse` — uses new `use-admin.ts` hooks

---

## Summary: What Gets Built

| Category | Count |
|---|---|
| New React Query hook files | 11 |
| Total hook functions exported | 70+ |
| New shared components | 14 |
| New domain components (search, knowledge, decisions, conflicts, connectors, analytics, onboarding, staleness, documents, webhooks, conversations, admin) | 50+ |
| Pages rewritten | 10 |
| **Entirely new pages** | **7** |
| Backend endpoints newly wired to UI | **80+** |
