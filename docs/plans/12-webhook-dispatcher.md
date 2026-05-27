# Plan 12: Webhook Dispatcher — Production-Quality Improvement

## Current State Analysis

The WebhookDispatcher is a Redis-backed outbound webhook dispatcher with circuit breaker, delivery record persistence, and Celery task queueing. Supports 8 event types.

### Files
| File | Lines | Role |
|------|-------|------|
| `backend/app/services/webhook_dispatcher.py` | 165 | Event dispatcher with circuit breaker |
| `backend/app/services/webhook.py` | 239 | HMAC-signed webhook delivery, SSRF validation |
| `backend/app/db/models/webhook.py` | 82 | Webhook + WebhookDelivery models |
| `backend/app/worker/tasks/webhook_tasks.py` | 195 | Reliable delivery with exponential retry + circuit breaker |

### Critical Gaps

| # | Gap | File:Line | Impact |
|---|-----|-----------|--------|
| 1 | **Circuit breaker logic DUPLICATED** — both `webhook_dispatcher.py` and `webhook_tasks.py` have independent circuit breaker implementations | Both files | Different failure counts, different reset logic |
| 2 | **No Prometheus metrics** — `circuit_breaker_open_total` and `webhook_delivery_duration_seconds` defined in `metrics.py` but never used | — | No observability |
| 3 | **Max failures (5) and reset timeout (5min) hardcoded** | `webhook_dispatcher.py:47-48` | Not configurable |
| 4 | **No webhook signing key rotation** — HMAC secret is static | `webhook.py` | No rotation policy |
| 5 | **Delivery TTL not configurable** — results stored for Celery default 1 hour | `celery_app.py` | May lose delivery tracking |
| 6 | **No webhook event batching** — each dispatch creates a separate Celery task | — | Webhook floods from bulk operations |
| 7 | **No retry configuration exposed** — Celery max_retries=3 hardcoded | `webhook_tasks.py` | Can't adjust per webhook |
| 8 | **No dead letter queue** — permanently failed deliveries just stop retrying | — | No alerting on permanent failures |

---

## Production Target State

| Dimension | Target |
|-----------|--------|
| **Reliability** | Single circuit breaker implementation; configurable failure/reset settings |
| **Observability** | All Prometheus metrics wired; delivery success/failure tracked per webhook URL |
| **Resilience** | Dead letter queue for permanently failed deliveries; alerting on circuit breaker open |
| **Configurability** | Per-webhook retry policy, timeout, signing key rotation |
| **Scalability** | Event batching for bulk operations; rate limiting per webhook URL |

---

## Implementation Plan

### Phase 1: Consolidate Circuit Breaker (Days 1-2)

**1.1 Create shared circuit breaker** — `backend/app/services/utils/circuit_breaker.py`:
```python
class RedisCircuitBreaker:
    """Shared circuit breaker used by both dispatcher and delivery worker."""
    
    def __init__(self, redis: Redis, max_failures: int = 5, reset_timeout: int = 300):
        self.redis = redis
        self.max_failures = max_failures
        self.reset_timeout = reset_timeout
    
    async def is_open(self, url: str) -> bool:
        key = self._key(url)
        state = await self.redis.get(f"cb:{key}")
        if state == b"open":
            return True
        return False
    
    async def record_success(self, url: str):
        key = self._key(url)
        await self.redis.delete(f"cb:{key}")
        await self.redis.delete(f"cb:{key}:failures")
    
    async def record_failure(self, url: str) -> int:
        key = self._key(url)
        failures = await self.redis.incr(f"cb:{key}:failures")
        if failures >= self.max_failures:
            await self.redis.setex(f"cb:{key}", self.reset_timeout, b"open")
            await self.redis.delete(f"cb:{key}:failures")
            logger.warning(f"Circuit breaker opened for {url} ({failures} failures)")
            METRIC_CIRCUIT_BREAKER_OPEN.labels(url=url).inc()
        return failures
    
    def _key(self, url: str) -> str:
        return md5(url.encode()).hexdigest()
```

**1.2 Use shared breaker in both dispatcher and delivery worker**:
```python
# webhook_dispatcher.py — for dispatch-time check
async def dispatch(...):
    if await self.circuit_breaker.is_open(event.url):
        logger.warning(f"Circuit breaker open for {event.url}, skipping")
        return {"skipped": True, "reason": "circuit_breaker_open"}
    # ... proceed with creating delivery and queueing task

# webhook_tasks.py — for delivery-time recording
async def _deliver(url, payload, ...):
    if await self.circuit_breaker.is_open(url):
        # Don't even try — skip delivery and mark as failed
        delivery.status = "failed"
        delivery.error = "Circuit breaker open"
        return
    
    try:
        # ... attempt delivery ...
        await self.circuit_breaker.record_success(url)
    except Exception:
        await self.circuit_breaker.record_failure(url)
        raise
```

### Phase 2: Observability & Configurability (Days 3-4)

**2.1 Wire Prometheus metrics**:
```python
METRIC_WEBHOOK_DELIVERIES = Counter(
    "synapse_webhook_deliveries_total",
    "Webhook delivery attempts", ["status"]
)
METRIC_WEBHOOK_DELIVERY_DURATION = Histogram(
    "synapse_webhook_delivery_duration_seconds",
    "Webhook delivery latency", ["url"],
    buckets=[0.1, 0.5, 1, 2, 5, 10, 30]
)
METRIC_CIRCUIT_BREAKER_OPEN = Counter(
    "synapse_circuit_breaker_open_total",
    "Circuit breaker open events", ["url"]
)

# In deliver_webhook task:
start = time.monotonic()
try:
    await _do_delivery(...)
    METRIC_WEBHOOK_DELIVERIES.labels(status="success").inc()
except Exception:
    METRIC_WEBHOOK_DELIVERIES.labels(status="failed").inc()
finally:
    METRIC_WEBHOOK_DELIVERY_DURATION.labels(url=url).observe(time.monotonic() - start)
```

**2.2 Make failure/reset configurable** — Per-webhook settings:
```python
class WebhookConfig(BaseModel):
    max_failures: int = 5
    reset_timeout_seconds: int = 300
    delivery_timeout_seconds: int = 30
    max_retries: int = 3
    retry_delay_seconds: int = 60

# In Webhook model:
class Webhook(Base):
    __tablename__ = "webhooks"
    # ... existing fields ...
    config: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))  # Per-webhook overrides
```

### Phase 3: Production Hardening (Days 5-7)

**3.1 Add event batching** — Aggregate events before dispatch:
```python
class BatchedWebhookDispatcher:
    """Aggregate events to reduce webhook call volume."""
    
    def __init__(self, redis: Redis, batch_window: int = 5):  # 5 second window
        self.redis = redis
        self.batch_window = batch_window
    
    async def dispatch(self, event_type: str, payload: dict, org_id: UUID):
        """Buffer events and flush on batch window or first event."""
        key = f"webhook:batch:{org_id}:{event_type}"
        
        # Add to batch
        await self.redis.rpush(key, json.dumps(payload))
        batch_size = await self.redis.llen(key)
        
        # Flush if batch threshold reached
        if batch_size >= 10:
            await self._flush_batch(org_id, event_type)
        else:
            # Set TTL — flush when window expires
            await self.redis.expire(key, self.batch_window, nx=True)
```

**3.2 Add dead letter queue**:
```python
# In webhook_tasks.py:
async def _handle_permanent_failure(delivery_id: UUID, url: str, error: str):
    """Move permanently failed delivery to dead letter queue."""
    
    # Update delivery status
    delivery.status = "dead"
    delivery.error = error
    await db.flush()
    
    # Notify ops
    logger.error(f"Webhook {delivery_id} to {url} moved to DLQ: {error}")
    
    # Alert via Slack/admin webhook
    if settings.SLACK_WEBHOOK_URL:
        await send_slack_alert(f"🔴 Webhook DLQ: {url}\nError: {error}")
```

**3.3 Add HMAC key rotation**:
```python
class WebhookSigner:
    def __init__(self, secret_store: KeyStore):
        self.secret_store = secret_store
    
    async def sign(self, payload: bytes, webhook_id: UUID) -> tuple[str, int]:
        """Sign payload with current key version."""
        key, version = await self.secret_store.get_current_key("webhook_hmac")
        signature = hmac.new(key, payload, hashlib.sha256).hexdigest()
        return signature, version
    
    async def verify(self, payload: bytes, signature: str, webhook_id: UUID) -> bool:
        """Verify with any non-expired key version."""
        for key, version in await self.secret_store.get_active_keys("webhook_hmac"):
            expected = hmac.new(key, payload, hashlib.sha256).hexdigest()
            if hmac.compare_digest(signature, expected):
                return True
        return False
```

---

## Cost Optimization Strategy

| Technique | Savings | Implementation |
|-----------|---------|----------------|
| **Event batching** | 90% fewer webhook calls | Aggregate 10 events into 1 webhook |
| **Circuit breaker** | 100% skip on failing endpoints | Stop delivery after 5 failures |
| **Dead letter queue** | Prevents infinite retry costs | Move permanently failed to DLQ after max_retries |
| **Configurable retry** | Fine-tune per webhook | Less retries for low-priority webhooks |

---

## Verification Criteria

- [ ] Single `RedisCircuitBreaker` class in `app/services/utils/circuit_breaker.py`, used by both dispatcher and delivery worker
- [ ] Redundant circuit breaker logic removed from `webhook_dispatcher.py` and `webhook_tasks.py`
- [ ] All 3 Prometheus metrics wired: `synapse_webhook_deliveries_total`, `synapse_webhook_delivery_duration_seconds`, `synapse_circuit_breaker_open_total`
- [ ] Max failures and reset timeout configurable per-webhook via `WebhookConfig`
- [ ] Event batching aggregates 10 events per window before dispatch
- [ ] Dead letter queue for permanently failed deliveries with Slack alert
- [ ] HMAC signing key is rotatable (multiple active versions supported)
- [ ] Delivery TTL configurable
- [ ] `asyncio.CancelledError` not caught in blanket `except Exception` blocks
