# Feature 01: Universal Ingestion Pipeline

## What This Is

The ingestion pipeline ingests content from 6 external platforms into Synapse's unified document model. Each connector extends `BaseConnector` and follows the same lifecycle: OAuth connect → full sync → incremental sync via webhooks/polling → document normalization → chunking → embedding → Qdrant storage.

This builds on top of the template's existing `BaseConnector` + `SyncSource` + `SyncLog` + `IngestionService` + `RetrievalService` patterns, extending them for the 6 new source types.

---

## Architecture

```
┌──────────────────────────────────────────────────────────────┐
│                    Connector Layer                             │
│  ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐        │
│  │ Notion   │ │Slack     │ │GitHub    │ │ Jira      │        │
│  │Connector │ │Connector │ │Connector │ │Connector  │        │
│  └────┬─────┘ └────┬─────┘ └────┬─────┘ └────┬─────┘        │
│  ┌──────────┐ ┌──────────┐                               │
│  │Confluence│ │Google    │                               │
│  │Connector │ │Drive     │                               │
│  └────┬─────┘ └────┬─────┘                               │
│       └────────────┼─────────────────────────────────────┘      │
│                    ▼                                             │
│         ┌─────────────────────┐                                 │
│         │  ConnectorService   │  ← manages lifecycle            │
│         └─────────┬───────────┘                                 │
│                   ▼                                             │
│         ┌─────────────────────┐                                 │
│         │   SyncService       │  ← orchestrate syncs            │
│         └─────────┬───────────┘                                 │
│                   ▼                                             │
│         ┌─────────────────────┐                                 │
│         │ DocumentNormalizer  │  ← normalize to UnifiedDocument │
│         └─────────┬───────────┘                                 │
│                   ▼                                             │
└───────────────────┼─────────────────────────────────────────────┘
                    ▼
┌──────────────────────────────────────────────────────────────┐
│              Template RAG Pipeline (ALREADY EXISTS)            │
│  DocumentProcessor → RecursiveChunkSplitter → EmbeddingService│
│  → Qdrant VectorStore → RetrievalService (hybrid + rerank)   │
└──────────────────────────────────────────────────────────────┘
```

---

## BaseConnector Interface

Extends the template's `BaseSource` pattern with connector-specific additions:

```python
from abc import ABC, abstractmethod
from typing import AsyncIterator
from uuid import UUID

class BaseConnector(ABC):
    """Abstract base for all Synapse connectors."""

    def __init__(self, connector_model: Connector):
        self.connector = connector_model

    # ── OAuth Lifecycle ──────────────────────────────────
    @staticmethod
    @abstractmethod
    def get_authorization_url(redirect_uri: str, state: str) -> str:
        """Generate OAuth authorization URL."""

    @abstractmethod
    async def exchange_code(self, code: str) -> dict:
        """Exchange OAuth code for tokens. Returns {access_token, refresh_token, expires_at}."""

    @abstractmethod
    async def refresh_token(self) -> dict:
        """Refresh access token. Updates connector model."""

    @abstractmethod
    async def verify_connection(self) -> bool:
        """Verify tokens are valid and connector is healthy."""

    # ── Sync Operations ──────────────────────────────────
    @abstractmethod
    async def sync_full(self, run_id: UUID) -> AsyncIterator[dict]:
        """Full sync — yields dicts representing raw documents."""

    @abstractmethod
    async def sync_incremental(self, run_id: UUID, since: str | None = None) -> AsyncIterator[dict]:
        """Incremental sync from checkpoint. `since` is connector-specific (pageToken, timestamp, cursor)."""

    @abstractmethod
    async def get_sync_checkpoint(self) -> str | None:
        """Get the checkpoint for the last successful sync."""

    # ── Webhook ──────────────────────────────────────────
    @abstractmethod
    async def handle_webhook(self, payload: dict, signature: str) -> bool:
        """Process incoming webhook. Returns True if sync was triggered."""

    @abstractmethod
    async def verify_webhook_signature(self, payload: bytes, signature: str) -> bool:
        """HMAC verification for incoming webhooks."""

    # ── Cleanup ──────────────────────────────────────────
    @abstractmethod
    async def disconnect(self) -> None:
        """Revoke tokens and clean up."""
```

---

## Per-Connector Implementation Specs

### 1. Notion Connector

| Aspect | Value |
|--------|-------|
| **OAuth type** | OAuth 2.0 authorization code flow |
| **Auth URL** | `https://api.notion.com/v1/oauth/authorize` |
| **Token URL** | `POST https://api.notion.com/v1/oauth/token` |
| **API base** | `https://api.notion.com/v1` |
| **Scopes** | `read_content`, `comment` (read pages, databases, comments) |

**Key Endpoints:**
- `POST /search` — search pages/databases by title, sort by `last_edited_time`
- `GET /pages/{id}` — retrieve page with properties
- `GET /blocks/{id}/children` — get page content blocks
- `GET /databases/{id}/query` — query database rows
- `GET /comments?block_id={id}` — get page comments

**Delta Sync Strategy:**
- **Full sync**: Paginated `POST /search` with `sort: {timestamp: "last_edited_time", direction: "descending"}`, `page_size: 100`
- **Incremental**: Use webhooks for real-time, fallback to polling every 15 min with `last_edited_time > since_timestamp`
- **Checkpoint**: `last_edited_time` of most recently synced page

**Webhook Events:** `page.created`, `page.content_updated`, `page.deleted`, `page.properties_updated`, `database.content_updated`, `database.schema_updated`, `comment.created`
- Events only contain entity ID — must call API to fetch changed content
- ~1 minute aggregation delay
- Verify: HMAC-SHA256 in `Notion-Webhook-Signature` header

**Rate Limits:** ~3 req/sec average, 429 with `Retry-After` header

**Content Normalization:**
- Pages → `UnifiedDocument(content_type="markdown")` (Notion blocks → markdown)
- Databases → `UnifiedDocument(content_type="structured")` with JSONB properties
- Comments → attached to parent document as `related_content`

### 2. Confluence Connector

| Aspect | Value |
|--------|-------|
| **OAuth type** | OAuth 2.0 (3LO) via Atlassian identity platform |
| **Auth URL** | `https://auth.atlassian.com/authorize` |
| **Token URL** | `POST https://auth.atlassian.com/oauth/token` |
| **API base** | `https://api.atlassian.com/ex/confluence/{cloud_id}/wiki/api/v2` (requires `GET /oauth/token/accessible-resources` to get `cloud_id`) |
| **Scopes** | `read:confluence-content.all` |

**Key Endpoints:**
- `GET /spaces` — list spaces
- `GET /spaces/{id}/pages` — pages in space (cursor pagination)
- `GET /pages/{id}` — page with body (expand: `body.storage`)
- `GET /blogposts` — blog posts
- `POST /search` — CQL search: `type=page AND lastmodified>=-1d`

**Delta Sync Strategy:**
- **Full sync**: Paginated space-by-space, `limit=25`, cursor-based
- **Incremental**: CQL search with `lastmodified > $checkpoint` + webhook events
- **Checkpoint**: `modified_date` of most recent page

**Webhook Events** (40+): `page_created`, `page_updated`, `page_deleted`, `blog_created`, `comment_created`, `attachment_created`

**Rate Limits:** Points-based — GET requests use 1 point, identity ops use 2 points. Hourly quota.

**Gotcha:** CQL body expansion limits results to 50 — omit body expansion and fetch body separately.

### 3. Google Drive Connector

| Aspect | Value |
|--------|-------|
| **OAuth type** | OAuth 2.0 (Google) — already partially implemented in template |
| **Scopes** | `https://www.googleapis.com/auth/drive.readonly` |

**Delta Sync Strategy** (extends template's connector):
- **Primary mechanism**: `changes.watch` + `changes.list` with `startPageToken`
- **Changes API flow**: `GET /drive/v3/changes/startPageToken` → register webhook via `POST /drive/v3/changes/watch` → periodically call `GET /drive/v3/changes?pageToken={token}`
- **Checkpoint**: `newStartPageToken` from changes response

**Key Extension Points from Template:**
- Template already has `GoogleDriveSource` (file listing) + `GoogleDriveConnector` (OAuth)
- Add: `changes.watch` webhook registration, `changes.list` for delta, shared drive change tracking
- Shared drives have SEPARATE change logs — must track both

**Rate Limits:** 1000 queries/100sec/user, 10,000 queries/100sec global

### 4. Slack Connector

| Aspect | Value |
|--------|-------|
| **OAuth type** | OAuth 2.0 v2 (Bot Token) |
| **Auth URL** | `https://slack.com/oauth/v2/authorize` |
| **Token URL** | `POST https://slack.com/api/oauth.v2.access` |
| **Scopes** | `channels:history`, `files:read`, `users:read`, `search:read` |

**Key Endpoints:**
- `GET /conversations.list` — list channels (cursor, `limit=200`)
- `GET /conversations.history` — channel messages (cursor, `limit=200`, `oldest`/`latest` timestamps)
- `GET /conversations.replies` — thread replies
- `GET /files.list` — files shared in workspace
- `GET /search.all` — search messages/files

**Delta Sync Strategy:**
- **Full sync**: Channel by channel, paginated `conversations.history`
- **Incremental**: Events API with `message.channels`, `message.groups`, `file_shared`, `reaction_added`
- **Checkpoint**: `latest` timestamp from last sync

**Events API Webhook:** `message.channels`, `message.groups`, `message.im`, `file_shared`, `reaction_added`, `app_mention`
- 30,000 events/hour/workspace
- Must respond within 3 seconds — acknowledge immediately, process async
- Verify: HMAC-SHA256 in `X-Slack-Signature` header

**Content Normalization:**
- Messages → grouped by thread, `UnifiedDocument(content_type="slack_message")` with `source_created_at`
- Files → download + process through template's `DocumentProcessor`

**Rate Limits:** Tiered — most methods ~10/min Tier 1, conversations.list ~20/min Tier 2

### 5. GitHub Connector

| Aspect | Value |
|--------|-------|
| **Auth type** | GitHub App (RECOMMENDED — scales rate limits) or OAuth 2.0 |
| **Scopes** (OAuth) | `repo`, `read:user`, `read:org` |
| **API base** | `https://api.github.com` |

**Key Endpoints:**
- `GET /repos/{owner}/{repo}/issues?state=all&per_page=100` — issues (includes PRs!)
- `GET /repos/{owner}/{repo}/pulls?state=all&per_page=100` — PRs
- `GET /repos/{owner}/{repo}/commits?per_page=100` — commits (since param for incremental)
- `GET /search/code?q=...` — code search
- `POST /graphql` — GraphQL for efficient multi-resource queries

**Delta Sync Strategy:**
- **Full sync**: Paginated REST/GraphQL, repo by repo
- **Incremental**: Webhooks (`push`, `pull_request`, `issues`, `issue_comment`) + REST fallback with `since` param on commits/issues
- **Checkpoint**: `pushed_at` or `updated_at` timestamp per repo

**Webhook Events:** `push` (includes commits array), `pull_request` (opened/closed/synchronize), `issues` (opened/edited/closed), `issue_comment`, `release`
- Verify: HMAC-SHA256 in `X-Hub-Signature-256` header
- 3 retries with exponential backoff

**Content Normalization:**
- Issues → `UnifiedDocument(content_type="markdown")` — title + body + comments
- PRs → `UnifiedDocument(content_type="markdown")` — title + body + diff summary + review comments
- Commits → `UnifiedDocument(content_type="code_diff")` — commit message + diff
- Code files → `UnifiedDocument(content_type="code")`

**Rate Limits:** GitHub App: 5000 + 50/repo + 50/user per hour. PAT: 5000/hr, Enterprise: 15000/hr

### 6. Jira Connector

| Aspect | Value |
|--------|-------|
| **OAuth type** | OAuth 2.0 (3LO) via Atlassian identity |
| **API base** | `https://api.atlassian.com/ex/jira/{cloud_id}/rest/api/3` |
| **Scopes** | `read:jira-work` |

**Key Endpoints:**
- `POST /search/jql` — JQL search with pagination (`startAt`/`maxResults`)
- `GET /issue/{key}` — single issue with fields
- `GET /issue/{key}/changelog` — issue history for delta detection
- `GET /issue/{key}/comments` — issue comments
- `GET /project` — list projects

**Delta Sync Strategy:**
- **Full sync**: JQL `ORDER BY updated DESC`, `maxResults=100`, paginate via `startAt`
- **Incremental**: JQL `project = X AND updated >= -1d` + webhook events
- **Watch webhook**: `jira:issue_created`, `jira:issue_updated`, `jira:issue_deleted`, `comment_created`
- **Checkpoint**: `updated` timestamp of most recent issue

**Rate Limits:** Hourly quota with `Retry-After` header

---

## Document Normalization Pipeline

After raw data comes through the connector, it passes through `DocumentNormalizer`:

```python
class DocumentNormalizer:
    """Normalizes connector-specific output to UnifiedDocument."""

    async def normalize(self, source_type: str, raw_doc: dict, org_id: UUID) -> UnifiedDocument:
        match source_type:
            case "notion":
                return self._normalize_notion(raw_doc, org_id)
            case "slack":
                return self._normalize_slack(raw_doc, org_id)
            case "github":
                return self._normalize_github(raw_doc, org_id)
            # ... etc
```

### Normalization Rules per Source:

| Source | Content Extraction | Title | content_type | Metadata |
|--------|-------------------|-------|-------------|----------|
| Notion page | Block children → markdown | page.title | markdown | {page_id, database_id, last_edited_by} |
| Notion database | Rows → JSON | db.title | structured | {column_schema} |
| Confluence page | body.storage → HTML → markdown | page.title | markdown | {space_key, version_number} |
| Google Doc | export format → markdown | file.name | markdown | {mimeType, folder_path} |
| Slack message | text + thread | channel_name | slack_message | {channel_id, thread_ts, user} |
| GitHub issue | title + body + comments | title | markdown | {repo, number, labels, state} |
| GitHub PR | title + body + diff + reviews | title | markdown | {repo, number, branch} |
| GitHub code | file content | file_path | code | {repo, language, commit_sha} |
| Jira issue | summary + description + comments | key + summary | structured | {project, type, status, sprint} |

### Deduplication

```python
async def upsert_or_skip(self, doc: UnifiedDocument) -> UnifiedDocument | None:
    """Check if document already exists by (org_id, connector_id, external_id).
    If content_hash matches → skip. If different → update."""
    existing = await self.repo.get_by_external_id(doc.organization_id, doc.connector_id, doc.external_id)
    if existing and existing.content_hash == doc.content_hash:
        return None  # Skip — no changes
    elif existing:
        doc.id = existing.id  # Update in place
    return await self.repo.upsert(doc)
```

---

## Sync Orchestration (SyncService)

```python
class SyncService:
    """Orchestrates sync runs across all connectors."""

    async def trigger_full_sync(self, connector_id: UUID) -> ConnectorRun:
        """Kick off a full sync — dispatched to Celery."""
        run = await self.repo.create_run(connector_id, sync_mode="full")
        run_full_sync_task.delay(str(run.id))
        return run

    async def trigger_incremental_sync(self, connector_id: UUID) -> ConnectorRun:
        """Kick off incremental sync."""
        run = await self.repo.create_run(connector_id, sync_mode="incremental")
        run_incremental_sync_task.delay(str(run.id))
        return run

    async def schedule_syncs(self):
        """Periodic task: find all connectors due for sync and trigger them."""
        due_sources = await self.repo.get_due_connectors()
        for source in due_sources:
            await self.trigger_incremental_sync(source.id)
```

---

## Chunking Strategy (per Document Type)

| Source | Strategy | chunk_size | overlap | Notes |
|--------|----------|-----------|---------|-------|
| Markdown (Notion/Confluence) | Document-aware (H2/H3 split) | 512 tokens | 10% (50) | Preserve heading hierarchy in metadata |
| Slack messages | Thread-aware + semantic | 3-5 messages/chunk | 2 msg overlap | Group by thread_ts, propagate thread_id |
| Code (GitHub) | Format-aware (function/class boundaries) | 384 tokens | 0% | Protect code fences, keep file-level context |
| Structured (Jira issues) | Field-based | 256 tokens | 0 | summary+description+comments as single chunk |

All use **hierarchical parent-child**: small chunks indexed for retrieval, parent document IDs propagated for generation context.

---

## Error Handling & Reliability

```python
class ConnectorErrorHandler:
    """Centralized error handling for all connectors."""

    async def with_retry(self, fn: Callable, max_retries: int = 3) -> Any:
        """Exponential backoff with jitter. Respects Retry-After headers."""
        for attempt in range(max_retries):
            try:
                return await fn()
            except RateLimitError as e:
                wait = int(e.headers.get("Retry-After", 2 ** attempt))
                await asyncio.sleep(wait + random.uniform(0, 1))
            except TransientError:
                await asyncio.sleep(2 ** attempt + random.uniform(0, 1))
            except PermanentError:
                raise  # Don't retry auth failures
        raise MaxRetriesExceeded

    async def handle_sync_failure(self, run: ConnectorRun, error: Exception):
        """Update run status, log error, send alert if critical."""
        await self.repo.update_run_status(run.id, "failed", str(error))
        if run.items_processed == 0:  # Total failure
            await self.alert_service.send_alert(run.connector_id, "sync_total_failure")
```

---

## Implementation Order

1. `BaseConnector` with full abstract interface (Phase 2.1)
2. Slack connector first (simplest API, best for testing the pattern) (Phase 2.3)
3. GitHub connector (Phase 2.4)
4. Notion connector (Phase 2.2)
5. Google Drive extension (Phase 2.6)
6. Confluence connector (Phase 2.5)
7. Jira connector (Phase 2.7)
8. `ConnectorService` + `SyncService` (Phase 2.8, 2.9)
9. `DocumentNormalizer` (Phase 2.10)
10. API routes + Celery tasks (Phase 2.12, 2.13)
11. Incoming webhook receivers (Phase 2.14)
12. Tests (Phase 2.15, 2.16)

---

### OpenCode Delegation Notes

- **ultrabrain**: `BaseConnector` design, `SyncService` orchestration, `DocumentNormalizer` architecture
- **unspecified-high**: Each individual connector implementation (Slack, GitHub, Notion, etc.) — all can be delegated in parallel
- **quick**: Repositories, API routes, Celery task wiring
- **explore**: For reading template's existing `BaseSource` + `GoogleDriveSource` + `S3Source` to match patterns

---

*See `ARCHITECTURE.md` Part 1.2.1 for the Connector + ConnectorRun database schemas.*
