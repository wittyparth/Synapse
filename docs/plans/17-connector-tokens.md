# Plan 17: Connector Token Management — Production-Quality Improvement

## Current State Analysis

Connector tokens manage OAuth access/refresh tokens for 6 external services (Notion, Confluence, Slack, GitHub, Jira, Google Drive). Uses Fernet symmetric encryption with MultiFernet key rotation and an `EncryptedText` SQLAlchemy TypeDecorator.

### Files
| File | Lines | Role |
|------|-------|------|
| `backend/app/services/token_encryption.py` | ~100 | Fernet encryption + MultiFernet key rotation |
| `backend/app/db/models/connector.py` | (relevant) | EncryptedText TypeDecorator |
| `backend/app/worker/celery_app.py` | (relevant) | `refresh_expiring_tokens` beat task (every 30min) |

### Critical Gaps

| # | Gap | File:Line | Impact |
|---|-----|-----------|--------|
| 1 | **No token rotation policy** — tokens encrypted at rest but never auto-rotated | — | Long-lived encrypted tokens increase exposure |
| 2 | **No token usage audit trail** — no logging of when/where tokens were used | — | Can't detect unauthorized usage |
| 3 | **No token scope minimisation** — tokens stored with the full OAuth scope granted at initial auth | — | Over-permissioned tokens |
| 4 | **No token expiry dashboard** — no overview of expiring tokens across connectors | — | Token expiry surprises |
| 5 | **No webhook for token refresh failures** — if refresh fails, no alerting | — | Connector silently breaks |
| 6 | **No token revocation on connector deletion** — when connector removed, token not explicitly revoked | — | Orphaned tokens |
| 7 | **`refresh_expiring_tokens` is catch-all** — tries ALL connectors, not just those near expiry | — | Unnecessary refresh checks |

---

## Production Target State

| Dimension | Target |
|-----------|--------|
| **Security** | Automatic token rotation (7d for access, 30d for refresh); explicit revocation on connector delete |
| **Observability** | Token expiry dashboard; webhook alerts for refresh failures; token usage audit trail |
| **Efficiency** | Only refresh tokens that will expire within 24h; skip tokens with > 7d remaining |
| **Reliability** | Webhook notification when connector auth status changes |

---

## Implementation Plan

### Phase 1: Token Lifecycle Management (Days 1-2)

**1.1 Add token rotation policy**:
```python
class TokenRotationPolicy:
    """Automatic token rotation based on age."""
    
    ACCESS_TOKEN_ROTATION_DAYS = 7
    REFRESH_TOKEN_ROTATION_DAYS = 30
    
    async def should_rotate_access(self, connector: Connector) -> bool:
        """Rotate access token if older than threshold."""
        if not connector.token_rotated_at:
            return True
        age = (datetime.now(UTC) - connector.token_rotated_at).days
        return age >= self.ACCESS_TOKEN_ROTATION_DAYS
    
    async def rotate_access_token(self, connector: Connector, connector_service) -> bool:
        """Force-rotate access token using refresh token."""
        if not connector.refresh_token:
            logger.warning(f"No refresh token for connector {connector.id}, can't rotate")
            return False
        
        try:
            new_token = await connector_service.refresh_access_token(
                connector.refresh_token_decrypted
            )
            connector.access_token = new_token.access_token
            connector.token_rotated_at = datetime.now(UTC)
            connector.access_token_expires_at = new_token.expires_at
            await db.flush()
            
            METRIC_TOKEN_ROTATIONS.labels(connector_type=connector.connector_type, status="success").inc()
            return True
        except Exception as e:
            logger.error(f"Token rotation failed for connector {connector.id}: {e}")
            METRIC_TOKEN_ROTATIONS.labels(connector_type=connector.connector_type, status="failed").inc()
            raise
```

**1.2 Add token revocation on connector deletion**:
```python
class ConnectorDeletionService:
    """Ensure tokens are revoked when connectors are deleted."""
    
    async def delete_connector(self, connector_id: UUID, db: AsyncSession):
        """Delete connector and revoke its tokens."""
        
        connector = await connector_repo.get_by_id(connector_id, db)
        if not connector:
            raise NotFoundError("Connector not found")
        
        # Revoke tokens at the provider
        try:
            connector_service = get_connector_service(connector.connector_type)
            await connector_service.revoke_tokens(connector)
            logger.info(f"Tokens revoked for connector {connector_id}")
        except Exception as e:
            logger.warning(f"Token revocation failed for connector {connector_id}: {e}")
            # Continue with deletion even if revocation fails
        
        # Delete from DB
        await connector_repo.delete(connector_id, db)
        await db.flush()
        
        # Alert if token revocation failed
        METRIC_CONNECTOR_DELETIONS.labels(revoked=str(token_revoked).lower()).inc()
```

### Phase 2: Observability & Alerting (Days 3-4)

**2.1 Add token expiry dashboard service**:
```python
class TokenHealthService:
    async def get_token_health(self, org_id: UUID) -> TokenHealthReport:
        """Return overview of token health across all connectors."""
        
        connectors = await connector_repo.get_by_org(org_id)
        
        now = datetime.now(UTC)
        expiring_soon = []
        expired = []
        healthy = []
        
        for conn in connectors:
            expires_at = conn.access_token_expires_at
            if not expires_at:
                expired.append(conn)
            elif expires_at < now:
                expired.append(conn)
            elif expires_at < now + timedelta(days=7):
                expiring_soon.append({"connector": conn, "expires_in_days": (expires_at - now).days})
            else:
                healthy.append(conn)
        
        return TokenHealthReport(
            total=len(connectors),
            healthy=len(healthy),
            expiring_soon=len(expiring_soon),
            expired=len(expired),
            expiring_details=expiring_soon[:10],
            health_score=len(healthy) / max(len(connectors), 1) * 100
        )
```

**2.2 Add webhook alerts for token events**:
```python
class TokenAlertService:
    async def handle_refresh_failure(self, connector: Connector, error: str):
        """Alert on token refresh failure."""
        
        # Log to audit trail
        await audit_repo.create(AuditLog(
            organization_id=connector.organization_id,
            action="token.refresh_failed",
            resource_type="connector",
            resource_id=connector.id,
            metadata={"error": error, "connector_type": connector.connector_type}
        ))
        
        # Dispatch webhook
        if connector.organization_id:
            await webhook_dispatcher.dispatch(
                WebhookEventType.CONNECTOR_AUTH_FAILED,
                {
                    "connector_id": str(connector.id),
                    "connector_type": connector.connector_type,
                    "error": error,
                    "token_expired": connector.access_token_expires_at and \
                        connector.access_token_expires_at < datetime.now(UTC)
                },
                connector.organization_id
            )
        
        # Prometheus metric
        METRIC_TOKEN_REFRESH_FAILURES.labels(
            connector_type=connector.connector_type
        ).inc()
    
    async def notify_expiring_soon(self, org_id: UUID, expiring_connectors: list):
        """Send summary of expiring tokens."""
        if not expiring_connectors:
            return
        
        await webhook_dispatcher.dispatch(
            WebhookEventType.TOKENS_EXPIRING_SOON,
            {"connectors": expiring_connectors, "organization_id": str(org_id)},
            org_id
        )
```

### Phase 3: Efficiency (Days 5-6)

**3.1 Optimize refresh task** — Only refresh tokens that need it:
```python
# Current: refresh_expiring_tokens tries ALL connectors every 30 minutes
# Fixed: Only refresh tokens expiring within 24h

async def refresh_expiring_tokens():
    """Only refresh tokens that will expire within 24h."""
    
    now = datetime.now(UTC)
    expiry_threshold = now + timedelta(hours=24)
    
    # Query only tokens that need refresh
    stmt = select(Connector).where(
        Connector.access_token_expires_at < expiry_threshold,
        Connector.access_token_expires_at > now,  # not already expired
        Connector.is_active == True
    )
    
    result = await db.execute(stmt)
    connectors = result.scalars().all()
    
    logger.info(f"Found {len(connectors)} tokens needing refresh within 24h")
    
    for connector in connectors:
        try:
            await _refresh_single_token(connector)
            METRIC_TOKEN_REFRESHES.labels(connector_type=connector.connector_type, status="success").inc()
        except Exception as e:
            logger.error(f"Token refresh failed for connector {connector.id}: {e}")
            METRIC_TOKEN_REFRESHES.labels(connector_type=connector.connector_type, status="failed").inc()
            await alert_service.handle_refresh_failure(connector, str(e))
```

**3.2 Add token usage audit trail**:
```python
class TokenUsageTracker:
    """Track when tokens are used for API calls."""
    
    async def record_usage(self, connector_id: UUID, action: str, success: bool):
        """Record a token usage event."""
        
        await token_usage_repo.create(TokenUsage(
            connector_id=connector_id,
            action=action,
            success=success,
            timestamp=datetime.now(UTC)
        ))
        
        # Alert on suspicious patterns
        recent_failures = await token_usage_repo.count_recent_failures(
            connector_id, minutes=5
        )
        if recent_failures >= 10:
            await alert_service.handle_suspicious_activity(connector_id)
```

---

## Cost Optimization Strategy

| Technique | Savings | Implementation |
|-----------|---------|----------------|
| **Targeted refresh** | 80% fewer refresh API calls | Only refresh tokens expiring within 24h |
| **Token rotation** | Limits breach impact | Shorter-lived tokens = less exposure |
| **Revocation on delete** | Zero orphaned tokens | Explicit token revocation at provider |
| **Audit trail** | Early breach detection | Token usage patterns monitored |

---

## Verification Criteria

- [ ] `refresh_expiring_tokens` only queries tokens expiring within 24h (not all connectors)
- [ ] Token rotation policy: access tokens rotated every 7d, refresh tokens every 30d
- [ ] Connector deletion explicitly revokes tokens at the provider before DB deletion
- [ ] Token expiry dashboard endpoint returns health report with expiring/expired counts
- [ ] Webhook alerts for refresh failures and tokens expiring within 7 days
- [ ] Token usage audit trail records every token use with action, success/failure
- [ ] Suspicious activity detection: >10 failures in 5min triggers alert
- [ ] Prometheus metrics: `synapse_token_rotations_total`, `synapse_token_refresh_failures_total`, `synapse_connector_deletions_total`
- [ ] Orphaned connector tokens that fail refresh result in connector auto-deactivation
