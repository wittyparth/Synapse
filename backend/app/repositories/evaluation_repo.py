"""Evaluation repository — persistence for EvaluationRun and EvaluationResult."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, UTC
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.evaluation import EvaluationResult, EvaluationRun


# ---------------------------------------------------------------------------
# EvaluationRun CRUD
# ---------------------------------------------------------------------------


async def create_run(
    db: AsyncSession,
    *,
    organization_id: UUID,
    run_name: str | None = None,
    eval_type: str = "rag",
    agent_version: str | None = None,
    model_name: str | None = None,
    dataset_size: int = 0,
    metrics: dict | None = None,
    triggered_by: str = "manual",
    commit_hash: str | None = None,
) -> EvaluationRun:
    """Persist a new evaluation run."""
    run = EvaluationRun(
        organization_id=organization_id,
        run_name=run_name,
        eval_type=eval_type,
        agent_version=agent_version,
        model_name=model_name,
        dataset_size=dataset_size,
        metrics=json.dumps(metrics or {}),
        triggered_by=triggered_by,
        commit_hash=commit_hash,
    )
    db.add(run)
    await db.flush()
    await db.refresh(run)
    return run


async def update_run_metrics(
    db: AsyncSession,
    run: EvaluationRun,
    *,
    metrics: dict,
    dataset_size: int | None = None,
) -> EvaluationRun:
    """Update metrics on an existing evaluation run after all results are gathered."""
    run.metrics = json.dumps(metrics)
    if dataset_size is not None:
        run.dataset_size = dataset_size
    await db.flush()
    await db.refresh(run)
    return run


async def get_run(db: AsyncSession, run_id: UUID) -> EvaluationRun | None:
    """Fetch a single evaluation run by ID."""
    return await db.get(EvaluationRun, run_id)


async def get_runs(
    db: AsyncSession,
    organization_id: UUID,
    *,
    eval_type: str | None = None,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[EvaluationRun], int]:
    """Return paginated evaluation runs, optionally filtered by eval_type."""
    base = select(EvaluationRun).where(EvaluationRun.organization_id == organization_id)
    if eval_type:
        base = base.where(EvaluationRun.eval_type == eval_type)
    total = await db.scalar(select(func.count()).select_from(base.subquery())) or 0
    result = await db.execute(
        base.order_by(EvaluationRun.created_at.desc()).offset(skip).limit(limit)
    )
    return list(result.scalars().all()), total


async def get_latest_run(
    db: AsyncSession,
    organization_id: UUID,
    *,
    eval_type: str = "rag",
) -> EvaluationRun | None:
    """Get the most recent evaluation run for an org and eval_type."""
    result = await db.execute(
        select(EvaluationRun)
        .where(
            EvaluationRun.organization_id == organization_id,
            EvaluationRun.eval_type == eval_type,
        )
        .order_by(EvaluationRun.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


# ---------------------------------------------------------------------------
# EvaluationResult CRUD
# ---------------------------------------------------------------------------


async def create_result(
    db: AsyncSession,
    *,
    evaluation_run_id: UUID,
    question: str,
    ground_truth: str | None = None,
    generated_answer: str | None = None,
    contexts: list[str] | None = None,
    metrics: dict | None = None,
    passed: bool | None = None,
    latency_ms: int | None = None,
    token_count: int | None = None,
) -> EvaluationResult:
    """Persist a per-question evaluation result."""
    result = EvaluationResult(
        evaluation_run_id=evaluation_run_id,
        question=question,
        ground_truth=ground_truth,
        generated_answer=generated_answer,
        contexts=json.dumps(contexts or []),
        metrics=json.dumps(metrics or {}),
        passed=passed,
        latency_ms=latency_ms,
        token_count=token_count,
    )
    db.add(result)
    await db.flush()
    await db.refresh(result)
    return result


async def get_results_for_run(
    db: AsyncSession,
    run_id: UUID,
) -> list[EvaluationResult]:
    """Fetch all per-question results for a given run."""
    result = await db.execute(
        select(EvaluationResult)
        .where(EvaluationResult.evaluation_run_id == run_id)
        .order_by(EvaluationResult.created_at)
    )
    return list(result.scalars().all())


# ---------------------------------------------------------------------------
# Trend / regression queries
# ---------------------------------------------------------------------------


async def get_metric_trend(
    db: AsyncSession,
    organization_id: UUID,
    *,
    metric_name: str,
    eval_type: str = "rag",
    days: int = 30,
) -> list[dict]:
    """Return a time-series of a specific metric score over the last N days.

    Returns list of {run_id, created_at, value} sorted oldest-first.
    Used for regression detection and trend charts.
    """
    since = datetime.now(UTC) - timedelta(days=days)
    rows = await db.execute(
        select(EvaluationRun)
        .where(
            EvaluationRun.organization_id == organization_id,
            EvaluationRun.eval_type == eval_type,
            EvaluationRun.created_at >= since,
        )
        .order_by(EvaluationRun.created_at)
    )
    runs = rows.scalars().all()
    trend = []
    for run in runs:
        try:
            m = json.loads(run.metrics) if isinstance(run.metrics, str) else run.metrics
            value = m.get(metric_name)
            if value is not None:
                trend.append(
                    {
                        "run_id": str(run.id),
                        "created_at": run.created_at.isoformat(),
                        "commit_hash": run.commit_hash,
                        "value": float(value),
                    }
                )
        except Exception:
            continue
    return trend


async def get_category_breakdown(
    db: AsyncSession,
    run_id: UUID,
) -> dict[str, dict[str, float | int]]:
    """Return per-category metric averages for a run's EvaluationResults.

    EvaluationResult.metrics must contain a 'category' key and metric scores.
    Returns: {category: {metric_name: avg_value, 'count': n}}
    """
    results = await get_results_for_run(db, run_id)
    categories: dict[str, dict[str, list[float]]] = {}
    for r in results:
        try:
            m = json.loads(r.metrics) if isinstance(r.metrics, str) else r.metrics
        except Exception:
            continue
        cat = m.get("category", "unknown")
        if cat not in categories:
            categories[cat] = {}
        for k, v in m.items():
            if k == "category":
                continue
            try:
                categories[cat].setdefault(k, []).append(float(v))
            except (TypeError, ValueError):
                pass

    breakdown: dict[str, dict[str, float | int]] = {}
    for cat, metrics_map in categories.items():
        breakdown[cat] = {
            k: round(sum(vs) / len(vs), 4) for k, vs in metrics_map.items()
        }
        breakdown[cat]["count"] = len(next(iter(metrics_map.values()), []))
    return breakdown
