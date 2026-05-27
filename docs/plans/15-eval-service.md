# Plan 15: Eval Service — Production-Quality Improvement

## Current State Analysis

The EvalService is a production-grade RAGAS evaluation harness with 4 metrics (faithfulness, answer_relevancy, context_precision, context_recall), regression detection, and DB persistence. Already the most metrics-wired service.

### Files
| File | Lines | Role |
|------|-------|------|
| `backend/app/services/eval_service.py` | 988 | Eval harness — run_evaluation, build_live_answer_fn, RAGAS integration |
| `backend/app/services/eval_data/__init__.py` | 359+ | Extended V2 golden dataset (100 questions) |
| `backend/app/db/models/evaluation.py` | 85 | EvaluationRun + EvaluationResult |
| `backend/app/core/metrics.py` | (relevant) | eval_run_counter, eval_metric_gauge — ALREADY WIRED |

### Critical Gaps

| # | Gap | File:Line | Impact |
|---|-----|-----------|--------|
| 1 | **No RAGAS async support** — RAGAS scoring calls are synchronous in async context | — | Blocks event loop during evaluation |
| 2 | **Only 4 metrics** — missing context_entities_recall, answer_correctness, faithfulness_with_citation | — | Incomplete eval picture |
| 3 | **No online evaluation** — eval only runs on manual trigger or CLI | — | No continuous quality monitoring |
| 4 | **No A/B testing** — can't compare two RAG configurations side-by-side | — | Hard to measure improvement |
| 5 | **No cost tracking** per evaluation run | — | No visibility into eval costs |
| 6 | **Golden dataset is static Python code** — can't add/edit without code deploy | — | Hard to maintain |
| 7 | **No user feedback integration** — eval doesn't incorporate user satisfaction signals | — | Eval metrics may not match user perception |

---

## Production Target State

| Dimension | Target |
|-----------|--------|
| **Coverage** | 7+ RAGAS metrics; online eval pipeline |
| **Continuous** | Eval runs after every ingestion; regression alerts via webhook |
| **Accuracy** | User feedback ground truth incorporated into eval datasets |
| **Efficiency** | Async-aware RAGAS scoring; DB-backed golden dataset |
| **Comparison** | A/B testing framework for config changes |

---

## Implementation Plan

### Phase 1: Expanded Eval Coverage (Days 1-2)

**1.1 Add 3 more metrics**:
```python
class EvalMetrics:
    FAITHFULNESS = "faithfulness"
    ANSWER_RELEVANCY = "answer_relevancy"
    CONTEXT_PRECISION = "context_precision"
    CONTEXT_RECALL = "context_recall"
    CONTEXT_ENTITIES_RECALL = "context_entities_recall"  # NEW
    ANSWER_CORRECTNESS = "answer_correctness"             # NEW
    FAITHFULNESS_WITH_CITATION = "faithfulness_with_citation"  # NEW

# In run_evaluation():
class EvaluationConfig(BaseModel):
    metrics: list[str] = field(default_factory=lambda: [
        "faithfulness", "answer_relevancy", "context_precision", 
        "context_recall", "context_entities_recall"
    ])
```

**1.2 Make RAGAS calls async** — Wrap sync calls in thread pool:
```python
class RagasScorer:
    def __init__(self):
        self._executor = ThreadPoolExecutor(max_workers=2)
    
    async def score(self, metric: str, question: str, answer: str, contexts: list[str]) -> float:
        """Run RAGAS scoring in thread pool to avoid blocking event loop."""
        
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(
            self._executor,
            self._score_sync,
            metric, question, answer, contexts
        )
        return result
    
    def _score_sync(self, metric, question, answer, contexts):
        # The actual sync RAGAS call
        if metric == "faithfulness":
            return ragas.metrics.faithfulness.score(...)
        # ... etc.
```

### Phase 2: Online Evaluation Pipeline (Days 3-5)

**2.1 Add online eval trigger** — Run after every ingestion:
```python
# In Celery task or post-ingestion hook:
class OnlineEvaluator:
    async def evaluate_after_ingestion(self, org_id: UUID, doc_id: UUID):
        """Run targeted eval on queries related to ingested document."""
        
        # Sample a subset of eval questions relevant to this document's content
        relevant_questions = await self._find_relevant_questions(doc_id)
        
        if not relevant_questions:
            return  # Skip if no relevant eval questions
        
        # Run evaluation
        results = await self.eval_service.run_evaluation(
            org_id=org_id,
            dataset=relevant_questions,
            eval_type="online",
            ...
        )
        
        # Alert if regression detected
        if results.regressions:
            await self._send_regression_alert(org_id, results.regressions)
```

**2.2 Add regression alerting via webhook**:
```python
class RegressionDetector:
    def __init__(self):
        self.REGRESSION_DELTA = -0.05  # Already defined in eval_service.py:45
    
    def check_regression(self, current: dict, previous: dict) -> list[dict]:
        regressions = []
        for metric, value in current.items():
            prev_value = previous.get(metric)
            if prev_value is not None:
                delta = value - prev_value
                if delta < self.REGRESSION_DELTA:
                    regressions.append({
                        "metric": metric,
                        "previous": prev_value,
                        "current": value,
                        "delta": delta
                    })
                    
                    METRIC_EVAL_REGRESSION.labels(metric=metric).inc()
        
        return regressions
    
    async def send_alert(self, regressions: list[dict], org_id: UUID, db):
        """Send regression alert via webhook."""
        if not regressions:
            return
        
        alert_payload = {
            "type": "eval.regression",
            "organization_id": str(org_id),
            "regressions": regressions,
            "timestamp": datetime.now(UTC).isoformat()
        }
        
        await webhook_dispatcher.dispatch(
            WebhookEventType.EVAL_REGRESSION,
            alert_payload,
            org_id
        )
```

### Phase 3: A/B Testing & User Feedback (Days 6-8)

**3.1 Add A/B testing framework**:
```python
class ABTestConfig(BaseModel):
    name: str
    description: str
    control_config: dict  # e.g., {"embedding_model": "text-embedding-3-small", "reranker": "bge"}
    variant_config: dict  # e.g., {"embedding_model": "text-embedding-3-large", "reranker": "cohere"}
    dataset: list[EvalQuestion]
    sample_ratio: float = 0.5  # 50/50 split
    min_queries: int = 100     # Min sample size before reporting

class ABTestRunner:
    async def run_test(self, test: ABTestConfig, org_id: UUID) -> ABTestResult:
        # Build two pipeline configurations
        control_pipeline = self._build_pipeline(test.control_config)
        variant_pipeline = self._build_pipeline(test.variant_config)
        
        # Route queries based on sample_ratio
        control_results = []
        variant_results = []
        
        for question in test.dataset:
            # Simulate both
            control_answer = await control_pipeline.answer(question)
            variant_answer = await variant_pipeline.answer(question)
            
            # Evaluate both
            control_score = await self._evaluate(question, control_answer)
            variant_score = await self._evaluate(question, variant_answer)
            
            control_results.append(control_score)
            variant_results.append(variant_score)
        
        return ABTestResult(
            test_name=test.name,
            control=aggregate(control_results),
            variant=aggregate(variant_results),
            improvement_pct=(avg(variant_results) - avg(control_results)) / avg(control_results) * 100,
            winner="variant" if avg(variant_results) > avg(control_results) else "control"
        )
```

**3.2 Add user feedback integration**:
```python
class UserFeedbackEval:
    """Incorporate user satisfaction signals into eval metrics."""
    
    async def record_feedback(self, query_id: UUID, user_id: UUID, 
                               rating: int, comment: str = ""):
        """Record user feedback on a search/agent response."""
        
        await eval_feedback_repo.create(EvalFeedback(
            query_id=query_id,
            user_id=user_id,
            rating=rating,  # 1-5 star
            comment=comment,
            created_at=datetime.now(UTC)
        ))
        
        # If low rating, flag for manual review
        if rating <= 2:
            METRIC_EVAL_USER_DISSATISFACTION.inc()
            await self._flag_for_review(query_id, rating, comment)
```

### Phase 4: Maintainability & Cost (Days 9-10)

**4.1 Move golden dataset to DB**:
```python
# Create EvalQuestion model
class EvalQuestion(Base):
    __tablename__ = "eval_questions"
    
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    organization_id: UUID = Field(foreign_key="organizations.id")
    question: str
    ground_truth: str
    contexts: list[dict] = Field(sa_column=Column(JSON))
    category: str  # factoid, synthesis, multi_hop, adversarial
    source_files: list[str] = Field(sa_column=Column(JSON))
    active: bool = True
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

# Admin API to add/edit questions
@router.post("/eval/questions")
async def create_eval_question(question: EvalQuestionCreate, ...):
    ...

# In eval_service.py — load from DB instead of Python dicts
async def _load_dataset(self, category: str | None = None) -> list[EvalQuestion]:
    stmt = select(EvalQuestion).where(EvalQuestion.active == True)
    if category:
        stmt = stmt.where(EvalQuestion.category == category)
    result = await db.execute(stmt)
    return result.scalars().all()
```

**4.2 Add eval cost tracking**:
```python
async def _track_eval_cost(self, run_id: UUID, metrics_computed: list[str], 
                            questions_evaluated: int, duration_seconds: float):
    """Track and store eval run costs."""
    
    # Estimate: RAGAS uses LLM internally for some metrics
    # faithfulness: ~1 LLM call per question
    # answer_relevancy: ~1 LLM call per question
    llm_calls_estimate = len([m for m in metrics_computed 
                              if m in ("faithfulness", "answer_relevancy")]) * questions_evaluated
    
    # Store cost estimate
    await eval_cost_repo.create(EvalCost(
        run_id=run_id,
        llm_calls_estimate=llm_calls_estimate,
        duration_seconds=duration_seconds,
        estimated_cost_usd=llm_calls_estimate * 0.002  # ~$0.002 per LLM call
    ))
```

---

## Cost Optimization Strategy

| Technique | Savings | Implementation |
|-----------|---------|----------------|
| **Thread pool for RAGAS** | Prevents event loop blocking | `run_in_executor` for sync RAGAS calls |
| **Online eval only for changed docs** | 90% fewer runs | Only eval after ingestion, not full re-eval |
| **DB-backed golden dataset** | No code deploy for new questions | Admin API for question management |
| **Selective metrics** | 50% cheaper eval per question | Run only 3 metrics by default (faithfulness, answer_relevancy, context_precision) |

---

## Verification Criteria

- [ ] RAGAS calls wrapped in `run_in_executor` — no event loop blocking
- [ ] 3 new metrics added: `context_entities_recall`, `answer_correctness`, `faithfulness_with_citation`
- [ ] Online eval triggers after ingestion with regression alerting
- [ ] A/B testing framework supports side-by-side config comparison
- [ ] User feedback (rating 1-5) integrated into eval pipeline
- [ ] Golden questions stored in DB with admin API (not static Python code)
- [ ] Cost tracking per eval run (estimated LLM calls + duration)
- [ ] Regression alerts sent via webhook when delta < -0.05
- [ ] Prometheus `eval_run_counter` and `eval_metric_gauge` continue to work (already wired)
- [ ] `eval_regression_total` counter added for regression events
- [ ] `asyncio.CancelledError` not caught in blanket `except Exception` blocks
