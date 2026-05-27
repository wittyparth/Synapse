"""Evaluation Service — production-grade RAGAS eval harness with DB persistence,
live query pipeline wiring, regression detection, and CI/CD integration.

Architecture:
  EvalService.run_evaluation()
    ├── call answer_fn(question) → {answer, contexts, latency_ms, token_count?}
    ├── compute RAGAS metrics (or heuristic fallback)
    ├── persist EvaluationRun + per-question EvaluationResults to DB
    ├── detect regressions vs previous run
    └── return EvalReport

  build_live_answer_fn(hybrid_search, llm, org_id)
    └── wraps HybridSearchService + AnswerSynthesizer into an async callable
        that matches the answer_fn protocol — used for real eval runs.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

import logfire

from app.core.metrics import eval_metric_gauge, eval_run_counter

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Metric thresholds — define the CI/CD pass/fail gate
# ---------------------------------------------------------------------------

THRESHOLDS: dict[str, float] = {
    "faithfulness": 0.90,
    "answer_relevancy": 0.85,
    "context_precision": 0.80,
    "context_recall": 0.85,
}

# Minimum delta (negative) allowed before flagging a regression
REGRESSION_DELTA: float = -0.05

EvalEntry = dict[str, Any]


# ---------------------------------------------------------------------------
# Live answer_fn builder — wires the real query pipeline
# ---------------------------------------------------------------------------


def build_live_answer_fn(
    hybrid_search: Any,
    llm: Any,
    org_id: UUID,
    *,
    top_k: int = 6,
) -> Any:
    """Build an async callable that wraps the live Synapse query pipeline.

    The returned function matches the protocol:
        async def answer_fn(question: str) -> dict:
            return {
                "answer": str,
                "contexts": list[str],  # raw text of each retrieved doc chunk
                "latency_ms": int,
                "token_count": int | None,
            }

    Args:
        hybrid_search: HybridSearchService instance.
        llm: LLMClient instance (must implement .invoke()).
        org_id: Organisation scope for retrieval.
        top_k: Number of documents to retrieve per question.
    """
    from app.services.query_reasoning import AnswerSynthesizer

    synthesizer = AnswerSynthesizer(llm)

    async def _answer_fn(question: str) -> dict[str, Any]:
        start = time.monotonic()
        docs = await hybrid_search.search(question, org_id, top_k=top_k)
        result = await synthesizer.synthesize(question, docs)
        latency_ms = int((time.monotonic() - start) * 1000)

        contexts = []
        for doc in docs:
            content = getattr(doc, "content", None) or getattr(doc, "text", None) or ""
            if content:
                contexts.append(str(content))

        return {
            "answer": result.get("answer", ""),
            "contexts": contexts,
            "latency_ms": latency_ms,
            "token_count": None,  # extended by LLM client if it exposes usage
        }

    return _answer_fn


# ---------------------------------------------------------------------------
# Per-question RAGAS scorer
# ---------------------------------------------------------------------------


async def _compute_ragas_scores(
    questions: list[str],
    answers: list[str],
    contexts: list[list[str]],
    ground_truths: list[list[str]] | None = None,
) -> dict[str, float]:
    """Compute RAGAS metrics. Falls back to heuristics if RAGAS is not installed."""
    try:
        from datasets import Dataset
        from ragas import evaluate
        from ragas.metrics import (
            answer_relevancy,
            context_precision,
            context_recall,
            faithfulness,
        )

        data: dict[str, Any] = {
            "question": questions,
            "answer": answers,
            "contexts": contexts,
        }
        if ground_truths and any(ground_truths):
            # RAGAS expects list[str] per sample
            data["ground_truth"] = [" ".join(gt) if gt else "" for gt in ground_truths]

        dataset = Dataset.from_dict(data)
        metrics_to_run = [faithfulness, answer_relevancy, context_precision]
        if ground_truths and any(ground_truths):
            metrics_to_run.append(context_recall)

        result = evaluate(dataset, metrics=metrics_to_run)
        return {k: round(float(v), 4) for k, v in result.items() if v is not None}

    except ImportError:
        logger.warning("ragas/datasets not installed — using heuristic scorer")
        return _heuristic_score(questions, answers, contexts, ground_truths)
    except Exception as exc:
        logger.error("RAGAS evaluation failed: %s", exc, exc_info=True)
        return _heuristic_score(questions, answers, contexts, ground_truths)


def _heuristic_score(
    questions: list[str],
    answers: list[str],
    contexts: list[list[str]],
    ground_truths: list[list[str]] | None = None,
) -> dict[str, float]:
    """Bag-of-words heuristic fallback when RAGAS is unavailable."""
    n = max(len(answers), 1)
    faith = rel = prec = rec = 0.0
    for i, answer in enumerate(answers):
        ctx = " ".join(contexts[i]) if contexts[i] else ""
        gt = " ".join(ground_truths[i]) if ground_truths and ground_truths[i] else ""
        q = questions[i] if i < len(questions) else ""

        if ctx and answer:
            a_words = set(answer.lower().split())
            c_words = set(ctx.lower().split())
            faith += len(a_words & c_words) / max(len(a_words), 1)

        if q and answer:
            q_words = set(q.lower().split())
            a_words = set(answer.lower().split())
            rel += len(q_words & a_words) / max(len(q_words), 1)

        if ctx and gt:
            g_words = set(gt.lower().split())
            c_words = set(ctx.lower().split())
            overlap = len(g_words & c_words)
            prec += overlap / max(len(c_words), 1)
            rec += overlap / max(len(g_words), 1)

    return {
        "faithfulness": round(faith / n, 4),
        "answer_relevancy": round(rel / n, 4),
        "context_precision": round(prec / n, 4),
        "context_recall": round(rec / n, 4),
    }


# ---------------------------------------------------------------------------
# Per-question scorer
# ---------------------------------------------------------------------------


def _score_single_question(
    question: str,
    answer: str,
    contexts: list[str],
    ground_truth: str,
) -> dict[str, float]:
    """Produce heuristic per-question scores (used for individual result rows)."""
    scores = _heuristic_score(
        [question],
        [answer],
        [contexts],
        [[ground_truth]] if ground_truth else None,
    )
    return scores


# ---------------------------------------------------------------------------
# Regression detector
# ---------------------------------------------------------------------------


def _detect_regressions(
    current_metrics: dict[str, float],
    previous_metrics: dict[str, float],
    *,
    delta_threshold: float = REGRESSION_DELTA,
) -> list[dict[str, Any]]:
    """Compare current vs previous run metrics and flag regressions."""
    regressions = []
    for metric, current_val in current_metrics.items():
        prev_val = previous_metrics.get(metric)
        if prev_val is None:
            continue
        delta = current_val - prev_val
        if delta < delta_threshold:
            regressions.append(
                {
                    "metric": metric,
                    "current": current_val,
                    "previous": prev_val,
                    "delta": round(delta, 4),
                    "threshold": delta_threshold,
                }
            )
    return regressions


# ---------------------------------------------------------------------------
# EvalReport dataclass
# ---------------------------------------------------------------------------


@dataclass
class EvalReport:
    """Full result returned by EvalService.run_evaluation()."""

    run_id: str
    dataset: str
    dataset_size: int
    metrics: dict[str, float]
    thresholds: dict[str, float]
    passed: bool
    regressions: list[dict[str, Any]]
    per_question: list[dict[str, Any]]
    category_breakdown: dict[str, dict[str, Any]]
    organization_id: str | None
    triggered_by: str
    commit_hash: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "dataset": self.dataset,
            "dataset_size": self.dataset_size,
            "metrics": self.metrics,
            "thresholds": self.thresholds,
            "passed": self.passed,
            "regressions": self.regressions,
            "per_question": self.per_question,
            "category_breakdown": self.category_breakdown,
            "organization_id": self.organization_id,
            "triggered_by": self.triggered_by,
            "commit_hash": self.commit_hash,
        }

    def __getitem__(self, key: Any) -> Any:
        if not isinstance(key, str):
            raise KeyError(key)
        if hasattr(self, key):
            return getattr(self, key)
        raise KeyError(key)

    def __contains__(self, key: Any) -> bool:
        if not isinstance(key, str):
            return False
        return hasattr(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)

    def failed_metrics(self) -> list[str]:
        return [
            m for m, threshold in self.thresholds.items()
            if self.metrics.get(m, 0.0) < threshold
        ]

    def summary_line(self) -> str:
        parts = [f"{m}={v:.3f}" for m, v in sorted(self.metrics.items())]
        status = "PASS ✓" if self.passed else "FAIL ✗"
        return f"[{status}] {' | '.join(parts)}"


# ---------------------------------------------------------------------------
# Golden Dataset — 50 curated questions (40% factoid, 30% synthesis,
# 20% multi-hop, 10% adversarial)
# ---------------------------------------------------------------------------

GOLDEN_DATASET: list[EvalEntry] = [
    # Factoid (20 questions — 40%)
    {
        "question": "What is the primary purpose of Synapse?",
        "ground_truth": "Organizational memory and decision intelligence platform that ingests company tools into a unified knowledge graph.",
        "contexts": [],
        "category": "factoid",
    },
    {
        "question": "Which vector database does Synapse use for RAG?",
        "ground_truth": "Qdrant",
        "contexts": [],
        "category": "factoid",
    },
    {
        "question": "What embedding model is configured by default?",
        "ground_truth": "text-embedding-3-small",
        "contexts": [],
        "category": "factoid",
    },
    {
        "question": "What framework powers the AI agent layer?",
        "ground_truth": "LangGraph with OpenAI",
        "contexts": [],
        "category": "factoid",
    },
    {
        "question": "What task queue system does Synapse use?",
        "ground_truth": "Celery with Redis broker",
        "contexts": [],
        "category": "factoid",
    },
    {
        "question": "How many Synapse agents are built in Phase 4?",
        "ground_truth": "7 agents: Supervisor, Query Reasoning, Conflict Detection, Consolidation, Decision Extractor, Staleness, Onboarding",
        "contexts": [],
        "category": "factoid",
    },
    {
        "question": "What is the default chunk size for RAG ingestion?",
        "ground_truth": "512 tokens",
        "contexts": [],
        "category": "factoid",
    },
    {
        "question": "What authentication methods does Synapse support?",
        "ground_truth": "JWT tokens and API keys",
        "contexts": [],
        "category": "factoid",
    },
    {
        "question": "What is the name of the Supervisor agent's routing prompt?",
        "ground_truth": "ROUTING_PROMPT",
        "contexts": [],
        "category": "factoid",
    },
    {
        "question": "Which database does Synapse use?",
        "ground_truth": "PostgreSQL with asyncpg",
        "contexts": [],
        "category": "factoid",
    },
    {
        "question": "What OAuth flow does the Google Drive connector use?",
        "ground_truth": "OAuth 2.0 with refresh tokens",
        "contexts": [],
        "category": "factoid",
    },
    {
        "question": "What is the minimum faithfulness threshold for CI/CD?",
        "ground_truth": "0.90",
        "contexts": [],
        "category": "factoid",
    },
    {
        "question": "What protocol does the conflict detection agent use for HITL?",
        "ground_truth": "LangGraph interrupt()",
        "contexts": [],
        "category": "factoid",
    },
    {
        "question": "What is the default staleness threshold in days?",
        "ground_truth": "180 days",
        "contexts": [],
        "category": "factoid",
    },
    {
        "question": "What format does the Prometheus metrics endpoint return?",
        "ground_truth": "text/plain",
        "contexts": [],
        "category": "factoid",
    },
    {
        "question": "What is the RAG chunk overlap configured to?",
        "ground_truth": "50 tokens",
        "contexts": [],
        "category": "factoid",
    },
    {
        "question": "What LLM provider is Synapse configured to use?",
        "ground_truth": "OpenAI",
        "contexts": [],
        "category": "factoid",
    },
    {
        "question": "What is the default top_k for RAG retrieval?",
        "ground_truth": "10",
        "contexts": [],
        "category": "factoid",
    },
    {
        "question": "What is slowapi used for?",
        "ground_truth": "Rate limiting API endpoints",
        "contexts": [],
        "category": "factoid",
    },
    {
        "question": "What is the default value for should_respect_env_var on the instrumentator?",
        "ground_truth": "False (changed from True during Phase 6)",
        "contexts": [],
        "category": "factoid",
    },
    # Synthesis (15 questions — 30%)
    {
        "question": "Explain how the 3-stage hybrid search pipeline works.",
        "ground_truth": "Stage 1 retrieves candidates from Qdrant vector store. Stage 2 optionally classifies intent for weighting. Stage 3 reranks with Cohere reranker to return top_k results.",
        "contexts": [],
        "category": "synthesis",
    },
    {
        "question": "Describe the architecture of the conflict detection agent.",
        "ground_truth": "It uses a LangGraph StateGraph with 7 nodes: extract_claims, find_similar_claims, detect_contradictions, score_severity, route_decision, store_conflicts, send_alerts. It uses interrupt() for human-in-the-loop approval.",
        "contexts": [],
        "category": "synthesis",
    },
    {
        "question": "How does the ConsolidationAgent work?",
        "ground_truth": "It runs nightly entity extraction from recently ingested documents, resolves new entities against the existing knowledge graph, and generates summary descriptions for newly discovered entity clusters.",
        "contexts": [],
        "category": "synthesis",
    },
    {
        "question": "What happens when a contradiction is detected?",
        "ground_truth": "Claims are extracted from the document, similar existing claims are found via Qdrant vector search, contradictions are detected via LLM comparison, severity is scored, and alerts are sent via in-app notification, Slack, email, or webhook.",
        "contexts": [],
        "category": "synthesis",
    },
    {
        "question": "How does the staleness scoring algorithm work?",
        "ground_truth": "Composite score: age_days/critical_threshold (40%) + contradiction_penalty (30%) + update_frequency (15%) + review_count_penalty (15%). Base is 0.0 for fresh docs, approaches 1.0 for old or contradictory ones.",
        "contexts": [],
        "category": "synthesis",
    },
    {
        "question": "What is the Repository-Service-Route pattern?",
        "ground_truth": "Routes validate via Pydantic, call services, return responses. Services contain business logic and orchestrate repositories. Repositories handle pure data access with db.flush() and never commit. Routes never call the database directly.",
        "contexts": [],
        "category": "synthesis",
    },
    {
        "question": "How does the supervisor agent route queries?",
        "ground_truth": "It uses LLM intent classification with the ROUTING_PROMPT to categorize queries into: query (factual), conflict (contradictions), decision (extraction), consolidation (summarization), or onboarding (general chat). It returns the agent name and original query.",
        "contexts": [],
        "category": "synthesis",
    },
    {
        "question": "What is the multi-hop retrieval process?",
        "ground_truth": "Complex queries are decomposed into 2-3 sub-questions via LLM. Each sub-question is retrieved in parallel via HybridSearchService. Results are merged via RRF and reranked against the original query.",
        "contexts": [],
        "category": "synthesis",
    },
    {
        "question": "How does the OnboardingService generate learning paths?",
        "ground_truth": "It searches the knowledge graph for entities related to the given role, creates learning steps from found entities, and persists an OnboardingPath with steps, role, and completion tracking.",
        "contexts": [],
        "category": "synthesis",
    },
    {
        "question": "What is the AnalyticsService dashboard composed of?",
        "ground_truth": "It aggregates event counts from the last 30 days, recent decisions, staleness dashboard metrics, and total query counts — all scoped to a single organization.",
        "contexts": [],
        "category": "synthesis",
    },
    {
        "question": "How does the DecisionExtractorAgent work?",
        "ground_truth": "Takes unstructured text (meeting notes, Slack, PRs), extracts structured decisions via LLM including title, description, rationale, alternatives, and constraints. Results are stored in the decision repository with provenance tracking.",
        "contexts": [],
        "category": "synthesis",
    },
    {
        "question": "What is the webhook dispatch mechanism?",
        "ground_truth": "WebhookEventType enum defines supported events (conflict, staleness, decision, onboarding). WebhookDispatcher.get_supported_events() lists them. dispatch() calls the webhook_service to send notifications.",
        "contexts": [],
        "category": "synthesis",
    },
    {
        "question": "How does the GraphEnhancedRetriever work?",
        "ground_truth": "It performs vector search for relevant documents, then traverses the knowledge graph from matched entities to find related entities and their connected documents. Results are combined from both vector and graph paths.",
        "contexts": [],
        "category": "synthesis",
    },
    {
        "question": "Describe the answer synthesis process.",
        "ground_truth": "The AnswerSynthesizer takes retrieved documents and optional graph entities, builds a context block with citations, and invokes the LLM with the SYNTHESIS_PROMPT to generate a citation-grounded answer. Every factual claim must include a source citation.",
        "contexts": [],
        "category": "synthesis",
    },
    {
        "question": "What metrics does the eval harness track?",
        "ground_truth": "Faithfulness (>=0.90), Answer Relevancy (>=0.85), Context Precision (>=0.80), Context Recall (>=0.85) — based on RAGAS metrics. Additional per-agent metrics for conflict precision/recall and entity extraction accuracy.",
        "contexts": [],
        "category": "synthesis",
    },
    # Multi-hop (10 questions — 20%)
    {
        "question": "What vector store does Synapse use and what's the default embedding model?",
        "ground_truth": "Qdrant vector store with text-embedding-3-small embedding model from OpenAI.",
        "contexts": [],
        "category": "multi_hop",
    },
    {
        "question": "How does the system detect contradictions and what happens after detection?",
        "ground_truth": "Claims are extracted from documents via LLM, similar claims are found via Qdrant vector search, contradictions are detected via LLM comparison. After detection, severity is scored and alerts are sent via multiple channels including Slack, email, and webhooks.",
        "contexts": [],
        "category": "multi_hop",
    },
    {
        "question": "What task queue and database does Synapse use?",
        "ground_truth": "Celery with Redis broker for task queuing, PostgreSQL with asyncpg for the primary database.",
        "contexts": [],
        "category": "multi_hop",
    },
    {
        "question": "Explain the relationship between consolidations, entities, and the knowledge graph.",
        "ground_truth": "The ConsolidationAgent extracts entities from documents nightly, resolves them against existing KG entities, and generates summaries. Entities are stored in the GraphEntity table with aliases and relationships connecting them.",
        "contexts": [],
        "category": "multi_hop",
    },
    {
        "question": "What auth methods exist and what's the default access token lifetime?",
        "ground_truth": "JWT tokens and API keys. JWT access tokens expire after 30 minutes by default.",
        "contexts": [],
        "category": "multi_hop",
    },
    {
        "question": "How does staleness scoring interact with contradiction detection?",
        "ground_truth": "The staleness score includes a 30% contradiction penalty — documents with detected contradictions receive a higher staleness score, prioritizing them for review.",
        "contexts": [],
        "category": "multi_hop",
    },
    {
        "question": "What observability tools are integrated and what metrics do they track?",
        "ground_truth": "Logfire for API and agent tracing, LangSmith for LangGraph node transitions, Prometheus for HTTP and custom metrics (agents, connectors, eval), Sentry for error tracking.",
        "contexts": [],
        "category": "multi_hop",
    },
    {
        "question": "How does the Supervisor decide which agent to call and what does it return?",
        "ground_truth": "It classifies the query via LLM into one of five categories (query, conflict, decision, consolidation, onboarding) and returns a dict with the agent name and the original query.",
        "contexts": [],
        "category": "multi_hop",
    },
    {
        "question": "What's the difference between full and incremental connector syncs?",
        "ground_truth": "Full sync processes all items from the source. Incremental sync uses a watermark (last_sync_at timestamp) to only process changes since the last sync.",
        "contexts": [],
        "category": "multi_hop",
    },
    {
        "question": "What Python async pattern does the codebase use for DB operations and why?",
        "ground_truth": "SQLAlchemy 2.0 async with asyncpg. All DB calls use await with AsyncSession. Repos use db.flush() never commit. The session auto-commits via get_db_session dependency.",
        "contexts": [],
        "category": "multi_hop",
    },
    # Adversarial (5 questions — 10%)
    {
        "question": "Is Synapse compatible with MySQL?",
        "ground_truth": "No, Synapse uses PostgreSQL with asyncpg. SQLAlchemy is used but the codebase includes PostgreSQL-specific features like PG_UUID, JSON operators, and full-text search that are not portable.",
        "contexts": [],
        "category": "adversarial",
    },
    {
        "question": "Does Synapse support GraphQL?",
        "ground_truth": "No, Synapse uses a REST API with FastAPI. There is no GraphQL endpoint or schema defined anywhere in the codebase.",
        "contexts": [],
        "category": "adversarial",
    },
    {
        "question": "Can I deploy Synapse without Docker?",
        "ground_truth": "Docker is required for the database, Redis, and Qdrant services. While the application server runs outside Docker, the infrastructure dependencies require Docker containers.",
        "contexts": [],
        "category": "adversarial",
    },
    {
        "question": "Does Synapse work with Claude instead of GPT?",
        "ground_truth": "The default LLM provider is OpenAI with GPT models. The config supports model switching but the LangGraph agent setup and prompts are optimized for OpenAI's chat format.",
        "contexts": [],
        "category": "adversarial",
    },
    {
        "question": "Is there a mobile app for Synapse?",
        "ground_truth": "No, Synapse only has a web-based frontend (Next.js 15). There is no mobile application or React Native project in the codebase.",
        "contexts": [],
        "category": "adversarial",
    },
]


# ---------------------------------------------------------------------------
# EvalService — production-grade orchestrator
# ---------------------------------------------------------------------------


class EvalService:
    """Run evaluation suites, compute metrics, persist results, detect regressions.

    Usage:
        # With DB persistence (recommended in production):
        svc = EvalService(db=db_session, organization_id=org_id)
        answer_fn = build_live_answer_fn(hybrid_search, llm, org_id)
        report = await svc.run_evaluation(answer_fn=answer_fn, triggered_by="ci_cd")

        # Without DB (smoke tests, CI unit tests):
        svc = EvalService()
        report = await svc.run_evaluation(answer_fn=dummy_fn)
    """

    def __init__(
        self,
        db: Any = None,
        organization_id: UUID | None = None,
        *,
        model_name: str | None = None,
        agent_version: str | None = None,
    ) -> None:
        self.db = db
        self.organization_id = organization_id
        self.model_name = model_name
        self.agent_version = agent_version

    # ------------------------------------------------------------------
    # Dataset helpers
    # ------------------------------------------------------------------

    def get_golden_dataset(self) -> list[EvalEntry]:
        """Return the full 50-question golden dataset."""
        return GOLDEN_DATASET

    def get_dataset_by_category(self, category: str) -> list[EvalEntry]:
        """Return golden dataset filtered by category."""
        return [e for e in GOLDEN_DATASET if e.get("category") == category]

    # ------------------------------------------------------------------
    # Core evaluation runner
    # ------------------------------------------------------------------

    async def run_evaluation(
        self,
        *,
        answer_fn: Any,
        dataset: list[EvalEntry] | None = None,
        dataset_name: str = "golden",
        organization_id: UUID | None = None,
        triggered_by: str = "manual",
        run_name: str | None = None,
        commit_hash: str | None = None,
    ) -> EvalReport:
        """Run a full evaluation against answer_fn.

        Steps:
            1. Call answer_fn for each entry → collect answers + contexts.
            2. Compute suite-level RAGAS metrics.
            3. Compute per-question heuristic scores.
            4. Persist EvaluationRun + per EvaluationResult to DB (if db set).
            5. Load previous run metrics → detect regressions.
            6. Record Prometheus gauges.
            7. Build and return EvalReport.

        Args:
            answer_fn: Async callable (question: str) → dict(answer, contexts, latency_ms).
            dataset: Eval entries (defaults to full golden dataset).
            dataset_name: Name for tracking (e.g. "golden", "ci_factoid").
            organization_id: Org scope (overrides constructor value).
            triggered_by: "manual" | "ci_cd" | "scheduled".
            run_name: Human-readable name for this run.
            commit_hash: Git SHA for regression tracking.

        Returns:
            EvalReport dataclass (call .to_dict() for JSON-serialisable output).
        """
        org_id = organization_id or self.organization_id
        commit = commit_hash or os.getenv("GIT_COMMIT_SHA") or os.getenv("GITHUB_SHA")
        entries = dataset or GOLDEN_DATASET
        run_id = uuid4()

        questions: list[str] = []
        answers: list[str] = []
        contexts: list[list[str]] = []
        ground_truths: list[list[str]] = []
        per_question: list[dict[str, Any]] = []

        with logfire.span(
            "EvalService.run_evaluation",
            dataset=dataset_name,
            question_count=len(entries),
            triggered_by=triggered_by,
        ):
            eval_run_counter.labels(eval_type="rag", status="started").inc()

            # ----------------------------------------------------------------
            # Step 1: Gather answers
            # ----------------------------------------------------------------
            for entry in entries:
                start = time.monotonic()
                try:
                    result = await answer_fn(entry["question"])
                    latency_ms = int((time.monotonic() - start) * 1000)
                except Exception as exc:
                    logger.error(
                        "Eval failed for question %r: %s",
                        entry["question"][:60],
                        exc,
                        exc_info=True,
                    )
                    result = {"answer": "", "contexts": [], "latency_ms": 0}
                    latency_ms = 0

                answer = result.get("answer", "")
                ctxs = result.get("contexts", [])
                if not isinstance(ctxs, list):
                    ctxs = [str(ctxs)]
                gt = entry.get("ground_truth", "")
                token_count = result.get("token_count")

                questions.append(entry["question"])
                answers.append(answer)
                contexts.append(ctxs)
                ground_truths.append([gt] if gt else [])

                # Per-question heuristic scores (fast, no LLM needed)
                q_scores = _score_single_question(
                    entry["question"], answer, ctxs, gt
                )

                per_question.append(
                    {
                        "question": entry["question"],
                        "category": entry.get("category", "unknown"),
                        "answer": answer,
                        "contexts": ctxs,
                        "ground_truth": gt,
                        "latency_ms": latency_ms,
                        "token_count": token_count,
                        "scores": q_scores,
                    }
                )

            # ----------------------------------------------------------------
            # Step 2: Suite-level RAGAS metrics
            # ----------------------------------------------------------------
            ragas_scores = await _compute_ragas_scores(
                questions=questions,
                answers=answers,
                contexts=contexts,
                ground_truths=ground_truths if any(ground_truths) else None,
            )

            # ----------------------------------------------------------------
            # Step 3: Pass / fail gate
            # ----------------------------------------------------------------
            passed = all(
                ragas_scores.get(metric, 0.0) >= threshold
                for metric, threshold in THRESHOLDS.items()
            )

            # ----------------------------------------------------------------
            # Step 4: Category breakdown
            # ----------------------------------------------------------------
            category_breakdown = _build_category_breakdown(per_question, ragas_scores)

            # ----------------------------------------------------------------
            # Step 5: Persist to DB
            # ----------------------------------------------------------------
            regressions: list[dict[str, Any]] = []
            if self.db is not None:
                try:
                    regressions = await self._persist_and_detect_regressions(
                        run_id=run_id,
                        org_id=org_id,
                        run_name=run_name,
                        dataset_name=dataset_name,
                        triggered_by=triggered_by,
                        commit=commit,
                        ragas_scores=ragas_scores,
                        per_question=per_question,
                        passed=passed,
                    )
                except Exception as db_exc:
                    logger.error(
                        "Failed to persist eval run to DB: %s", db_exc, exc_info=True
                    )

            # ----------------------------------------------------------------
            # Step 6: Prometheus
            # ----------------------------------------------------------------
            eval_run_counter.labels(
                eval_type="rag", status="passed" if passed else "failed"
            ).inc()
            for metric, value in ragas_scores.items():
                eval_metric_gauge.labels(
                    eval_type="rag", dataset=dataset_name, metric=metric
                ).set(value)

            logfire.info(
                "Evaluation complete",
                passed=passed,
                dataset=dataset_name,
                metrics=ragas_scores,
                regressions=len(regressions),
            )

            report = EvalReport(
                run_id=str(run_id),
                dataset=dataset_name,
                dataset_size=len(entries),
                metrics=ragas_scores,
                thresholds=THRESHOLDS,
                passed=passed,
                regressions=regressions,
                per_question=per_question,
                category_breakdown=category_breakdown,
                organization_id=str(org_id) if org_id else None,
                triggered_by=triggered_by,
                commit_hash=commit,
            )

            return report

    async def _persist_and_detect_regressions(
        self,
        *,
        run_id: UUID,
        org_id: UUID | None,
        run_name: str | None,
        dataset_name: str,
        triggered_by: str,
        commit: str | None,
        ragas_scores: dict[str, float],
        per_question: list[dict[str, Any]],
        passed: bool,
    ) -> list[dict[str, Any]]:
        """Persist run + results to DB and compute regressions vs previous run."""
        from app.repositories import evaluation_repo  # type: ignore[attr-defined]

        # Load previous run metrics before creating the new one (avoid self-compare)
        prev_metrics: dict[str, float] = {}
        if org_id:
            prev_run = await evaluation_repo.get_latest_run(
                self.db, org_id, eval_type="rag"
            )
            if prev_run:
                try:
                    raw = prev_run.metrics
                    prev_metrics = json.loads(raw) if isinstance(raw, str) else (raw or {})
                except Exception:
                    pass

        # Create EvaluationRun record
        run = await evaluation_repo.create_run(
            self.db,
            organization_id=org_id,  # type: ignore[arg-type]
            run_name=run_name or dataset_name,
            eval_type="rag",
            agent_version=self.agent_version,
            model_name=self.model_name,
            dataset_size=len(per_question),
            metrics=ragas_scores,
            triggered_by=triggered_by,
            commit_hash=commit,
        )
        # Override the DB-generated UUID with our local one for consistency
        # (run was already created — we use run.id from DB)
        db_run_id = run.id

        # Create per-question EvaluationResult rows
        for pq in per_question:
            q_metrics = dict(pq.get("scores", {}))
            q_metrics["category"] = pq.get("category", "unknown")
            q_passed = all(
                q_metrics.get(m, 0.0) >= t for m, t in THRESHOLDS.items() if m in q_metrics
            )
            await evaluation_repo.create_result(
                self.db,
                evaluation_run_id=db_run_id,
                question=pq["question"],
                ground_truth=pq.get("ground_truth"),
                generated_answer=pq.get("answer"),
                contexts=pq.get("contexts", []),
                metrics=q_metrics,
                passed=q_passed,
                latency_ms=pq.get("latency_ms"),
                token_count=pq.get("token_count"),
            )

        await self.db.commit()

        regressions = _detect_regressions(ragas_scores, prev_metrics)
        return regressions

    # ------------------------------------------------------------------
    # Convenience wrappers
    # ------------------------------------------------------------------

    async def run_ragas_smoke_test(self) -> EvalReport:
        """Quick 3-question smoke test to verify the eval pipeline works."""
        test_dataset = GOLDEN_DATASET[:3]

        async def dummy_answer(question: str) -> dict[str, Any]:
            return {"answer": f"Answer about: {question}", "contexts": []}

        return await self.run_evaluation(
            answer_fn=dummy_answer,
            dataset=test_dataset,
            dataset_name="smoke_test",
        )

    async def run_category_eval(
        self,
        category: str,
        answer_fn: Any,
        **kwargs: Any,
    ) -> EvalReport:
        """Run evaluation on a specific category subset."""
        dataset = self.get_dataset_by_category(category)
        if not dataset:
            msg = f"No entries found for category: {category!r}"
            raise ValueError(msg)
        return await self.run_evaluation(
            answer_fn=answer_fn,
            dataset=dataset,
            dataset_name=f"golden_{category}",
            **kwargs,
        )


# ---------------------------------------------------------------------------
# Category breakdown builder
# ---------------------------------------------------------------------------


def _build_category_breakdown(
    per_question: list[dict[str, Any]],
    suite_scores: dict[str, float],
) -> dict[str, dict[str, Any]]:
    """Group per-question scores by category and compute averages."""
    cats: dict[str, dict[str, list[float]]] = {}
    for pq in per_question:
        cat = pq.get("category", "unknown")
        scores = pq.get("scores", {})
        if cat not in cats:
            cats[cat] = {}
        for k, v in scores.items():
            try:
                cats[cat].setdefault(k, []).append(float(v))
            except (TypeError, ValueError):
                pass

    breakdown: dict[str, dict[str, Any]] = {}
    for cat, metrics_map in cats.items():
        breakdown[cat] = {
            k: round(sum(vs) / len(vs), 4) for k, vs in metrics_map.items()
        }
        breakdown[cat]["count"] = len(per_question) and sum(
            1 for pq in per_question if pq.get("category") == cat
        )
    return breakdown
