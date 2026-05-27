# Plan 01: LangGraph Assistant — Production-Quality Improvement

## Current State Analysis

The LangGraph Assistant system has **three independent StateGraph implementations** with no shared abstractions and **two competing routing systems** that are not wired together.

### Files
| File | Lines | Role |
|------|-------|------|
| `backend/app/agents/langgraph_assistant.py` | 416 | Core ReAct agent — sync-in-async bug, model recreated per node |
| `backend/app/agents/graph.py` | 315 | MasterAgent — **broken import** (`from app.tools import ALL_TOOLS` fails) |
| `backend/app/agents/prompts.py` | 65 | System prompts with RAG grounding rules |
| `backend/app/agents/tools/rag_tool.py` | 173 | Sync wrapper for async RAG — new event loop per call |
| `backend/app/services/agents/supervisor.py` | 486 | LLM intent classifier — duplicate dispatch logic |
| `backend/app/services/llm.py` | 293 | Multi-provider LLM factory |
| `backend/app/api/routes/v1/agent.py` | 335 | WebSocket streaming endpoint |

### Critical Bugs Found

| # | Bug | File:Line | Severity |
|---|-----|-----------|----------|
| 1 | **Broken import** | `graph.py:70` — `from app.tools import ALL_TOOLS` — module `app.tools` does not exist | CRITICAL |
| 2 | **Sync-in-async blocking** | `langgraph_assistant.py:134` — `model.invoke()` in async context blocks event loop | CRITICAL |
| 3 | **Wrong DB URL** | `conflicts/endpoints.py:136` — sync URL passed to `AsyncPostgresSaver` | CRITICAL |
| 4 | **Thread-unsafe setup flag** | `langgraph_assistant.py:98,297-299` — class-level `_setup_done` without locks | HIGH |
| 5 | **No max iteration guard** | `AgentState` has only `messages` field — infinite ReAct loop possible | HIGH |
| 6 | **No checkpointer in ConsolidationAgent** | `consolidation.py:591` — graph compiled without checkpointer | HIGH |
| 7 | **Model recreated per node** | `langgraph_assistant.py:128` — `_create_model()` called on every agent node | MEDIUM |

### Architecture Issues
- **Two routing systems compete**: MasterAgent (tool-based LangGraph routing) vs SupervisorAgent (LLM intent classification) — not wired together
- **No graph abstraction**: Each graph has duplicated node/edge/checkpointer patterns
- **Sub-agent nodes defined as closures** in `graph.py` — cannot be imported, tested, or reused
- **DRY violation**: Onboarding/conflict/decision/consolidation logic duplicates between `graph.py` and `supervisor.py:dispatch()`
- **25x model creation overhead**: Each node invocation creates a new `ChatOpenAI` with fresh HTTP pool

### Gaps
- **No Prometheus metrics** incremented during agent execution (counters/histograms defined in `metrics.py` but never wired)
- **No token/cost tracking** — `agent_token_usage_total` never populated
- **No streaming** from non-query agents in supervisor
- **No HITL** in MasterAgent
- **No graceful degradation** on LLM provider failure
- **No caching** of LLM responses or intent classifications
- **~5% test coverage** on agent code — MasterAgent, ConflictDetectionAgent, DecisionExtractorAgent have 0 tests

---

## Production Target State (Beyond Current)

| Dimension | Target |
|-----------|--------|
| **Reliability** | Zero crash bugs; graceful degradation on provider failure; circuit-breaker on LLM endpoints |
| **Observability** | Every agent invocation tracked (latency, tokens, model, outcome) in Prometheus + Logfire; cost attribution per org/user |
| **Efficiency** | Model created once and reused; no sync-in-async; max iteration guard prevents runaway |
| **Testability** | All graph nodes are testable functions (not closures); 80%+ coverage; all 5 agents tested |
| **Streaming** | All agents support token streaming via supervisor; WebSocket real-time updates |
| **Cost** | Response caching for identical queries; cheap model for routing; expensive model only for synthesis |
| **Safety** | HITL gates for destructive operations; timeout on graph execution; token limit protection |

---

## Architecture Changes

### 1. Unified Agent Base Class
```
AgentBase
├── LangGraphAssistant (ReAct agent)
├── MasterAgent (routing + orchestration)
├── ConflictDetectionAgent
├── ConsolidationAgent
├── DecisionExtractorAgent
└── SupervisorAgent (not a graph, uses AgentBase for LLM)
```

Shared via `app/agents/base.py`:
- Model creation (singleton per config)
- Checkpointer setup (async, thread-safe)
- Logfire spans
- Prometheus metrics wiring
- Token extraction from LLM responses

### 2. Merge Routing Systems
Single routing path: Supervisor → MasterAgent → sub-agents

```
User Query → SupervisorAgent.route() → intent + confidence
  ├── confidence ≥ 0.6 → MasterAgent dispatches to sub-graph
  └── confidence < 0.6 → fallback to ReAct agent with all tools
```

### 3. Graph Architecture
```
Supervisor → MasterGraph
  ├── agent_node (ReAct with tools)
  ├── conflict_subgraph (ConflictDetectionAgent compiled as sub-graph)
  ├── consolidation_subgraph
  ├── decision_subgraph
  ├── onboarding_subgraph
  └── staleness_subgraph
```

Each sub-graph exposes: `name`, `description`, `input_schema`, `output_schema`, `graph` (compiled)

---

## Implementation Plan

### Phase 1: Fix Critical Bugs (Days 1-2)

**1.1 Fix broken import** — `backend/app/agents/graph.py:70`
```python
# Before
from app.tools import ALL_TOOLS  # ModuleNotFoundError
# After
from app.agents.langgraph_assistant import ALL_TOOLS
```

**1.2 Fix sync-in-async** — `backend/app/agents/langgraph_assistant.py:123-143`
```python
# Before
def _agent_node(self, state: AgentState) -> dict:
    model = self._create_model()
    response = model.invoke(messages)  # blocks
# After
async def _agent_node(self, state: AgentState) -> dict:
    model = await self._get_or_create_model()  # singleton
    response = await model.ainvoke(messages)
```

**1.3 Fix thread-unsafe setup** — Replace class-level `_setup_done` with `asyncio.Lock`:
```python
_setup_lock = asyncio.Lock()

async def _ensure_checkpointer_setup(self):
    async with self._setup_lock:
        if not self._checkpointer_setup:
            ...setup...
            self._checkpointer_setup = True
```

**1.4 Fix AsyncPostgresSaver URL** — Use `DATABASE_URL` (async) not `DATABASE_URL_SYNC`:
```python
url = settings.DATABASE_URL  # postgresql+asyncpg://...
self._checkpointer = await AsyncPostgresSaver.from_conn_string(url)
```

### Phase 2: Observability & Monitoring (Days 3-4)

**2.1 Create AgentMetrics context manager** (`backend/app/agents/metrics.py`):
```python
class AgentMetrics:
    """Context manager wrapping agent invocation with full observability."""
    
    async def __aenter__(self):
        self.start = time.monotonic()
        self.span = logfire.span(f"{self.agent_name}.{self.method}")
        return self
    
    async def __aexit__(self, ...):
        duration = time.monotonic() - self.start
        METRIC_AGENT_INVOCATIONS.labels(agent=self.agent_name, status=status).inc()
        METRIC_AGENT_DURATION.labels(agent=self.agent_name).observe(duration)
        METRIC_AGENT_TOKENS.labels(agent=self.agent_name).inc(tokens)
```

**2.2 Extract tokens from all LLM responses** — Add to `LLMClient.invoke()`:
```python
result = await self._get_model().ainvoke(...)
if hasattr(result, 'usage_metadata'):
    tokens = result.usage_metadata
    METRIC_AGENT_TOKENS.labels(model=model_name).inc(
        tokens.get('input_tokens', 0) + tokens.get('output_tokens', 0)
    )
```

**2.3 Wire Prometheus into every agent** — Each agent wraps main entry point:
```python
async def run(self, ...):
    async with AgentMetrics("conflict_detection"):
        return await self._graph.ainvoke(...)
```

### Phase 3: Architecture Consolidation (Days 5-8)

**3.1 Create AgentBase** (`backend/app/agents/base.py`):
- `create_model()` — singleton-per-config pattern
- `setup_checkpointer()` — async, thread-safe, Postgres fallback to MemorySaver
- `extract_tokens()` — from any LLM response
- `validate_state()` — pre/post-condition checks on state schema
- `get_tools()` — shared tool registry with descriptions

**3.2 Convert closures to module-level functions**:
Each sub-agent node moves from inline closure to standalone async function accepting `(state, deps)`:
```python
# Before: closure inside MasterAgent._build_graph()
async def conflict_node(state: AgentState) -> dict:
    ...use self-bound services...

# After: module-level function
async def conflict_node(state: AgentState, *, db, conflict_svc, ...) -> dict:
    ...pure function, services injected...
```

**3.3 Add max iteration guard** to `AgentState`:
```python
class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    iteration: int  # auto-incremented
    max_iterations: int  # default 25
    organization_id: str | None
    user_id: str | None
    errors: list[str]
```

**3.4 Add graph execution timeout**:
```python
try:
    result = await asyncio.wait_for(
        graph.ainvoke(initial_state, config=config),
        timeout=120.0  # 2 minute max per graph execution
    )
except asyncio.TimeoutError:
    METRIC_AGENT_TIMEOUT.labels(agent=name).inc()
    return {"messages": [AIMessage(content="Request timed out. Please try a simpler query.")]}
```

### Phase 4: Streaming & HITL (Days 9-11)

**4.1 Add streaming to all agents** — Each agents gets `astream()` method:
```python
async def stream(self, input_data: dict):
    async for event in self._graph.astream(input_data, stream_mode="updates"):
        node_name = list(event.keys())[0]
        yield {"type": "node_start", "node": node_name}
        if "messages" in event[node_name]:
            for msg in event[node_name]["messages"]:
                if isinstance(msg, AIMessage) and msg.content:
                    yield {"type": "token", "content": msg.content}
```

**4.2 Add SupervisorAgent.stream()** — Stream routing decision + sub-agent streaming:
```python
async def dispatch_stream(self, org_id, user_msg, db):
    route = await self.route(user_msg)
    yield {"type": "route", "category": route.category, "confidence": route.confidence}
    async for chunk in sub_agent.stream(route):
        yield chunk
```

**4.3 Add HITL gates** in MasterAgent for high-severity actions (entity merges, conflict decisions above threshold):
```python
async def _hitl_gate(self, state, action_type, payload):
    if action_type in self._required_approvals:
        decision = interrupt({"type": "approval", "action": action_type, ...})
        if not decision.get("approved"):
            return {"messages": [ToolMessage(content=f"{action_type} was rejected")]}
```

### Phase 5: Testing & Hardening (Days 12-15)

**5.1 Unit tests for all graph nodes** — Each node function tested independently:
- `test_agent_node()` — verify tool invocation, message accumulation
- `test_conflict_node()` — verify conflict creation, HITL routing
- `test_supervisor_route()` — all 5 categories + fallback

**5.2 Integration tests for full graphs**:
- `test_langgraph_assistant_end_to_end()` — tool calling loop
- `test_master_agent_routing()` — each sub-agent reachable
- `test_conflict_detection_hitl()` — interrupt + resume flow

**5.3 Resilience tests**:
- LLM provider failure → graceful degradation
- Rate limiting → exponential backoff
- Timeout → fallback response
- Concurrent WebSocket connections → no race condition

---

## Cost Optimization Strategy

| Technique | Savings | Implementation |
|-----------|---------|----------------|
| **Response caching** | 30-50% on repeated queries | Redis cache keyed by `md5(query + org_id)`, TTL 300s |
| **Cheap model for routing** | 70% cheaper routing | `gpt-4o-mini` for intent classification, `gpt-4o` only for synthesis |
| **Batch LLM calls** | 40% fewer API calls | `extract_parallel` batches chunks, not per-chunk |
| **Token tracking** | Prevents cost explosion | Reject queries exceeding `max_input_tokens` |
| **No rebuild on cache hit** | 100% skip on cached | Return cached graph output for identical (query, org_id) |
| **Context window management** | Prevents 50k+ token prompts | Sliding window: keep last 20 messages, summarize older ones |

---

## Verification Criteria

- [ ] `graph.py:70` import no longer crashes — verify `python -c "from app.agents.graph import MasterAgent"` succeeds
- [ ] No `model.invoke()` calls in async functions — grep for `\.invoke\(` inside `async def` blocks
- [ ] All 3 StateGraph nodes are module-level functions, not closures
- [ ] `AgentState` has `iteration`, `max_iterations`, `organization_id`, `user_id`, `errors` fields
- [ ] Prometheus counters `synapse_agent_invocations_total`, `synapse_agent_duration_seconds`, `synapse_agent_token_usage_total` increment on every agent call
- [ ] Logfire spans wrap every agent entry/exit with duration, tokens, model name
- [ ] All 5 agents (LangGraphAssistant, MasterAgent, ConflictDetection, Consolidation, DecisionExtractor) have `astream()` method
- [ ] SupervisorAgent.stream() streams routing decision + sub-agent tokens
- [ ] Graph execution times out after 120s with graceful error response
- [ ] Tests exist for each graph node (unit) and full graph (integration)
- [ ] Thread-unsafe `_setup_done` replaced with `asyncio.Lock`
- [ ] Model created once per config (singleton) not per node invocation
- [ ] `asyncio.CancelledError` not swallowed in any `except Exception` block
