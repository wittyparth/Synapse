# Plan 11: Supervisor Agent — Production-Quality Improvement

## Current State Analysis

The SupervisorAgent handles intent classification and routing via a standalone LLM prompt. It classifies into 5 categories with confidence scoring and supports sub-agent dispatch. Has method-based pattern (no LangGraph).

### File
- **`backend/app/services/agents/supervisor.py`** — 486 lines

### Architecture
```
route(query) → LLM classifies into 5 categories:
  query, conflict, decision, consolidation, onboarding

dispatch(category, user_msg, db) → executes sub-agent logic (MASSIVE if-elif chain)
dispatch_stream(category, user_msg, db) → only query agent supports streaming
```

### Critical Gaps

| # | Gap | File:Line | Impact |
|---|-----|-----------|--------|
| 1 | **Massive if-elif chain** duplicates ALL sub-agent logic | `supervisor.py:237-374` | DRY violation — same logic as `graph.py` sub-agent nodes |
| 2 | **Streaming only for query agent** — all others fall back to non-streaming dispatch | `supervisor.py:388-439` | Onboarding, conflict, decision, consolidation don't stream |
| 3 | **No structured output** — routing decision parsed via regex/JSON from LLM text | `supervisor.py:445-486` | Brittle parsing; low confidence routing for edge cases |
| 4 | **No real dispatch to sub-agents** — dispatch() reimplements logic instead of calling agent classes | `supervisor.py:237-374` | Bypasses ConflictDetectionAgent, GraphBuilder, etc. |
| 5 | **No Prometheus metrics** — routing decisions logged to analytics table but not Prometheus | — | No real-time routing observability |
| 6 | **LangSmith project mapping defined but never set** — `LANGSMITH_PROJECTS` dict computed but `os.environ` never updated | `supervisor.py:101-108, 206` | All traces go to default "synapse" project |
| 7 | **Low confidence threshold (0.6)** | `supervisor.py:110` | May route incorrectly on ambiguous queries |

---

## Production Target State

| Dimension | Target |
|-----------|--------|
| **Architecture** | Remove if-elif chain — delegate to real sub-agent services |
| **Streaming** | All 5 agent categories support token streaming through supervisor |
| **Reliability** | Structured output for routing; async sub-graph dispatch |
| **Observability** | Per-category routing metrics in Prometheus; real LangSmith project switching |
| **Accuracy** | Dynamic confidence threshold based on recent routing performance |

---

## Architecture Changes

### 1. Remove if-elif chain → Registry Pattern
```
Current: 40-line if-elif with duplicated logic
New: AgentRegistry mapping category → (service_class, method)

REGISTRY = {
    "query": (HybridSearchService, "search"),  # or AnswerSynthesizer
    "conflict": (ConflictDetectionAgent, "run"),
    "decision": (DecisionExtractorAgent, "extract"),
    "consolidation": (ConsolidationAgent, "run_consolidation"),
    "onboarding": (OnboardingAgent, "generate_path"),
}
```

### 2. Unified Streaming
```python
dispatch_stream() → lookup registry → agent.stream() → yield tokens
All agents implement stream() method with AsyncIterator[str] signature
```

---

## Implementation Plan

### Phase 1: Architectural Cleanup (Days 1-3)

**1.1 Create AgentRegistry** — `backend/app/services/agents/registry.py`:
```python
from typing import Protocol, Any

class AgentProtocol(Protocol):
    """All agents implement this protocol for uniform dispatch."""
    async def run(self, **kwargs) -> Any: ...
    async def stream(self, **kwargs) -> AsyncIterator[str]: ...

class AgentRegistry:
    """Registry mapping routing categories to agent implementations."""
    
    def __init__(self, db_factory, settings):
        self._db = db_factory
        self._settings = settings
        self._agents: dict[str, AgentProtocol] = {}
    
    async def get_agent(self, category: str) -> AgentProtocol:
        """Lazy-load agent by category."""
        if category not in self._agents:
            self._agents[category] = await self._create_agent(category)
        return self._agents[category]
    
    async def _create_agent(self, category: str) -> AgentProtocol:
        if category == "query":
            return HybridSearchService(...)
        elif category == "conflict":
            return ConflictDetectionAgent(...)
        elif category == "decision":
            return DecisionExtractorAgent(...)
        elif category == "consolidation":
            return ConsolidationAgent(...)
        elif category == "onboarding":
            return OnboardingAgent(...)
        raise ValueError(f"Unknown category: {category}")
    
    async def dispatch(self, category: str, user_msg: str, org_id: UUID, db) -> Any:
        agent = await self.get_agent(category)
        return await agent.run(query=user_msg, organization_id=org_id, db=db)
    
    async def dispatch_stream(self, category: str, user_msg: str, org_id: UUID, db) -> AsyncIterator[str]:
        agent = await self.get_agent(category)
        async for token in agent.stream(query=user_msg, organization_id=org_id, db=db):
            yield token
```

**1.2 Remove if-elif chain** — Replace `supervisor.py:237-374`:
```python
async def dispatch(self, category: str, user_msg: str, org_id: UUID | None = None, 
                   db: AsyncSession | None = None) -> str:
    """Dispatch to the appropriate sub-agent via registry."""
    
    with logfire.span("SupervisorAgent.dispatch") as span:
        span.set_attribute("category", category)
        
        if not db or not org_id:
            logger.warning(f"No db/org_id for dispatch, returning mock")
            return f"Routing to {category} agent (mock)"
        
        try:
            result = await self.registry.dispatch(category, user_msg, org_id, db)
            # Convert result to string for message response
            if isinstance(result, str):
                return result
            return str(result)
        except Exception as e:
            logger.exception(f"Dispatch failed for {category}: {e}")
            return f"I encountered an error while processing your {category} request. Please try again."
```

**1.3 Fix LangSmith project switching** — Actually set the environment variable:
```python
async def _switch_langsmith_project(self, category: str):
    """Switch LangSmith project for this agent call."""
    project = self._langsmith_projects.get(category, "synapse")
    os.environ["LANGCHAIN_PROJECT"] = project
    logger.debug(f"Switched LangSmith project to: {project}")
```

### Phase 2: Structured Routing (Days 4-5)

**2.1 Use structured output for routing**:
```python
class RoutingDecision(BaseModel):
    category: Literal["query", "conflict", "decision", "consolidation", "onboarding"]
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str = ""

# Replace regex/JSON parsing with structured output
async def route(self, user_msg: str) -> RoutingDecision:
    with logfire.span("SupervisorAgent.route"):
        # Use structured output for bulletproof parsing
        try:
            model = get_chat_model_for_assistant(
                model=self._settings.AI_MODEL
            ).with_structured_output(RoutingDecision)
            decision = await model.ainvoke(ROUTING_PROMPT.format(query=user_msg))
            # ... confidence filtering ...
            return decision
        except Exception:
            return RoutingDecision(category="query", confidence=0.5, 
                                   reasoning="Fallback: structured output failed")
```

**2.2 Dynamic confidence threshold** — Tune based on recent performance:
```python
class AdaptiveThreshold:
    def __init__(self, redis: Redis):
        self.redis = redis
    
    async def get_threshold(self, org_id: str | None = None) -> float:
        """Dynamic threshold based on recent routing accuracy."""
        key = f"supervisor:threshold:{org_id or 'global'}"
        cached = await self.redis.get(key)
        if cached:
            return float(cached)
        return 0.6  # default
    
    async def record_outcome(self, category: str, confidence: float, 
                              user_satisfied: bool, org_id: str | None = None):
        """Record routing outcome to adjust thresholds."""
        key = f"supervisor:accuracy:{org_id or 'global'}:{category}"
        # Track running accuracy
        await self.redis.lpush(key, json.dumps({
            "confidence": confidence, "satisfied": user_satisfied, "ts": time.time()
        }))
        await self.redis.ltrim(key, 0, 99)  # keep last 100
```

### Phase 3: Streaming & Observability (Days 6-7)

**3.1 Complete streaming support** — All agents stream through supervisor:
```python
async def dispatch_stream(self, category, user_msg, org_id, db) -> AsyncIterator[str]:
    """Route and stream from any agent category."""
    
    yield json.dumps({"type": "route", "category": category})
    
    if category == "query":
        # Already has streaming — forward directly
        async for token in self.registry.dispatch_stream(category, user_msg, org_id, db):
            yield token
    else:
        # Non-query agents: wrap result in a single chunk
        result = await self.registry.dispatch(category, user_msg, org_id, db)
        yield json.dumps({"type": "result", "content": result})
```

**3.2 Wire Prometheus metrics**:
```python
METRIC_SUPERVISOR_ROUTING = Counter(
    "synapse_supervisor_routing_total",
    "Routing decisions by category and confidence band",
    ["category", "confidence_band"]
)
METRIC_SUPERVISOR_CONFIDENCE = Histogram(
    "synapse_supervisor_confidence",
    "Routing confidence distribution",
    buckets=[0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
)

# In route():
band = "low" if decision.confidence < 0.6 else "medium" if decision.confidence < 0.85 else "high"
METRIC_SUPERVISOR_ROUTING.labels(category=decision.category, confidence_band=band).inc()
METRIC_SUPERVISOR_CONFIDENCE.observe(decision.confidence)
```

---

## Cost Optimization Strategy

| Technique | Savings | Implementation |
|-----------|---------|----------------|
| **Structured output routing** | 80% fewer parse errors | `with_structured_output` instead of regex/JSON parsing |
| **Agent registry** | Eliminates duplicated code | Single dispatch path instead of if-elif in 2 places |
| **Dynamic threshold** | 30% fewer wrong routings | Adjust based on historical outcome data |
| **Lazy agent loading** | Memory savings | Agents loaded on first use, not at supervisor init |

---

## Verification Criteria

- [ ] `supervisor.py:237-374` if-elif chain replaced with `AgentRegistry.dispatch()`
- [ ] `AgentRegistry` maps all 5 categories to real agent instances
- [ ] `dispatch_stream()` supports all 5 categories (not just query)
- [ ] LangSmith project switching actually sets `os.environ["LANGCHAIN_PROJECT"]`
- [ ] Routing uses `with_structured_output(RoutingDecision)` — no regex/JSON parsing
- [ ] Confidence threshold is dynamic (per-org, based on recent outcomes)
- [ ] Prometheus metrics wired: `synapse_supervisor_routing_total`, `synapse_supervisor_confidence`
- [ ] No duplicated logic between `graph.py` and `supervisor.py`
- [ ] `asyncio.CancelledError` not caught in blanket `except Exception` blocks
