# Feature 09: Webhooks & API

## What This Is

Synapse emits outbound webhooks for every significant event: connector sync completion, conflict detection, decision creation, knowledge graph updates, staleness flags. Each webhook is HMAC-SHA256 signed, delivered with exponential backoff retry, and has per-webhook circuit breaker protection.

**Template provides:** Webhook + WebhookDelivery models, webhook management API, rate limiting infrastructure.

---

## Event Types

| Event | Payload | Trigger |
|-------|---------|---------|
| `connector.sync.completed` | `{connector_id, connector_type, items_processed, duration_ms}` | After any sync completes |
| `connector.sync.failed` | `{connector_id, connector_type, error}` | After sync failure |
| `conflict.detected` | `{conflict_id, title, severity, sources}` | When new conflict found |
| `conflict.resolved` | `{conflict_id, resolution_type, resolved_by}` | When conflict resolved |
| `decision.created` | `{decision_id, title, decided_by, options}` | When decision logged |
| `knowledge.graph.updated` | `{entity_count, relationship_count, affected_entities}` | After KG modification |
| `staleness.flagged` | `{resource_type, resource_id, score, contradiction}` | When item flagged stale |
| `search.performed` | `{query, result_count, latency_ms}` | Audit-only — opt-in |

---

## Delivery Protocol

### Signing

```python
class WebhookSigner:
    async def sign(self, secret: str, payload: dict, delivery_id: str) -> dict:
        """HMAC-SHA256 sign a webhook payload."""
        payload_bytes = json.dumps(payload).encode()
        timestamp = str(int(time.time()))
        signature_body = f"{delivery_id}.{timestamp}.{payload_bytes.decode()}"
        signature = hmac.new(
            secret.encode(), signature_body.encode(), hashlib.sha256
        ).hexdigest()
        
        return {
            "headers": {
                "X-Synapse-Delivery-Id": delivery_id,
                "X-Synapse-Signature": f"sha256={signature}",
                "X-Synapse-Timestamp": timestamp,
                "X-Synapse-Event": payload["event"],
                "Content-Type": "application/json",
            },
            "body": payload_bytes,
        }
```

### Retry Strategy

| Attempt | Delay | Jitter | Total Wait |
|---------|-------|--------|------------|
| 1 | 0s | — | 0s |
| 2 | 5s | ±1s | ~5s |
| 3 | 25s | ±5s | ~30s |
| 4 | 125s | ±25s | ~2m 35s |
| 5 | 625s | ±125s | ~13m |

After 5 failed attempts → mark delivery as `failed` permanently.

### Circuit Breaker

```python
class WebhookCircuitBreaker:
    """After 5 consecutive failures, pause webhook for 5 minutes."""
    
    FAILURE_THRESHOLD = 5
    COOLDOWN_MINUTES = 5
    
    async def should_dispatch(self, webhook_id: UUID) -> bool:
        recent = await self.get_recent_deliveries(webhook_id, limit=self.FAILURE_THRESHOLD)
        if len(recent) < self.FAILURE_THRESHOLD:
            return True
        if all(d.status == "failed" for d in recent):
            last_failure = max(d.created_at for d in recent)
            if (datetime.now() - last_failure).seconds < self.COOLDOWN_MINUTES * 60:
                return False  # Circuit open
        return True
```

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | /api/v1/webhooks | List configured webhooks |
| POST | /api/v1/webhooks | Create webhook (url, events[], secret) |
| DELETE | /api/v1/webhooks/{id} | Delete webhook |
| GET | /api/v1/webhooks/{id}/deliveries | Delivery history |
| POST | /api/v1/webhooks/{id}/test | Send test event |

**Note:** Template already has webhook model + service. Extend with Synapse event types + stricter delivery guarantees.

---

### OpenCode Delegation Notes
- **ultrabrain**: WebhookDispatcher with retry + circuit breaker, HMAC signer
- **quick**: Extend template's webhook routes, add delivery status tracking
