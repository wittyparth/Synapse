"""Evaluation harness — run RAGAS evaluations, compute metrics, track over time."""

from __future__ import annotations

import logging
import time
from typing import Any
from uuid import UUID, uuid4

import logfire

from app.core.metrics import eval_metric_gauge, eval_run_counter

logger = logging.getLogger(__name__)

# Minimum metric thresholds from feature spec
THRESHOLDS: dict[str, float] = {
    "faithfulness": 0.90,
    "answer_relevancy": 0.85,
    "context_precision": 0.80,
    "context_recall": 0.85,
}

# Dataset entry: question, ground_truth, contexts
EvalEntry = dict[str, Any]


class RAGASEvalProtocol:
    """Minimal RAGAS evaluation wrapper that doesn't require the full RAGAS runtime
    at import time. Uses the ragas library when available."""

    @staticmethod
    async def measure(
        questions: list[str],
        answers: list[str],
        contexts: list[list[str]],
        ground_truths: list[list[str]] | None = None,
    ) -> dict[str, float]:
        """Compute RAGAS metrics for a set of Q/A pairs.

        Returns dict with keys: faithfulness, answer_relevancy, context_precision,
        context_recall (where available).
        """
        try:
            from datasets import Dataset
            from ragas import evaluate
            from ragas.metrics import (
                answer_relevancy,
                context_precision,
                context_recall,
                faithfulness,
            )

            data = {
                "question": questions,
                "answer": answers,
                "contexts": contexts,
            }
            if ground_truths:
                data["ground_truth"] = ground_truths

            dataset = Dataset.from_dict(data)
            result = evaluate(
                dataset,
                metrics=[faithfulness, answer_relevancy, context_precision, context_recall],
            )
            scores = {k: float(v) for k, v in result.items() if v is not None}
            return scores
        except ImportError:
            logger.warning("RAGAS or datasets not installed — using heuristic scoring")
            return _heuristic_score(questions, answers, contexts, ground_truths)
        except Exception as exc:
            logger.error("RAGAS evaluation failed: %s", exc)
            return _heuristic_score(questions, answers, contexts, ground_truths)


def _heuristic_score(
    questions: list[str],
    answers: list[str],
    contexts: list[list[str]],
    ground_truths: list[list[str]] | None = None,
) -> dict[str, float]:
    """Fallback scoring when RAGAS is unavailable."""
    avg_faithfulness = 0.0
    avg_relevancy = 0.0
    avg_precision = 0.0
    avg_recall = 0.0

    for i, answer in enumerate(answers):
        ctx = " ".join(contexts[i]) if contexts[i] else ""
        gt = " ".join(ground_truths[i]) if ground_truths and ground_truths[i] else ""

        # Faithfulness heuristic: answer words found in context
        if ctx and answer:
            answer_words = set(answer.lower().split())
            ctx_words = set(ctx.lower().split())
            overlap = len(answer_words & ctx_words)
            avg_faithfulness += overlap / max(len(answer_words), 1)

        # Relevancy heuristic: question words found in answer
        if questions[i] and answer:
            q_words = set(questions[i].lower().split())
            a_words = set(answer.lower().split())
            overlap = len(q_words & a_words)
            avg_relevancy += overlap / max(len(q_words), 1)

        # Context precision: fraction of context that's useful (estimated)
        if ctx and gt:
            gt_words = set(gt.lower().split())
            ctx_words = set(ctx.lower().split())
            overlap = len(gt_words & ctx_words)
            avg_precision += overlap / max(len(ctx_words), 1)
            avg_recall += overlap / max(len(gt_words), 1)

    n = len(answers)
    return {
        "faithfulness": round(avg_faithfulness / max(n, 1), 4),
        "answer_relevancy": round(avg_relevancy / max(n, 1), 4),
        "context_precision": round(avg_precision / max(n, 1), 4),
        "context_recall": round(avg_recall / max(n, 1), 4),
    }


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
        "question": "What slowapi is used for?",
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
# EvalService
# ---------------------------------------------------------------------------


class EvalService:
    """Run evaluation suites, compute metrics, track history."""

    def __init__(self, db: Any = None) -> None:
        self.db = db

    def get_golden_dataset(self) -> list[EvalEntry]:
        """Return the golden 50-question eval dataset."""
        return GOLDEN_DATASET

    def get_dataset_by_category(self, category: str) -> list[EvalEntry]:
        """Filter golden dataset by category."""
        return [e for e in GOLDEN_DATASET if e.get("category") == category]

    async def run_evaluation(
        self,
        *,
        answer_fn: Any,
        dataset: list[EvalEntry] | None = None,
        dataset_name: str = "golden",
        organization_id: UUID | None = None,
    ) -> dict[str, Any]:
        """Run an evaluation against the given answer function.

        Args:
            answer_fn: Async callable that takes (question: str) -> dict with
                'answer', 'contexts', 'latency_ms' keys.
            dataset: List of eval entries (defaults to golden dataset).
            dataset_name: Name of the dataset for tracking.
            organization_id: Optional org scope.

        Returns:
            Dict with run_id, metrics, per-question results, and pass/fail.
        """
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
        ):
            eval_run_counter.labels(eval_type="rag", status="started").inc()

            for entry in entries:
                start = time.monotonic()
                try:
                    result = await answer_fn(entry["question"])
                    latency = int((time.monotonic() - start) * 1000)
                except Exception:
                    logger.error("Eval failed for question: %s", entry["question"][:50])
                    result = {"answer": "", "contexts": []}
                    latency = 0

                answer = result.get("answer", "")
                ctxs = result.get("contexts", [])
                gt = entry.get("ground_truth", "")

                questions.append(entry["question"])
                answers.append(answer)
                contexts.append(ctxs if isinstance(ctxs, list) else [str(ctxs)])
                ground_truths.append([gt] if gt else [])

                per_question.append(
                    {
                        "question": entry["question"],
                        "category": entry.get("category"),
                        "answer": answer,
                        "contexts": ctxs,
                        "ground_truth": gt,
                        "latency_ms": latency,
                    }
                )

            # Compute RAGAS metrics
            ragas_scores = await RAGASEvalProtocol.measure(
                questions=questions,
                answers=answers,
                contexts=contexts,
                ground_truths=ground_truths if any(ground_truths) else None,
            )

            # Determine pass/fail per threshold
            passed = all(
                ragas_scores.get(metric, 0.0) >= threshold
                for metric, threshold in THRESHOLDS.items()
            )

            # Record Prometheus metrics
            eval_run_counter.labels(eval_type="rag", status="passed" if passed else "failed").inc()
            for metric, value in ragas_scores.items():
                eval_metric_gauge.labels(eval_type="rag", dataset=dataset_name, metric=metric).set(
                    value
                )

            logfire.info(
                "Evaluation complete",
                passed=passed,
                dataset=dataset_name,
                metrics=ragas_scores,
            )

            return {
                "run_id": str(run_id),
                "dataset": dataset_name,
                "dataset_size": len(entries),
                "metrics": ragas_scores,
                "thresholds": THRESHOLDS,
                "passed": passed,
                "per_question": per_question,
                "organization_id": str(organization_id) if organization_id else None,
            }

    async def run_ragas_smoke_test(self) -> dict[str, Any]:
        """Quick smoke test with 3 questions to verify RAGAS is working."""
        test_dataset = GOLDEN_DATASET[:3]

        async def dummy_answer(question: str) -> dict[str, Any]:
            return {"answer": f"Answer about: {question}", "contexts": []}

        return await self.run_evaluation(
            answer_fn=dummy_answer,
            dataset=test_dataset,
            dataset_name="smoke_test",
        )
