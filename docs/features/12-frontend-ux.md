# Feature 12: Frontend UX — Complete UI Specification

## What This Is

The Synapse dashboard extends the template's Next.js 15 frontend (i18n with `[locale]`, shadcn-style components, marketing site, auth flows, admin panel) with Synapse-specific pages and components.

**Template provides:** Next.js 15, React 19, i18n (`next-intl`), shadcn UI primitives, auth pages (login/register), dashboard, chat, settings, admin panel, marketing site, billing page.

---

## Page Architecture

```
/app/[locale]/app/
├── knowledge/              # 🔶 Knowledge Graph Explorer
│   ├── page.tsx            # Entity list + search
│   └── [entityId]/page.tsx # Entity detail + graph viz
├── decisions/              # 🔶 Decision Timeline
│   ├── page.tsx            # Timeline view + filters
│   └── new/page.tsx        # Create decision form
├── conflicts/              # 🔶 Conflict Dashboard
│   └── page.tsx            # Conflict list + severity filters + resolution UI
├── connectors/             # 🔶 Connector Management
│   ├── page.tsx            # Connected sources list + status
│   └── connect/page.tsx    # OAuth flow: select connector type
├── search/                 # 🔶 Query Interface
│   └── page.tsx            # Ask question + streaming answer + citations
├── analytics/              # 🔶 Analytics Dashboard
│   └── page.tsx            # Knowledge gaps, search insights, entity stats
├── onboarding/             # 🔶 Onboarding Flow
│   └── page.tsx            # Learning paths + progress
└── admin/                  # Extended Admin Panel
    └── page.tsx            # Extends template's admin with Synapse metrics
```

---

## Key Components

### 1. Knowledge Graph Explorer (`components/knowledge-graph/`)

```
┌──────────────────────────────────────────────┐
│  🔍 Search entities...              [+ Entity]│
├──────────────────────────────────────────────┤
│  ┌─────────┐  ┌─────────┐  ┌─────────┐     │
│  │ Auth     │  │ Payment  │  │ Deploy   │     │
│  │ System   │──│ System   │  │ Pipeline │     │
│  │ (project)│  │ (project)│  │ (tech)   │     │
│  └────┬─────┘  └────┬─────┘  └────┬─────┘     │
│       │             │             │            │
│       ├──works_on──▶│             │            │
│       │             │◀──uses──────│            │
│       ▼             │             ▼            │
│  ┌─────────┐        │        ┌─────────┐     │
│  │ Alice   │────────┘        │ Docker  │     │
│  │ (person)│                 │ (tech)  │     │
│  └─────────┘                 └─────────┘     │
└──────────────────────────────────────────────┘
```

**Tech:** D3.js force-directed graph or ReactFlow. Nodes = entities (color-coded by type), edges = relationships (labeled). Click node → entity detail panel.

### 2. Decision Timeline (`components/decisions/`)

Vertical timeline showing chronological decisions, filterable by type/tag/entity. Each entry shows title, decided by, date, chosen option. Click → full detail with options, pros/cons, outcomes.

### 3. Conflict Dashboard (`components/conflicts/`)

```
┌──────────────────────────────────────┐
│  Conflicts: 3 open  |  5 resolved    │
├──────────────────────────────────────┤
│  ● HIGH — "Auth uses Redis vs PG"    │
│    Source A: Architecture Doc (Mar)  │
│    Source B: Incident Report (Jun)   │
│    [Resolve] [Dismiss]               │
├──────────────────────────────────────┤
│  ● MEDIUM — "Deploy on Tues vs Wed"  │
│    ...                               │
├──────────────────────────────────────┤
│  ○ LOW — "Microservices vs Monolith" │
│    ...                               │
└──────────────────────────────────────┘
```

### 4. Search Interface (`components/search/`)

Chat-like interface:
- Input with autocomplete suggestions
- Streaming answer with citations
- Source document cards with excerpts
- Related entities sidebar
- "Was this helpful?" feedback buttons

### 5. Connector Management (`components/connectors/`)

Grid of connector cards:
- Green/Red dot (connected/disconnected)
- Last sync time + status
- "Connect" button → OAuth flow
- "Sync Now" button
- Sync history log

### 6. Analytics Dashboard (`components/analytics/`)

Cards + charts:
- Total documents, entities, decisions (counters)
- Knowledge gap heatmap (topics with thin coverage)
- Popular queries (top 10)
- Zero-result queries (gap detection)
- Search quality trend (faithfulness over time)

---

## State Management

- **Server state:** React Query (`@tanstack/react-query`) for all API calls
- **Auth state:** Template's existing auth provider (JWT cookie)
- **Org context:** Template's existing `ActiveOrg` (from `X-Organization-Id` header)
- **Real-time:** WebSocket for streaming search answers + live connector status

---

## Route Protection

```
/app/[locale]/app/* → Protected (requires auth + active org)
/app/[locale]/(marketing)/* → Public
/app/[locale]/(auth)/* → Public (redirects if already logged in)
```

Template already provides `middleware.ts` with auth checks. Extend for Synapse routes.

---

### OpenCode Delegation Notes
- **ALL frontend work → `visual-engineering` with `frontend-ui-ux` skill — NO EXCEPTIONS**
- Components that can be built in parallel:
  - Knowledge Graph Explorer + D3/ReactFlow graph viz
  - Decision Timeline + Form
  - Conflict Dashboard
  - Connector Management
  - Search Interface (streaming)
  - Analytics Dashboard
  - Onboarding Flow
- E2E tests → `visual-engineering` with `playwright` skill

---

*Template provides all foundation: Next.js 15, React 19, i18n, shadcn, auth pages, admin panel. Build Synapse pages on top.*
