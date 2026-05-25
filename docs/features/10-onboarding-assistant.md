# Feature 10: Onboarding Assistant

## What This Is

When a new employee joins, they ask "How does our auth system work?" Synapse generates a personalized, role-specific learning path by querying the knowledge graph, retrieving relevant documents, and synthesizing a guided walkthrough with citations to every source.

---

## Path Generation Pipeline

```
Role Input (e.g., "backend_engineer")
    │
    ▼
┌─────────────────────────────────────┐
│ 1. Query KG for role-related entities │
│    → "Find all entities tagged [backend]"│
│    → Expand by 1 hop (tech, teams, docs)│
└──────────────┬──────────────────────┘
               ▼
┌─────────────────────────────────────┐
│ 2. Retrieve top documents per entity │
│    → hybrid search per entity name   │
└──────────────┬──────────────────────┘
               ▼
┌─────────────────────────────────────┐
│ 3. Generate path with LLM            │
│    → "Given these entities & docs for │
│       role X, create a learning path"│
└──────────────┬──────────────────────┘
               ▼
     OnboardingPath { steps: [
       {order: 1, title: "Auth Overview",
        doc_ids: [...], explanation: "...", query: "How does auth work?"},
       {order: 2, title: "Deployment Pipeline",
        doc_ids: [...], explanation: "...", query: "..."},
       ...
     ]}
```

## Step Types

Each step in the path is a self-contained learning unit:

```python
class OnboardingStep:
    order: int
    title: str                          # e.g., "Authentication System"
    explanation: str                    # Why this matters for your role
    doc_ids: list[UUID]                 # Documents to read
    query: str                          # Suggested question to ask Synapse
    estimated_minutes: int              # Time to complete
```

## Ask-the-Assistant

At any step, the user can ask a follow-up question:

```
POST /api/v1/onboarding/ask
{
  "path_id": "...",
  "question": "What's the difference between JWT and session auth here?"
}
→ { "answer": "...", "citations": [...] }
```

The answer is scoped to the documents in the learning path + KG entities.

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| POST | /api/v1/onboarding/generate | `{role}` → `{path with steps}` |
| GET | /api/v1/onboarding/paths | List user's paths |
| GET | /api/v1/onboarding/paths/{id} | Get path with progress |
| PATCH | /api/v1/onboarding/paths/{id}/steps/{step_id} | Mark step complete |
| POST | /api/v1/onboarding/ask | Ask question within path context |

---

### OpenCode Delegation Notes
- **ultrabrain**: OnboardingAgent (path generation prompt + entity/doc retrieval), role-to-entity mapping
- **quick**: OnboardingPath CRUD, API routes
