# Plan 07: Conflict Detection Agent — Production-Quality Improvement

## Current State Analysis

The ConflictDetectionAgent is the most sophisticated agent — uses a 7-node LangGraph StateGraph with interrupt/HITL, Slack+Email+Webhook alert channels, and API resume endpoints.

### File
- **`backend/app/services/agents/conflict_detection.py`** — 1046 lines

### Architecture
```
extract_claims → find_similar_claims → detect_contradictions → score_severity → 
  create_conflict_records → conflict_routing → send_alerts → END
                              ↓ (HITL)
                          interrupt()
                              ↓
                      approve/dismiss via API
```

### Critical Gaps

| # | Gap | File:Line | Impact |
|---|-----|-----------|--------|
| 1 | **Records created BEFORE HITL approval** — `create_conflict_records` stores in DB with "pending_approval" before `conflict_routing` asks for human decision | `conflict_detection.py:851-884` vs `886-931` | If human denies, records exist in DB as "dismissed" instead of never existing |
| 2 | **Dead code `node_conflict_routing`** — standalone function at line 384 registered as node at line 970 BUT the actual routing is the inline closure at line 886 | `conflict_detection.py:384-404, 886-931` | Confusing dual implementation; one never called |
| 3 | **No checkpointer in ConsolidationAgent** (but this is ConflictDetection — it HAS MemorySaver) | — | OK here, but the checkpointer is default MemorySaver, not Postgres |
| 4 | **No streaming** — `run()` calls `self._graph.ainvoke()` which blocks until complete | `conflict_detection.py:1040` | No progress events during 30s+ graph execution |
| 5 | **No Prometheus metrics wired** — `conflicts_detected_total` defined in `metrics.py:91` but never incremented | — | Observability blind spot |
| 6 | **Email writes to `/tmp/synapse_emails.log`** instead of real SMTP | `conflict_detection.py:572-665` | Emails never actually sent in production |
| 7 | **No max iteration guard** — graph has no cycle limit; edge case bug could infinite loop | — | Stuck agent |
| 8 | **HITL resume uses wrong DB URL** — sync `DATABASE_URL_SYNC` for `AsyncPostgresSaver` | `conflicts/endpoints.py:136` | Crash on resume |
| 9 | **No token tracking** — LLM token counts never logged | — | No cost visibility |
| 10 | **No contract tests** for HITL interrupt/resume flow | — | Regression risk on LangGraph version bumps |

---

## Production Target State

| Dimension | Target |
|-----------|--------|
| **Data integrity** | Conflict records created AFTER HITL approval, not before |
| **Reliability** | Email sends via real SMTP; resume doesn't crash |
| **Observability** | All Prometheus metrics wired; token costs tracked |
| **User experience** | Streaming progress events; real-time WebSocket updates |
| **Resilience** | Max iteration guard; circuit-breaker for Slack API |
| **Testability** | Node functions are testable (not closures); HITL flow has contract tests |

---

## Implementation Plan

### Phase 1: Fix Critical Data Integrity Bugs (Days 1-2)

**1.1 Reverse record creation order** — Create records AFTER HITL approval:

```python
# Current: create_conflict_records → conflict_routing (HITL)
# Fixed:   conflict_routing (HITL) → create_conflict_records

# In _build_graph():
graph = StateGraph(ConflictAgentState)

# Add nodes
graph.add_node("extract_claims", extract_claims)
graph.add_node("find_similar_claims", find_similar_claims)
graph.add_node("detect_contradictions", detect_contradictions)
graph.add_node("score_severity", score_severity)
graph.add_node("conflict_routing", conflict_routing)  # HITL happens here
graph.add_node("create_conflict_records", create_conflict_records)  # Records created AFTER approval
graph.add_node("send_alerts", send_alerts)

# Edges — linear but routing branches after HITL
graph.add_edge("extract_claims", "find_similar_claims")
graph.add_edge("find_similar_claims", "detect_contradictions")
graph.add_edge("detect_contradictions", "score_severity")
graph.add_edge("score_severity", "conflict_routing")

# Conditional: if approved → create records, if denied → END
def route_after_approval(state: ConflictAgentState) -> str:
    if state.get("approval_decision") is False:  # Denied
        return "end"
    return "create_conflict_records"

graph.add_conditional_edges("conflict_routing", route_after_approval, {
    "end": END,
    "create_conflict_records": "create_conflict_records",
})
graph.add_edge("create_conflict_records", "send_alerts")
```

**1.2 Remove dead code `node_conflict_routing`** — Delete lines 384-404 entirely.

**1.3 Fix HITL resume DB URL** — `conflicts/endpoints.py:136`:
```python
# Before
conn_string = str(settings.DATABASE_URL_SYNC)  # WRONG — sync URL
# After
conn_string = str(settings.DATABASE_URL)  # CORRECT — async URL
```

**1.4 Add real SMTP email** — Replace `/tmp/synapse_emails.log`:
```python
import aiosmtplib

class SmtpEmailService:
    def __init__(self):
        self.host = settings.SMTP_HOST
        self.port = settings.SMTP_PORT
        self.username = settings.SMTP_USER
        self.password = settings.SMTP_PASSWORD
        self.from_addr = settings.SMTP_FROM
    
    async def send(self, to: list[str], subject: str, body: str):
        message = MIMEText(body)
        message["Subject"] = subject
        message["From"] = self.from_addr
        message["To"] = ", ".join(to)
        
        try:
            async with aiosmtplib.SMTP(hostname=self.host, port=self.port) as smtp:
                if self.username:
                    await smtp.login(self.username, self.password)
                await smtp.send_message(message)
            logger.info(f"Email sent to {to}: {subject}")
        except Exception as e:
            logger.error(f"Failed to send email: {e}")
            raise
```

### Phase 2: Streaming & Observability (Days 3-4)

**2.1 Add streaming to ConflictDetectionAgent**:

```python
async def stream(self, initial_state: dict) -> AsyncIterator[ConflictEvent]:
    """Stream node-level progress events during conflict detection."""
    
    config = {"configurable": {"thread_id": str(uuid4())}}
    
    async for event in self._graph.astream(initial_state, config=config, 
                                           stream_mode="updates"):
        node_name = list(event.keys())[0]
        node_data = event[node_name]
        
        yield ConflictEvent(type="node_progress", node=node_name)
        
        if node_name == "extract_claims":
            yield ConflictEvent(type="claims_extracted", count=len(node_data.get("claims", [])))
        elif node_name == "detect_contradictions":
            yield ConflictEvent(type="contradictions_found", count=len(node_data.get("contradictions", [])))
        elif node_name == "conflict_routing" and "approval_decision" not in node_data:
            yield ConflictEvent(type="pending_approval", ...)
        elif node_name == "send_alerts":
            yield ConflictEvent(type="alerts_sent")
    
    yield ConflictEvent(type="done")
```

**2.2 Wire Prometheus metrics**:
```python
# In run() entry point
METRIC_AGENT_INVOCATIONS.labels(agent="conflict_detection", status="started").inc()
start = time.monotonic()

try:
    result = await self._graph.ainvoke(initial_state, config=config)
    duration = time.monotonic() - start
    
    METRIC_AGENT_INVOCATIONS.labels(agent="conflict_detection", status="completed").inc()
    METRIC_AGENT_DURATION.labels(agent="conflict_detection").observe(duration)
    METRIC_CONFLICTS_DETECTED.labels(severity=result.get("highest_severity", "unknown")).inc(
        len(result.get("conflict_ids", []))
    )
    
    return result
except Exception:
    METRIC_AGENT_INVOCATIONS.labels(agent="conflict_detection", status="failed").inc()
    raise
```

### Phase 3: Resilience & Error Handling (Days 5-6)

**3.1 Add max iteration guard** — Add to `ConflictAgentState` and graph edges:
```python
class ConflictAgentState(TypedDict):
    # ... existing fields ...
    iteration_count: int  # NEW — auto-incremented
    max_iterations: int = 25  # NEW

# In each node function, increment:
state["iteration_count"] = state.get("iteration_count", 0) + 1
if state["iteration_count"] > state.get("max_iterations", 25):
    raise RuntimeError(f"Max iterations ({state['max_iterations']}) exceeded")
```

**3.2 Add Slack circuit breaker**:
```python
class SlackCircuitBreaker:
    def __init__(self, redis: Redis, failures: int = 3, reset_timeout: int = 300):
        self.redis = redis
    
    async def can_send(self, webhook_url: str) -> bool:
        key = f"circuit:slack:{md5(webhook_url)}"
        state = await self.redis.get(key)
        if state == b"open":
            return False
        return True
    
    async def record_failure(self, webhook_url: str):
        key = f"circuit:slack:{md5(webhook_url)}"
        failures = await self.redis.incr(f"{key}:failures")
        if failures >= 3:
            await self.redis.setex(key, 300, b"open")  # 5min open
```

**3.3 Add retry with backoff for Slack/Email alerts**:
```python
async def _send_alert_with_retry(self, channel: str, fn, max_retries=2):
    for attempt in range(max_retries + 1):
        try:
            return await fn()
        except (httpx.HTTPError, smtplib.SMTPException) as e:
            if attempt < max_retries:
                await asyncio.sleep(2 ** attempt)
                continue
            logger.error(f"Alert channel {channel} failed after {max_retries} retries: {e}")
            METRIC_ALERT_FAILURES.labels(channel=channel).inc()
```

### Phase 4: Testing & Hardening (Days 7-8)

**4.1 Extract node functions from closures** — Make each node a module-level async function:
```python
# Before: inline closure inside _build_graph()
async def extract_claims(state):
    ... uses self.embedder, self.llm from closure scope ...

# After: module-level function with explicit deps
async def extract_claims_node(state: ConflictAgentState, *, 
                               llm: LLMProtocol, embedder: EmbedderProtocol) -> dict:
    ... pure function, all deps injected ...
```

**4.2 Add HITL contract test**:
```python
async def test_conflict_hitl_approve_then_create():
    """Verify conflict records are created AFTER approval, not before."""
    agent = ConflictDetectionAgent(...)
    result = await agent.run(initial_state)
    
    # HITL interrupted
    thread_id = result["configurable"]["thread_id"]
    
    # Approve
    agent2 = ConflictDetectionAgent(...)
    result2 = await agent2.graph.ainvoke(
        Command(resume=True),  # Approve
        config={"configurable": {"thread_id": thread_id}}
    )
    
    # Verify records exist AND are created AFTER approval
    assert len(result2["conflict_ids"]) > 0
    # Verify no "pending_approval" records exist
    pending = await db.execute(
        select(Conflict).where(Conflict.status == "pending_approval")
    )
    assert len(pending.all()) == 0
```

---

## Cost Optimization Strategy

| Technique | Savings | Implementation |
|-----------|---------|----------------|
| **Batch claim extraction** | 40% fewer LLM calls | Extract all claims from one document in one call |
| **Similar claim dedup** | 30% fewer Qdrant calls | Cache (claim_hash → results) during agent run |
| **Alert channel priority** | Avoid redundant costs | Only Slack for high severity, email only for critical |
| **Token tracking** | Cost visibility | `METRIC_AGENT_TOKENS` tracks per-run spend |

---

## Verification Criteria

- [ ] Conflict records created AFTER `conflict_routing` (HITL) approval, never before
- [ ] Dead code `node_conflict_routing` (line 384) removed
- [ ] HITL resume endpoint uses `DATABASE_URL` (async), not `DATABASE_URL_SYNC` (sync)
- [ ] Email uses `aiosmtplib` for real SMTP delivery, not `/tmp/synapse_emails.log`
- [ ] `stream()` method yields node-level progress events
- [ ] All 4 Prometheus metrics wired: `agent_invocations_total`, `agent_duration_seconds`, `conflicts_detected_total`, `agent_token_usage_total`
- [ ] Max iteration guard in `ConflictAgentState` (default 25)
- [ ] Slack circuit breaker prevents repeated failures to same webhook
- [ ] Alert channels have retry with exponential backoff (2 retries)
- [ ] Node functions are module-level (testable) not closures
- [ ] HITL contract test verifies approval-before-creation order
- [ ] `asyncio.CancelledError` not caught in blanket `except Exception` blocks
