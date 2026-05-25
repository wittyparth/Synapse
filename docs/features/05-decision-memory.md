# Feature 05: Decision Memory

## What This Is

Decision Memory captures organizational decisions — manually logged or automatically extracted from meeting notes, Slack threads, and PR discussions — into a structured, queryable format. Teams can search "Has anyone decided on this before?" and get the full context: what options were considered, who made the decision, what the rationale was, and what the outcome was.

---

## Architecture

```
Manual Entry → POST /api/v1/decisions → Decision + Options + Stakeholders
                                              │
Auto-Extraction:                              │
  Document/Slack/Meeting → DecisionExtractorAgent → pydantic validation → store
                                              │
Retrieval:                                    │
  Query → search_decisions(hybrid+graph) → Decision with full context
```

---

## Decision Schema

See `ARCHITECTURE.md` Part 1.2.4 for full DDL. Key fields:

| Field | Purpose |
|-------|---------|
| title | Short descriptive title |
| context | What situation led to this decision |
| decision_type | architectural, process, strategy, technical, hiring, budget |
| status | active, superseded, deprecated, implemented |
| decided_by | User or entity reference |
| stakeholders | People/teams involved |
| decided_at | When the decision was made |
| options (related table) | Alternatives considered (title, pros, cons, is_chosen, rank) |
| outcomes (related table) | What happened after (rating, summary, evidence) |

---

## Decision Extraction Agent

Auto-extracts decisions from unstructured text (meeting transcripts, Slack threads, PR descriptions):

```python
DECISION_EXTRACTION_PROMPT = """Extract any decisions from this text. A decision is a commitment to a course of action.

For each decision, identify:
1. What was decided (the action)
2. Why it was decided (rationale, if mentioned)
3. What alternatives were considered
4. Who made the decision (if mentioned)
5. Any constraints or conditions

Text: {content}
Decisions:"""

class DecisionExtractorAgent:
    async def extract(self, content: str, source_doc_id: UUID) -> list[dict]:
        response = await self.llm.invoke(
            DECISION_EXTRACTION_PROMPT.format(content=content[:6000]),
            structured_output=DecisionExtractionOutput
        )
        for decision in response.decisions:
            decision["source_document_ids"] = [str(source_doc_id)]
            decision["extraction_confidence"] = 0.85  # auto-extracted
        return response.decisions
```

## Search Patterns

**"Has anyone decided about X before?"**
```sql
SELECT d.*, do.title AS chosen_option
FROM decisions d
LEFT JOIN decision_options do ON do.decision_id = d.id AND do.is_chosen = TRUE
WHERE d.organization_id = $org_id
  AND (d.title ILIKE '%X%' OR d.description ILIKE '%X%')
  AND d.status != 'deprecated'
ORDER BY d.decided_at DESC;
```

**"What decisions did person Y make?"**
```sql
SELECT d.* FROM decisions d
JOIN graph_entities e ON e.id = d.decided_by_entity_id
WHERE e.organization_id = $org_id AND e.normalized_name = $person;
```

**Decision Timeline**
```sql
SELECT d.title, d.decision_type, d.decided_at, 
       string_agg(do.title, ', ') FILTER (WHERE do.is_chosen) AS chosen
FROM decisions d
LEFT JOIN decision_options do ON do.decision_id = d.id
WHERE d.organization_id = $org_id
  AND d.decided_at BETWEEN $from AND $to
GROUP BY d.id ORDER BY d.decided_at;
```

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| POST | /api/v1/decisions | Create decision (manual) |
| GET | /api/v1/decisions | List decisions (filter by type, tag, status) |
| GET | /api/v1/decisions/{id} | Full decision with options, outcomes, entities |
| PATCH | /api/v1/decisions/{id} | Update status/metadata |
| POST | /api/v1/decisions/{id}/outcomes | Log outcome |
| GET | /api/v1/decisions/search?q=&entity_id=&from=&to= | Search decisions |
| GET | /api/v1/decisions/timeline?from=&to= | Chronological decision timeline |

---

## Integration with Conflict Detection

When a new decision is logged, the Conflict Agent checks if it contradicts any existing active decisions:
- Match: decision subject entities → KG traversal → related decisions
- Compare: LLM comparison of new vs existing decision claims
- Alert: if new decision reverses or contradicts an active one

---

### OpenCode Delegation Notes
- **quick**: Decision model + schema + repository + API routes
- **ultrabrain**: DecisionExtractorAgent prompt + structured output design
- **unspecified-high**: DecisionService CRUD + search + timeline logic
