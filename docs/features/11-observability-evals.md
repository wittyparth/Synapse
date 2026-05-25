# Feature 11: Observability & Evals

## Observability Stack

**Template provides:** Logfire (API tracing), LangSmith (agent tracing), Sentry (error tracking), Prometheus (metrics).

### Agent Instrumentation

Every LangGraph agent gets PostgreSQL checkpointing for trace + recovery:
```python
graph = builder.compile(checkpointer=AsyncPostgresSaver(conn=pool))
result = await graph.ainvoke(state, config={"configurable": {"thread_id": thread_id}})
```

### Key Metrics & Alert Thresholds

| Metric | Threshold | Action |
|--------|-----------|--------|
| Query latency p95 | > 2000ms | Check retrieval/db load |
| Agent success rate | < 95% | Debug agent failures |
| Connector sync success | < 90% | Check OAuth tokens/API |
| Hallucination rate | > 5% | Tune retrieval/rerank |
| Token cost per day | > 2x baseline | Audit inefficient queries |

---

## Evaluation Framework

### Metrics (RAGAS-based)

| Metric | Threshold | What |
|--------|-----------|------|
| Faithfulness | >= 0.90 | Answer grounded in context |
| Answer Relevancy | >= 0.85 | Answer addresses question |
| Context Precision | >= 0.80 | Top chunks are relevant |
| Context Recall | >= 0.85 | All needed info retrieved |

### Dataset Strategy

- **Golden**: 50 questions by domain experts (40% factoid, 30% synthesis, 20% multi-hop, 10% adversarial). Used for release gates.
- **Synthetic**: 500 LLM-generated questions from actual docs. Used for regression.
- **Production**: 5% of live queries sampled weekly for drift detection.

### Per-Agent Evals

| Agent | Key Metrics |
|-------|-------------|
| Query Agent | faithfulness, MRR, answer_relevancy |
| Conflict Agent | precision, recall of contradiction detection |
| Consolidation Agent | entity extraction accuracy, relationship accuracy |
| Decision Extractor | field-level precision/recall |

### CI/CD Eval Gate

```yaml
# .github/workflows/eval-gate.yml
name: Eval Gate
on: [pull_request]
jobs:
  eval:
    steps:
      - run: cd backend && pytest tests/evals/ -v --tb=short
      - if: failure()
        run: echo "Eval thresholds not met" && exit 1
```

Block merge when any eval metric falls below threshold.

---

**OpenCode:** `ultrabrain` for eval framework design + golden dataset creation, `quick` for Prometheus metrics + Grafana dashboards + CI/CD workflow.
