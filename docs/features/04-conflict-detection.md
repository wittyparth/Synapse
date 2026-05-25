# Feature 04: Conflict Detection

## What This Is

When new documents enter Synapse, the Conflict Detection Agent compares their claims against the existing knowledge graph. If it finds contradictions — "the auth system uses Redis" vs "the auth system uses PostgreSQL" — it creates a conflict record, scores severity, and routes for human review when needed. This is the feature that prevents your company from repeating mistakes it already documented.

Built on: LangGraph StateGraph + PostgreSQL checkpointer + `interrupt()` for HITL.

---

## Agent Graph (LangGraph)

```
┌──────────────────────────────────────────────────────┐
│                  Supervisor Node                       │
│           (Routes: query / conflict / decision)       │
└────────────────────────┬─────────────────────────────┘
                         │  new_document_ingested
                         ▼
              ┌──────────────────────┐
              │   Extract Claims      │
              │  (LLM structured out) │
              └──────────┬───────────┘
                         ▼
              ┌──────────────────────┐
              │  Find Similar Claims  │
              │  (vector search KG)   │
              └──────────┬───────────┘
                         ▼
              ┌──────────────────────┐
              │  Detect Contradictions │
              │  (LLM comparison)     │
              └──────────┬───────────┘
                         ▼
                   contradiction_found?
                    ╱              ╲
                  YES               NO
                  │                  │
                  ▼                  ▼
          ┌──────────────┐      ┌──────┐
          │ Score Severity │      │ END  │
          └──────┬───────┘      └──────┘
                 ▼
          severity >= high?
           ╱          ╲
         YES           NO
          │             │
          ▼             ▼
   ┌────────────┐  ┌──────────────┐
   │ interrupt() │  │ Store Conflict│
   │  HITL       │  │ (low-priority)│
   └──┬────┬────┘  └──────────────┘
      │    │
  approve deny
      │    │
      ▼    ▼
  ┌──────┐ ┌──────────┐
  │Send  │ │Dismiss   │
  │Alert │ │Conflict  │
  └──────┘ └──────────┘
```

---

## State Schema

```python
from typing import TypedDict, Annotated
from langgraph.graph.message import add_messages

class ConflictAgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    # Input
    new_document_id: UUID
    new_document_content: str
    organization_id: UUID
    # Extracted claims
    claims: list[dict]
    # Similar existing claims (from KG search)
    similar_claims: list[dict]
    # Contradictions found
    contradictions: list[dict]
    # Routing
    has_contradictions: bool
    highest_severity: str  # low | medium | high | critical
    requires_approval: bool
    # HITL
    approval_decision: str | None  # approved | denied | modified
    # Output
    conflict_ids: list[UUID]
    alert_sent: bool
```

---

## Node Implementations

### 1. Extract Claims

```python
class ClaimExtractor:
    EXTRACTION_PROMPT = """Extract factual claims from this document. 
A claim is a statement of fact that could be true or false.
For each claim, provide:
- claim: the factual statement
- subject: what it's about (entity, system, process)
- predicate: what is being claimed
- certainty: how confidently stated (definitive / tentative / ambiguous)

Document: {content}
Claims:"""

    async def extract(self, content: str) -> list[dict]:
        response = await self.llm.invoke(
            self.EXTRACTION_PROMPT.format(content=content[:8000]),
            structured_output=ClaimsOutput
        )
        return response.claims
```

### 2. Find Similar Claims (Vector Search)

```python
async def find_similar_claims(self, claims: list[dict], org_id: UUID) -> list[dict]:
    """Vector search for semantically similar existing claims in the KG."""
    similar = []
    for claim in claims:
        embedding = await self.embedding_service.embed(
            f"{claim['subject']}: {claim['predicate']}"
        )
        results = await self.qdrant.search(
            collection_name=f"org_{org_id}_claims",
            query_vector=embedding,
            limit=5,
            score_threshold=0.75
        )
        similar.extend([r.payload for r in results])
    return similar
```

### 3. Detect Contradictions (LLM Comparison)

```python
CONTRADICTION_PROMPT = """Compare these two claims and determine if they contradict each other.

Claim A: {claim_a}
Source A: {source_a} ({date_a})

Claim B: {claim_b}
Source B: {source_b} ({date_b})

Answer:
- CONTRADICTION: they cannot both be true
- PARTIAL: they conflict on some aspects but could both be partially true
- TEMPORAL: claim A may have been true when written, but B reflects a change
- NO_CONFLICT: they are compatible or about different things
- INSUFFICIENT: not enough context to determine

Then provide:
- explanation: why they conflict or don't
- severity: low | medium | high | critical
- resolution_suggestion: how to resolve"""

async def detect_contradiction(self, claim_a: dict, claim_b: dict) -> dict:
    response = await self.llm.invoke(
        CONTRADICTION_PROMPT.format(
            claim_a=f"{claim_a['subject']}: {claim_a['predicate']}",
            source_a=claim_a.get('source_title'),
            date_a=claim_a.get('source_date'),
            claim_b=f"{claim_b['subject']}: {claim_b['predicate']}",
            source_b=claim_b.get('source_title'),
            date_b=claim_b.get('date'),
        ),
        structured_output=ContradictionResult
    )
    return response
```

### 4. Severity Scoring

```python
SEVERITY_RULES = {
    "critical": "Contradicts an active decision OR affects security/compliance",
    "high": "Contradicts a recent document (< 90 days) from a different source",
    "medium": "Contradicts older content OR from same source (self-contradiction)",
    "low": "Semantic ambiguity — could be different contexts or interpretations",
}

def calculate_severity(contradictions: list[dict]) -> str:
    severities = [c["severity"] for c in contradictions]
    if "critical" in severities:
        return "critical"
    if "high" in severities:
        return "high"
    if "medium" in severities:
        return "medium"
    return "low"
```

### 5. Human-in-the-Loop (`interrupt()`)

```python
def conflict_routing_node(state: ConflictAgentState):
    """Route based on severity: high/critical → HITL, else → auto-store."""
    if state["has_contradictions"]:
        if state["highest_severity"] in ("high", "critical"):
            # PAUSE for human approval
            decision = interrupt({
                "type": "conflict_approval",
                "contradictions": state["contradictions"],
                "severity": state["highest_severity"],
                "question": "Approve sending conflict alert and creating conflict records?"
            })
            return Command(update={"approval_decision": "approved" if decision else "denied"}, goto="send_alert")
        else:
            # Low/medium — store silently
            return Command(goto="create_conflict_records")
    return Command(goto=END)
```

---

## Alert Delivery

### Multi-Channel Alerts

```python
class ConflictAlertService:
    async def send_alert(self, conflict: Conflict, org_id: UUID):
        """Send alert via configured channels."""
        # 1. In-app notification
        await self.create_notification(conflict)
        
        # 2. Slack (if configured)
        slack_webhook = await self.get_slack_webhook(org_id)
        if slack_webhook:
            await self.send_slack_alert(slack_webhook, conflict)
        
        # 3. Email (for critical severity)
        if conflict.severity == "critical":
            await self.email_service.send_conflict_alert(conflict)
        
        # 4. Outbound webhook (if org has webhooks configured)
        await self.webhook_dispatcher.dispatch("conflict.detected", {
            "conflict_id": str(conflict.id),
            "title": conflict.title,
            "severity": conflict.severity
        }, org_id)
```

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | /api/v1/conflicts | List conflicts (filter by status, severity) |
| GET | /api/v1/conflicts/{id} | Get conflict with evidence |
| PATCH | /api/v1/conflicts/{id} | Update status, add resolution note |
| POST | /api/v1/conflicts/{id}/resolve | Resolve with type + note |
| GET | /api/v1/conflicts/dashboard | Dashboard stats (by severity, status, trend) |

---

### OpenCode Delegation Notes

- **ultrabrain**: LangGraph graph design (StateGraph + conditional edges + interrupt), ClaimExtractor prompt engineering, ContradictionDetector LLM comparison logic, SeverityScorer
- **quick**: Conflict alert service, Conflict API routes, Conflict repository
- **oracle**: Review contradiction detection prompt for edge cases

---

*Based on research: LangGraph supervisor pattern (docs.langchain.com), interrupt/resume for HITL (langgraph/interrupts), PostgreSQL checkpointer (langgraph/checkpoint-postgres), structured output for claims + contradiction detection.*
