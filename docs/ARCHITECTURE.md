# Synapse Architecture — Complete System Blueprint

This document defines every database table, API endpoint, service interface, and agent graph for Synapse. It assumes the vstorm-co/full-stack-ai-agent-template is the foundation with PostgreSQL + SQLModel + Qdrant + LangGraph + Celery.

---

## Part 1: Database Schema

### 1.1 Template Models (ALREADY PROVIDED — DO NOT RE-CREATE)

| Model | Table | Key Fields | Purpose |
|-------|-------|-----------|---------|
| User | users | id(UUID), email, hashed_password, role(ADMIN/USER), is_app_admin, oauth_provider, oauth_id | Auth + profile |
| Session | sessions | id, user_id, token_jti, expires_at, ip_address | JWT session tracking |
| Organization | organizations | id, name, slug, is_personal, created_by_user_id, stripe_customer_id, subscription_tier, credits_balance | Multi-tenant unit |
| OrganizationMember | organization_members | id, organization_id, user_id, role(owner/admin/member/viewer) | RBAC membership |
| Invitation | invitations | id, organization_id, email, role, token, status, expires_at | Email invitations |
| Conversation | conversations | id, user_id, organization_id, title, is_archived, active_knowledge_base_ids(JSONB) | Chat sessions |
| Message | messages | id, conversation_id, role, content, model_name, tokens_used | Chat messages |
| ToolCall | tool_calls | id, message_id, tool_call_id, tool_name, args(JSONB), result, status, duration_ms | Agent tool usage |
| KnowledgeBase | knowledge_bases | id, name, scope(personal/org/app), collection_name, owner_user_id, organization_id | RAG collection wrapper |
| RAGDocument | rag_documents | id, collection_name, filename, filetype, status, vector_document_id, chunk_count, org_id, kb_id | Ingestion tracking |
| SyncSource | sync_sources | id, name, connector_type, collection_name, config(JSONB), sync_mode, schedule_minutes, is_active | Sync config |
| SyncLog | sync_logs | id, source_id, status, total_files, synced_files, started_at, completed_at | Sync audit |
| Webhook | webhooks | id, org_id, url, events(JSONB), secret, is_active | Outbound webhook config |
| WebhookDelivery | webhook_deliveries | id, webhook_id, event_type, payload(JSONB), status, status_code, attempts | Webhook delivery log |
| AuditLog | audit_logs | id, action, target_type, target_id, user_id, org_id, changes(JSONB) | Audit trail |

### 1.2 Synapse Models (🔶 BUILD THESE)

#### 1.2.1 Connector Models

```sql
-- Connector: OAuth credentials per connector per org
CREATE TABLE connectors (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    connector_type VARCHAR(20) NOT NULL,  -- notion|confluence|google_drive|slack|github|jira
    display_name VARCHAR(128),
    -- OAuth fields
    access_token TEXT,
    refresh_token TEXT,
    token_expires_at TIMESTAMPTZ,
    -- Connector-specific config
    config JSONB DEFAULT '{}',  -- {workspace_id, repo_owner, domain, etc}
    -- Status
    is_connected BOOLEAN DEFAULT FALSE,
    last_sync_at TIMESTAMPTZ,
    last_sync_status VARCHAR(20),  -- success|partial|failed
    last_error TEXT,
    -- Rate limiting state
    rate_limit_remaining INT,
    rate_limit_reset_at TIMESTAMPTZ,
    -- Metadata
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(organization_id, connector_type)
);

-- ConnectorRun: individual sync job
CREATE TABLE connector_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    connector_id UUID NOT NULL REFERENCES connectors(id) ON DELETE CASCADE,
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    sync_mode VARCHAR(20) NOT NULL,  -- full|incremental|webhook
    status VARCHAR(20) NOT NULL,  -- pending|running|completed|failed|partial
    items_found INT DEFAULT 0,
    items_processed INT DEFAULT 0,
    items_failed INT DEFAULT 0,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    error_summary TEXT,
    details JSONB,  -- per-connector sync details
    created_at TIMESTAMPTZ DEFAULT NOW()
);
```

#### 1.2.2 Document Models

```sql
-- UnifiedDocument: normalized representation of any ingested content
CREATE TABLE unified_documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    connector_id UUID REFERENCES connectors(id) ON DELETE SET NULL,
    -- Source tracking
    source_type VARCHAR(20) NOT NULL,  -- notion|confluence|google_drive|slack|github|jira|manual
    external_id VARCHAR(512),  -- source-specific ID
    external_url VARCHAR(2048),
    -- Content
    title VARCHAR(1024),
    content TEXT,
    content_hash VARCHAR(64),  -- SHA-256 — for dedup
    content_type VARCHAR(50),  -- markdown|text|html|pdf|code
    language VARCHAR(20),  -- en|etc
    -- Author / provenance
    author_name VARCHAR(256),
    author_email VARCHAR(256),
    source_created_at TIMESTAMPTZ,
    source_updated_at TIMESTAMPTZ,
    -- Vector store reference
    vector_collection_name VARCHAR(255),
    vector_document_ids JSONB DEFAULT '[]',  -- [uuid, uuid, ...] — chunk IDs in Qdrant
    chunk_count INT DEFAULT 0,
    -- Synapse metadata
    is_indexed BOOLEAN DEFAULT FALSE,
    last_indexed_at TIMESTAMPTZ,
    -- Audit
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(organization_id, connector_id, external_id)
);

-- DocumentChunk: tracks individual chunks of a document
CREATE TABLE document_chunks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL REFERENCES unified_documents(id) ON DELETE CASCADE,
    chunk_index INT NOT NULL,
    content TEXT NOT NULL,
    content_hash VARCHAR(64),
    token_count INT,
    -- Chunk metadata
    parent_chunk_id UUID REFERENCES document_chunks(id),  -- for hierarchical
    section_heading VARCHAR(512),
    -- Vector reference
    vector_point_id UUID,
    -- Audit
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(document_id, chunk_index)
);
```

#### 1.2.3 Knowledge Graph Models

```sql
-- GraphEntity: knowledge graph node
CREATE TABLE graph_entities (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    -- Identity
    entity_type VARCHAR(50) NOT NULL,  -- person|project|product|decision|technology|team|document|concept
    name VARCHAR(1024) NOT NULL,
    normalized_name VARCHAR(1024) NOT NULL,  -- lowercase, stripped for dedup
    description TEXT,
    -- Properties
    properties JSONB DEFAULT '{}',  -- {role, department, status, dates, etc}
    -- Source tracking
    source_document_ids JSONB DEFAULT '[]',  -- [uuid, ...] — documents this entity was extracted from
    extraction_confidence FLOAT DEFAULT 1.0,
    -- Vector for semantic search
    embedding_id UUID,  -- reference to Qdrant point
    -- Temporal versioning (SCD Type 2)
    valid_from TIMESTAMPTZ DEFAULT NOW(),
    valid_until TIMESTAMPTZ,  -- NULL = current
    version INT DEFAULT 1,
    is_current BOOLEAN DEFAULT TRUE,
    -- Audit
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(organization_id, entity_type, normalized_name, version)
);

-- Indexes for graph_entities
CREATE INDEX idx_entities_org_type ON graph_entities(organization_id, entity_type);
CREATE INDEX idx_entities_org_name ON graph_entities(organization_id, normalized_name);
CREATE INDEX idx_entities_props ON graph_entities USING GIN (properties);
CREATE INDEX idx_entities_embedding ON graph_entities(embedding_id) WHERE embedding_id IS NOT NULL;

-- GraphRelationship: knowledge graph edge
CREATE TABLE graph_relationships (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    -- Source and target (self-referential FKs)
    source_entity_id UUID NOT NULL REFERENCES graph_entities(id) ON DELETE CASCADE,
    target_entity_id UUID NOT NULL REFERENCES graph_entities(id) ON DELETE CASCADE,
    -- Relationship type
    relationship_type VARCHAR(50) NOT NULL,  -- works_on|leads|decided_by|mentions|uses|depends_on|contradicts|supersedes|related_to
    description TEXT,
    properties JSONB DEFAULT '{}',
    -- Source tracking
    source_document_ids JSONB DEFAULT '[]',
    extraction_confidence FLOAT DEFAULT 1.0,
    -- Temporal
    valid_from TIMESTAMPTZ DEFAULT NOW(),
    valid_until TIMESTAMPTZ,
    is_current BOOLEAN DEFAULT TRUE,
    -- Audit
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(organization_id, source_entity_id, target_entity_id, relationship_type, valid_from)
);

CREATE INDEX idx_relations_source ON graph_relationships(source_entity_id, relationship_type);
CREATE INDEX idx_relations_target ON graph_relationships(target_entity_id, relationship_type);
CREATE INDEX idx_relations_org ON graph_relationships(organization_id);

-- EntityAlias: resolved aliases for entity dedup
CREATE TABLE entity_aliases (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    canonical_entity_id UUID NOT NULL REFERENCES graph_entities(id) ON DELETE CASCADE,
    alias_name VARCHAR(1024) NOT NULL,
    normalized_alias VARCHAR(1024) NOT NULL,
    resolution_method VARCHAR(50),  -- embedding_similarity|llm_verified|manual
    resolution_confidence FLOAT DEFAULT 1.0,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(organization_id, normalized_alias)
);
```

#### 1.2.4 Decision Memory Models

```sql
-- Decision: structured decision record
CREATE TABLE decisions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    -- Decision details
    title VARCHAR(512) NOT NULL,
    description TEXT,
    context TEXT,  -- what led to this decision
    decision_type VARCHAR(50),  -- architectural|process|strategy|technical|hiring|budget
    -- Status
    status VARCHAR(20) DEFAULT 'active',  -- active|superseded|deprecated|implemented
    -- People
    decided_by_user_id UUID REFERENCES users(id),
    decided_by_entity_id UUID REFERENCES graph_entities(id),  -- if extracted, link to entity
    stakeholders JSONB DEFAULT '[]',  -- [{entity_id, role}]
    -- Date
    decided_at DATE,
    effective_at DATE,
    -- Source
    source_document_ids JSONB DEFAULT '[]',
    extraction_confidence FLOAT DEFAULT 1.0,  -- 1.0 = manually entered
    -- Metadata
    tags JSONB DEFAULT '[]',
    related_entity_ids JSONB DEFAULT '[]',
    -- Audit
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_decisions_org ON decisions(organization_id);
CREATE INDEX idx_decisions_type ON decisions(organization_id, decision_type);
CREATE INDEX idx_decisions_status ON decisions(organization_id, status);
CREATE INDEX idx_decisions_entity ON decisions(decided_by_entity_id);

-- DecisionOption: alternatives considered
CREATE TABLE decision_options (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    decision_id UUID NOT NULL REFERENCES decisions(id) ON DELETE CASCADE,
    title VARCHAR(512) NOT NULL,
    description TEXT,
    pros JSONB DEFAULT '[]',
    cons JSONB DEFAULT '[]',
    is_chosen BOOLEAN DEFAULT FALSE,
    rank INT,  -- 1 = first choice
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- DecisionOutcome: what happened after the decision
CREATE TABLE decision_outcomes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    decision_id UUID NOT NULL REFERENCES decisions(id) ON DELETE CASCADE,
    rating VARCHAR(20),  -- positive|neutral|negative
    summary TEXT,
    evidence TEXT,
    documented_by_user_id UUID REFERENCES users(id),
    documented_at TIMESTAMPTZ DEFAULT NOW(),
    created_at TIMESTAMPTZ DEFAULT NOW()
);
```

#### 1.2.5 Conflict Detection Models

```sql
-- Conflict: automatically detected contradiction
CREATE TABLE conflicts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    -- Conflict details
    title VARCHAR(512),
    description TEXT,
    severity VARCHAR(20) DEFAULT 'medium',  -- low|medium|high|critical
    status VARCHAR(20) DEFAULT 'open',  -- open|acknowledged|resolved|dismissed|false_positive
    -- Sources of contradiction
    source_a_type VARCHAR(20),  -- decision|document|entity
    source_a_id UUID,
    source_a_excerpt TEXT,
    source_b_type VARCHAR(20),
    source_b_id UUID,
    source_b_excerpt TEXT,
    -- Detection
    detection_method VARCHAR(50),  -- agent|rule_based
    detection_confidence FLOAT,
    detection_context TEXT,  -- what the agent reasoned
    -- Resolution
    resolved_by_user_id UUID REFERENCES users(id),
    resolved_at TIMESTAMPTZ,
    resolution_note TEXT,
    resolution_type VARCHAR(50),  -- source_a_correct|source_b_correct|both_applicable_different_context|newer_wins|stale
    -- Audit
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_conflicts_org ON conflicts(organization_id);
CREATE INDEX idx_conflicts_status ON conflicts(status);
CREATE INDEX idx_conflicts_severity ON conflicts(severity);

-- ConflictEvidence: supporting evidence for conflict
CREATE TABLE conflict_evidences (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conflict_id UUID NOT NULL REFERENCES conflicts(id) ON DELETE CASCADE,
    evidence_type VARCHAR(50),  -- document|decision|entity|user_feedback
    evidence_id UUID,
    relevance_score FLOAT,
    excerpt TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
```

#### 1.2.6 Staleness Detection

```sql
-- StalenessReview: documents / decisions flagged as stale
CREATE TABLE staleness_reviews (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    -- What's stale
    resource_type VARCHAR(20),  -- document|decision|entity
    resource_id UUID NOT NULL,
    resource_title VARCHAR(512),
    -- Staleness metrics
    age_days INT,
    last_updated_at TIMESTAMPTZ,
    staleness_score FLOAT,  -- 0-1, higher = more stale
    -- Contradiction with newer info
    has_contradiction BOOLEAN DEFAULT FALSE,
    contradiction_with_id UUID,  -- reference to newer resource
    contradiction_summary TEXT,
    -- Review queue
    status VARCHAR(20) DEFAULT 'pending_review',  -- pending_review|reviewed_keep|reviewed_archive|auto_archived
    assigned_to_user_id UUID REFERENCES users(id),
    reviewed_by_user_id UUID REFERENCES users(id),
    reviewed_at TIMESTAMPTZ,
    review_note TEXT,
    -- Audit
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(organization_id, resource_type, resource_id)
);

CREATE INDEX idx_staleness_org_status ON staleness_reviews(organization_id, status);
CREATE INDEX idx_staleness_score ON staleness_reviews(organization_id, staleness_score DESC);
```

#### 1.2.7 Evaluation Models

```sql
-- EvaluationRun: a single eval suite execution
CREATE TABLE evaluation_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    run_name VARCHAR(256),
    -- What's being evaluated
    eval_type VARCHAR(50),  -- rag_retrieval|rag_generation|agent_query|agent_conflict|agent_consolidation
    agent_version VARCHAR(50),
    model_name VARCHAR(100),
    -- Results
    dataset_size INT,
    metrics JSONB DEFAULT '{}',  -- {faithfulness: 0.92, answer_relevancy: 0.88, ...}
    -- Source
    triggered_by VARCHAR(50),  -- manual|ci_cd|scheduled
    commit_hash VARCHAR(64),
    -- Audit
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- EvaluationResult: per-question eval result
CREATE TABLE evaluation_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    evaluation_run_id UUID NOT NULL REFERENCES evaluation_runs(id) ON DELETE CASCADE,
    question TEXT NOT NULL,
    ground_truth TEXT,
    generated_answer TEXT,
    contexts JSONB DEFAULT '[]',  -- retrieved documents
    -- Metrics
    metrics JSONB DEFAULT '{}',  -- per-question metrics
    passed BOOLEAN,  -- did it meet threshold?
    latency_ms INT,
    token_count INT,
    -- Audit
    created_at TIMESTAMPTZ DEFAULT NOW()
);
```

#### 1.2.8 Analytics & Usage Models

```sql
-- SearchQueryLog: tracks user queries for analytics
CREATE TABLE search_query_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id UUID REFERENCES users(id),
    query_text TEXT NOT NULL,
    -- Performance
    result_count INT,
    response_time_ms INT,
    token_count INT,
    -- Quality
    has_answer BOOLEAN DEFAULT TRUE,
    user_feedback VARCHAR(20),  -- helpful|not_helpful|not_rated
    -- Audit
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_search_logs_org ON search_query_logs(organization_id, created_at DESC);

-- AnalyticsEvent: generic event for dashboards
CREATE TABLE analytics_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    event_type VARCHAR(100) NOT NULL,  -- connector_sync|conflict_detected|decision_logged|query_performed|knowledge_updated
    actor_user_id UUID REFERENCES users(id),
    properties JSONB DEFAULT '{}',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_analytics_org_type ON analytics_events(organization_id, event_type, created_at DESC);

-- OnboardingPath: generated learning path for new hires
CREATE TABLE onboarding_paths (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    created_for_user_id UUID REFERENCES users(id),
    role VARCHAR(100),  -- backend_engineer|frontend_engineer|product_manager|designer
    -- Path content
    steps JSONB DEFAULT '[]',  -- [{title, doc_ids, query, explanation, order}]
    generated_at TIMESTAMPTZ DEFAULT NOW(),
    completed_steps INT DEFAULT 0,
    is_completed BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
```

---

## Part 2: API Contract

### 2.1 Template Routes (ALREADY PROVIDED)

| Method | Path | Purpose |
|--------|------|---------|
| POST | /api/v1/auth/login | Login |
| POST | /api/v1/auth/register | Register |
| GET | /api/v1/users/me | Current user |
| GET/POST | /api/v1/orgs | List/Create organizations |
| GET/PATCH/DELETE | /api/v1/orgs/{id} | Org CRUD |
| GET/POST/DELETE | /api/v1/orgs/{id}/members | Member management |
| POST | /api/v1/orgs/{id}/invitations | Create invitation |
| GET/POST | /api/v1/conversations | Chat sessions |
| POST | /api/v1/conversations/{id}/messages | Send message (streaming) |
| GET/POST/DELETE | /api/v1/kb | Knowledge base CRUD |
| POST | /api/v1/rag/upload | Upload document |
| GET | /api/v1/rag/sources | List sync sources |
| POST | /api/v1/rag/sync | Trigger sync |
| GET/POST/DELETE | /api/v1/webhooks | Webhook management |
| GET | /api/v1/billing/* | Billing endpoints |
| GET/POST/PATCH | /api/v1/admin/* | Admin panel |

### 2.2 Synapse Routes (🔶 BUILD THESE)

#### Connectors (extends SyncSource pattern)

| Method | Path | Body/Params | Response |
|--------|------|------------|----------|
| POST | /api/v1/connectors/{type}/oauth/authorize | `{redirect_uri}` | `{authorization_url}` |
| GET | /api/v1/connectors/{type}/oauth/callback | `?code=&state=` | `{connector}` |
| GET | /api/v1/connectors | — | `[{connector}]` |
| GET | /api/v1/connectors/{id} | — | `{connector with runs}` |
| DELETE | /api/v1/connectors/{id} | — | `204` |
| POST | /api/v1/connectors/{id}/sync | `{sync_mode: "full"|"incremental"}` | `{run_id}` |
| GET | /api/v1/connectors/{id}/runs | `?limit=&offset=` | `[{run}]` |
| GET | /api/v1/connectors/{id}/runs/{run_id} | — | `{run with stats}` |

#### Knowledge Graph

| Method | Path | Body/Params | Response |
|--------|------|------------|----------|
| GET | /api/v1/knowledge/entities | `?type=&q=&limit=&offset=` | `{entities: [], total}` |
| GET | /api/v1/knowledge/entities/{id} | `?depth=2` | `{entity, relationships, neighbors}` |
| GET | /api/v1/knowledge/entities/{id}/graph | `?depth=2&relationship_types=` | `{nodes: [], edges: []}` |
| GET | /api/v1/knowledge/search | `?q=&entity_type=&limit=` | `{entities: []}` |
| POST | /api/v1/knowledge/graph/query | `{query: "...", max_depth: 3}` | `{results: [], path: []}` |
| POST | /api/v1/knowledge/entities/resolve | `{entity_a_id, entity_b_id}` | `{are_same, confidence, reason}` |
| POST | /api/v1/knowledge/entities/merge | `{canonical_id, alias_ids: []}` | `{merged_entity}` |

#### Decisions

| Method | Path | Body/Params | Response |
|--------|------|------------|----------|
| POST | /api/v1/decisions | `{title, description, context, decision_type, decided_at, options: []}` | `{decision}` |
| GET | /api/v1/decisions | `?type=&tag=&status=&limit=&offset=` | `{decisions: [], total}` |
| GET | /api/v1/decisions/{id} | — | `{decision with options, outcomes, entities}` |
| PATCH | /api/v1/decisions/{id} | `{status, ...}` | `{decision}` |
| DELETE | /api/v1/decisions/{id} | — | `204` |
| POST | /api/v1/decisions/{id}/outcomes | `{rating, summary, evidence}` | `{outcome}` |
| GET | /api/v1/decisions/search | `?q=&entity_id=&date_from=&date_to=` | `{results: []}` |
| GET | /api/v1/decisions/timeline | `?date_from=&date_to=&entity_id=` | `{events: []}` |

#### Conflicts

| Method | Path | Body/Params | Response |
|--------|------|------------|----------|
| GET | /api/v1/conflicts | `?status=&severity=&limit=&offset=` | `{conflicts: [], total}` |
| GET | /api/v1/conflicts/{id} | — | `{conflict with evidences}` |
| PATCH | /api/v1/conflicts/{id} | `{status, resolution_note, resolution_type}` | `{conflict}` |
| POST | /api/v1/conflicts/{id}/resolve | `{resolution_type, note}` | `{conflict}` |
| GET | /api/v1/conflicts/dashboard | — | `{by_severity: {}, by_status: {}, recent: []}` |

#### Search & Query

| Method | Path | Body/Params | Response |
|--------|------|------------|----------|
| POST | /api/v1/search/ask | `{question, stream: bool}` | `{answer, citations: [], entities: []}` |
| POST | /api/v1/search/ask/stream | `{question}` | `SSE: tokens + final citations` |
| GET | /api/v1/search/suggest | `?q=` | `{suggestions: []}` |
| POST | /api/v1/search/related | `{doc_id, limit}` | `{documents: []}` |

#### Staleness

| Method | Path | Body/Params | Response |
|--------|------|------------|----------|
| GET | /api/v1/staleness/reviews | `?status=&limit=&offset=` | `{reviews: [], total}` |
| GET | /api/v1/staleness/reviews/{id} | — | `{review}` |
| PATCH | /api/v1/staleness/reviews/{id} | `{status, review_note}` | `{review}` |
| POST | /api/v1/staleness/trigger-check | — | `{run_id}` |

#### Onboarding

| Method | Path | Body/Params | Response |
|--------|------|------------|----------|
| POST | /api/v1/onboarding/generate | `{role}` | `{path with steps}` |
| GET | /api/v1/onboarding/paths | — | `[{path}]` |
| PATCH | /api/v1/onboarding/paths/{id}/steps/{step_id} | `{completed: true}` | `{path}` |
| POST | /api/v1/onboarding/ask | `{question, path_id}` | `{answer, citations}` |

#### Analytics

| Method | Path | Body/Params | Response |
|--------|------|------------|----------|
| GET | /api/v1/analytics/dashboard | `?period=30d` | `{metrics: {}, top_queries, top_entities, ...}` |
| GET | /api/v1/analytics/knowledge-gaps | `?min_docs=3` | `{gaps: [{topic, doc_count, suggestion}]}` |
| GET | /api/v1/analytics/search-insights | `?period=30d` | `{popular_queries, zero_result_queries, avg_response_time}` |

---

## Part 3: Service Layer Map

### Services to Build

```
services/
├── connectors/
│   ├── base.py                # BaseConnector abstract class
│   │   Methods: authorize(), refresh_token(), sync_full(), sync_incremental(),
│   │           handle_webhook(), disconnect(), check_health()
│   ├── notion.py              # NotionConnector(BaseConnector)
│   ├── confluence.py          # ConfluenceConnector(BaseConnector)
│   ├── google_drive.py        # GoogleDriveConnector(BaseConnector)
│   ├── slack.py               # SlackConnector(BaseConnector)
│   ├── github.py              # GitHubConnector(BaseConnector)
│   └── jira.py                # JiraConnector(BaseConnector)
├── connector_service.py       # ConnectorService - orchestrates connector lifecycle
├── sync_service.py            # SyncService - manages sync jobs, queues, retries
├── knowledge_graph/
│   ├── extractor.py           # EntityExtractor - LLM-based entity/relation extraction
│   ├── resolver.py            # EntityResolver - embedding + cross-encoder + LLM verify
│   ├── querier.py             # GraphQuerier - recursive CTE traversals
│   └── builder.py             # GraphBuilder - full KG construction pipeline
├── decision_service.py        # DecisionService - CRUD + search + auto-extraction
├── conflict_service.py        # ConflictService - detection results + resolution
├── staleness_service.py       # StalenessService - scoring + review queue
├── search_service.py          # SearchService - hybrid search + RAG orchestration
├── onboarding_service.py      # OnboardingService - path generation + Q&A
├── analytics_service.py       # AnalyticsService - dashboard + insights
├── eval_service.py            # EvalService - eval harness execution + results
└── webhook_dispatcher.py      # WebhookDispatcher - outbound webhook delivery + retry
```

### Agent Services

```
services/agents/
├── supervisor.py              # SupervisorAgent - routes to sub-agents
├── query_agent.py             # QueryAgent - hybrid search + graph query + synthesize
├── conflict_agent.py          # ConflictAgent - detects contradictions, scores severity
├── consolidation_agent.py     # ConsolidationAgent - nightly knowledge distillation
├── decision_extractor.py     # DecisionExtractorAgent - extracts decisions from text
├── staleness_agent.py         # StalenessAgent - scores documents, flags for review
└── onboarding_agent.py        # OnboardingAgent - generates learning paths
```

---

## Part 4: Agent Graphs (LangGraph)

### 4.1 Supervisor Agent (Router)

```
                    ┌──────────────┐
                    │  Supervisor  │ ← routes based on input type
                    └──┬───┬───┬──┘
                       │   │   │
          ┌────────────┘   │   └────────────┐
          ▼                ▼                ▼
    ┌──────────┐    ┌───────────┐    ┌──────────────┐
    │  Query   │    │  Conflict │    │ Consolidation │
    │  Agent   │    │  Agent    │    │    Agent      │
    └────┬─────┘    └─────┬─────┘    └──────┬───────┘
         │                │                 │
         └────────────────┼─────────────────┘
                          ▼
                  ┌──────────────┐
                  │  Evaluator   │ ← optional reflection
                  └──────────────┘
```

### 4.2 Query Agent Flow

```
User Query → [Intent Classifier]
    ├─→ factual → single_shot retrieve → Cohere rerank → generate → END
    ├─→ multi-hop → decompose → parallel retrieve → merge → rerank → generate → END
    └─→ complex → graph query → retrieve documents → synthesize → cite → END
```

### 4.3 Conflict Detection Agent Flow

```
New Document/Decision Ingested
    │
    ▼
[Extract Claims] → Vector search for semantically similar claims
    │
    ▼
[Find Contradictions] → LLM comparison with structured output
    │                         ↓
    │                   contradiction_found?
    │                    ├─ YES → [Score Severity] → [Create Conflict Record]
    │                    │                              ↓
    │                    │                   severity >= high?
    │                    │                    ├─ YES → [interrupt() for human approval]
    │                    │                    │            ↓
    │                    │                    │       approved? → [Send Alert (slack/email/webhook)]
    │                    │                    │            ↓
    │                    │                    └─ NO → [Store silently for review queue]
    │                    │
    │                    └─ NO → END
```

### 4.4 Consolidation Agent (Nightly)

```
[Nightly Celery Trigger]
    │
    ▼
[Fetch New Documents Since Last Run]
    │
    ▼
[Extract Entities & Relations] → Entity Resolution → Merge/Alias → Store
    │
    ▼
[Synthesize Summaries per Entity] → Update entity descriptions
    │
    ▼
[Cross-reference New vs Existing Knowledge]
    │
    ├─ New info confirms old → strengthen confidence
    ├─ New info contradicts old → create conflict
    └─ New info fills gap → add to knowledge graph
    │
    ▼
[Run Staleness Check] on affected entities → update staleness_reviews
```

---

## Part 5: Webhook & Event System

### 5.1 Incoming Webhooks (from connectors)

Each connector registers a webhook receiver at:
- Notion: `/api/v1/webhooks/incoming/notion`
- Slack: `/api/v1/webhooks/incoming/slack` (Events API)
- GitHub: `/api/v1/webhooks/incoming/github`
- Jira: `/api/v1/webhooks/incoming/jira`
- Confluence: `/api/v1/webhooks/incoming/confluence`
- Google Drive: `/api/v1/webhooks/incoming/google` (Pub/Sub push)

All incoming webhook endpoints:
1. Verify HMAC signature using connector-specific secret
2. Validate event type/payload structure
3. Queue for async processing in Celery
4. Return 200 immediately (3-second Slack constraint)

### 5.2 Outbound Webhooks (Synapse events)

Event types:
- `connector.sync.completed` — when a sync finishes
- `connector.sync.failed` — when a sync fails
- `conflict.detected` — when a new conflict is found
- `conflict.resolved` — when a conflict is resolved
- `decision.created` — when a decision is logged
- `knowledge.graph.updated` — when KG is modified
- `staleness.flagged` — when a document is marked stale
- `search.performed` — when a query is made (audit)

Delivery:
- HMAC-SHA256 signing with per-webhook secret
- Exponential backoff: 1s, 5s, 25s, 125s, 625s (5 retries)
- Idempotency key: `X-Synapse-Delivery-Id` header
- Circuit breaker: after 5 consecutive failures, pause webhook for 5 min

---

## Part 6: RBAC Extension

Beyond template's org-level roles, Synapse adds:

| Resource | OWNER | ADMIN | MEMBER | VIEWER |
|----------|-------|-------|--------|--------|
| Connectors | CRUD | CRUD | Read + trigger sync | Read |
| Knowledge Graph | CRUD + merge | CRUD | Read + suggest edits | Read |
| Decisions | CRUD | CRUD | CRUD own, read all | Read |
| Conflicts | Resolve all | Resolve all | Acknowledge | Read |
| Staleness reviews | Archive | Archive | Review assigned | Read |
| Analytics | Full access | Full access | Read | None |
| Onboarding paths | CRUD all | CRUD all | Generate own | None |
| Evals | CRUD runs | View results | None | None |

---

## Part 7: Observability Architecture

```
┌─────────────────────────────────────────────────────┐
│                   Synapse App                        │
│  ┌─────────┐  ┌─────────┐  ┌──────────────────────┐ │
│  │FastAPI  │  │ LangGraph│  │  Celery Workers      │ │
│  │(Logfire)│  │(LangSmith)│  │  (Prometheus)       │ │
│  └────┬────┘  └────┬─────┘  └──────────┬───────────┘ │
│       │            │                    │             │
│       └────────────┼────────────────────┘             │
│                    │                                  │
│            ┌───────▼────────┐                         │
│            │ Structured JSON │                        │
│            │ Logs (stdout)   │                        │
│            └───────┬────────┘                         │
└────────────────────┼──────────────────────────────────┘
                     │
        ┌────────────┼────────────┐
        ▼            ▼            ▼
   ┌─────────┐ ┌──────────┐ ┌──────────┐
   │ Logfire │ │LangSmith  │ │Prometheus│
   │(traces) │ │(agent obs)│ │(metrics) │
   └─────────┘ └──────────┘ └──────────┘
```

Metrics tracked:
- Per-agent: latency p50/p95/p99, token count, tool calls, success rate
- Per-connector: sync duration, items processed, error rate
- Per-query: response time, retrieval count, rerank time, generation time
- System: CPU, memory, DB connections, Redis hit rate, Qdrant index size

---

*This document defines the complete technical blueprint. For implementation details per feature, see `/docs/features/*.md`. For build order, see `BUILD_ORDER.md`.*
