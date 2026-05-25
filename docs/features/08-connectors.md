# Feature 08: Connectors — Per-Connector Implementation Specs

## What This Is

Detailed per-connector implementation specifications — OAuth flows, sync strategies, webhook handlers, rate limits, and gotchas. Extends `docs/features/01-ingestion-pipeline.md` with connector-specific details.

See `01-ingestion-pipeline.md` for the `BaseConnector` interface and `SyncService` orchestration.

---

## Summary Matrix

| Connector | OAuth | Auth URL | Scopes | Rate Limit | Pagination | Delta | Webhook Verify |
|-----------|-------|----------|--------|-----------|------------|-------|---------------|
| Notion | OAuth 2.0 | api.notion.com/v1/oauth | `read_content`, `comment` | 3 req/s avg | Cursor (100/page) | Webhook + last_edited_time | `Notion-Webhook-Signature` (HMAC-SHA256) |
| Confluence | OAuth 2.0 (3LO) | auth.atlassian.com | `read:confluence-content.all` | Points/hr | Cursor v2, Offset v1 | Webhook + CQL | Atlassian Connect JWT |
| Google Drive | OAuth 2.0 | accounts.google.com | `drive.readonly` | 1000/100s/user | Token (100/page) | changes.watch + startPageToken | Pub/Sub JWT |
| Slack | OAuth 2.0 v2 | slack.com/oauth/v2 | `channels:history`, `files:read`, `users:read` | 1/s/method/tier | Cursor (200) | Events API | `X-Slack-Signature` (HMAC-SHA256) |
| GitHub | OAuth/GitHub App | github.com/login/oauth | `repo`, `read:org` | 5k-15k/hr | Link header/Cursor | Webhook | `X-Hub-Signature-256` (HMAC-SHA256) |
| Jira | OAuth 2.0 (3LO) | auth.atlassian.com | `read:jira-work` | Hourly quota | startAt/maxResults | Webhook + JQL | Atlassian Connect JWT |

---

## Per-Connector Details

### Notion

**Delta Sync Watermark:** `last_edited_time` timestamp from most recent synced page.

**Webhook Events (8 types):** `page.created`, `page.content_updated`, `page.deleted`, `page.moved`, `page.properties_updated`, `database.content_updated`, `database.schema_updated`, `comment.created`. Events only contain entity ID — re-fetch via API. ~1 min aggregation delay.

**Content:** Pages → `content_type="markdown"`, Databases → `content_type="structured"`, Comments → attached as `related_content`.

### Confluence

**Cloud ID Discovery:** `GET /oauth/token/accessible-resources` returns `[{id, name, url}]` — use `id` as `cloud_id` in API path.

**Delta Sync Watermark:** `modified_date` from most recent page. CQL: `type=page AND lastmodified>=-1d`.

**Gotcha:** CQL body expansion limits results to 50. Fetch body separately for each page.

### Google Drive

**Delta Sync (Changes API):** `GET /drive/v3/changes/startPageToken` → register webhook `POST /changes/watch` → poll `GET /changes?pageToken={token}` → save `newStartPageToken`.

**Critical:** Shared drives have SEPARATE change logs. Must track both user drive + all shared drives.

### Slack

**Delta Sync Watermark:** `latest` timestamp from last channel sync. Pass as `oldest` param to `conversations.history`.

**Events API Constraint:** Must respond within 3 seconds. Acknowledge immediately, process async.

**Token Rotation:** Refresh tokens before expiry. Track expiration in `token_expires_at`.

### GitHub

**Recommendation:** Use GitHub App (not OAuth) — scales rate limits (5000 + 50/repo + 50/user/hr), per-repo access, bot attribution.

**Webhook Events:** `push` (commits array), `pull_request` (opened/closed/synchronize), `issues` (opened/edited/closed), `issue_comment`. 3 retries with exponential backoff.

**Content:** Issues → markdown (title+body+comments), PRs → markdown (title+body+diff), Code → `content_type="code"`.

### Jira

**Delta Sync Watermark:** `updated` timestamp. JQL: `project = X AND updated >= -1d`.

**JQL Filtering for Webhooks:** Only supported for: `jira:issue_created`, `jira:issue_updated`, `jira:issue_deleted`, `comment_created/updated/deleted`. Use `jqlFilter` to scope.

**max_result_window:** Default 10,000. Use date range partitioning for orgs with >10K issues.

---

### OpenCode Delegation Notes
- All 6 connectors in parallel via `unspecified-high` (each is self-contained)
- Base test fixture: mock HTTP responses for each connector's key endpoints
