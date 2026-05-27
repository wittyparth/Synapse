"""Evaluation command to run the golden dataset against the live query pipeline and persist results."""

import asyncio
import click
import json
import os
import sys
from uuid import UUID

from app.commands import command, info, success, warning, error
from app.db.session import get_db_context
from app.core.config import settings
from app.services.eval_service import EvalService, build_live_answer_fn
from app.rag.embeddings import EmbeddingService
from app.rag.vectorstore import QdrantVectorStore
from app.rag.reranker import RerankService
from app.rag.retrieval import RetrievalService
from app.services.query_reasoning import HybridSearchService
from app.services.llm import get_default_llm


@command("eval", help="Run RAG/agent evaluation suites and assert quality thresholds.")
@click.option("--org-id", "-o", help="Organization ID to scope evaluation.")
@click.option("--triggered-by", "-t", default="manual", help="Trigger source: manual|ci_cd|scheduled")
@click.option("--category", "-c", help="Specific golden dataset category to run (factoid|synthesis|multi_hop|adversarial)")
@click.option("--name", "-n", help="Name for this evaluation run")
@click.option("--commit", help="Commit hash (auto-detected if omitted)")
def run_eval(
    org_id: str | None,
    triggered_by: str,
    category: str | None,
    name: str | None,
    commit: str | None,
) -> None:
    """
    Run evaluation harness and check for regressions.

    Example:
        project cmd eval --category factoid
        project cmd eval --org-id <uuid> --triggered-by ci_cd
    """
    async def _run() -> None:
        async with get_db_context() as db:
            effective_org_id = None
            if org_id:
                try:
                    effective_org_id = UUID(org_id)
                except ValueError:
                    error(f"Invalid org-id: '{org_id}' is not a valid UUID.")
                    sys.exit(1)
            else:
                from sqlalchemy import select
                from app.db.models.organization import Organization
                stmt = select(Organization).limit(1)
                res = await db.execute(stmt)
                org = res.scalars().first()
                if org:
                    effective_org_id = org.id
                    info(f"Using default organization: {org.name} ({org.id})")
                else:
                    import uuid
                    effective_org_id = uuid.uuid4()
                    org = Organization(
                        id=effective_org_id,
                        name="CLI Eval Test Org",
                        slug="cli-eval-test-org",
                        is_personal=True,
                        created_by_user_id=None,
                        settings="{}",
                    )
                    db.add(org)
                    await db.flush()
                    warning(f"No organization found in DB. Created a dummy one: CLI Eval Test Org ({effective_org_id})")

            # Setup dependencies for the live query pipeline
            llm = get_default_llm()
            embedder = EmbeddingService(settings=settings.rag)
            vector_store = QdrantVectorStore(settings=settings.rag, embedding_service=embedder)
            reranker = RerankService(settings=settings.rag)
            retrieval_service = RetrievalService(
                vector_store=vector_store,
                settings=settings.rag,
                rerank_service=reranker,
            )
            hybrid_search = HybridSearchService(
                retrieval_service=retrieval_service,
                reranker=reranker,
                llm=llm
            )

            # Build the live query reasoning answer_fn
            answer_fn = build_live_answer_fn(
                hybrid_search=hybrid_search,
                llm=llm,
                org_id=effective_org_id,
            )

            # Instantiate EvalService
            eval_service = EvalService(
                db=db,
                organization_id=effective_org_id,
                model_name=settings.AI_MODEL,
                agent_version="v1.0"
            )

            # Select evaluation dataset
            if category:
                dataset = eval_service.get_dataset_by_category(category)
                dataset_name = f"golden_{category}"
                if not dataset:
                    error(f"No entries found for category: '{category}'")
                    sys.exit(1)
                info(f"Running evaluation for category: '{category}' ({len(dataset)} questions)")
            else:
                dataset = eval_service.get_golden_dataset()
                dataset_name = "golden"
                info(f"Running full golden dataset evaluation ({len(dataset)} questions)")

            info("Starting evaluation run (executing live retrieval and synthesis pipeline)...")
            report = await eval_service.run_evaluation(
                answer_fn=answer_fn,
                dataset=dataset,
                dataset_name=dataset_name,
                organization_id=effective_org_id,
                triggered_by=triggered_by,
                run_name=name,
                commit_hash=commit,
            )

            info("-" * 80)
            info(f"Evaluation Run ID: {report.run_id}")
            info(f"Dataset: {report.dataset} (Size: {report.dataset_size})")
            info(f"Commit: {report.commit_hash}")
            info(f"Triggered By: {report.triggered_by}")
            info("-" * 80)
            info("Metrics Results:")
            
            for metric, score in sorted(report.metrics.items()):
                threshold = report.thresholds.get(metric, 0.0)
                status_str = "PASS" if score >= threshold else "FAIL"
                color = "green" if score >= threshold else "red"
                click.secho(f"  {metric:<20}: {score:.4f} (threshold: {threshold:.4f}) -> {status_str}", fg=color)

            info("-" * 80)
            if report.regressions:
                error("REGRESSIONS DETECTED:")
                for reg in report.regressions:
                    error(f"  {reg['metric']}: current {reg['current']:.4f} vs previous {reg['previous']:.4f} (delta: {reg['delta']:.4f})")
            else:
                success("No regressions detected vs previous run.")

            info("-" * 80)
            if report.passed and not report.regressions:
                success("EVALUATION PASSED ✓")
                sys.exit(0)
            else:
                error("EVALUATION FAILED ✗")
                sys.exit(1)

    asyncio.run(_run())
