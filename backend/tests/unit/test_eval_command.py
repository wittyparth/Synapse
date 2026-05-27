"""Tests for the eval CLI command."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from click.testing import CliRunner

from app.commands.eval import run_eval
from app.services.eval_service import EvalReport


@pytest.fixture
def mock_report_success() -> EvalReport:
    """Mock a successful evaluation report."""
    return EvalReport(
        run_id=str(uuid4()),
        dataset="golden",
        dataset_size=50,
        metrics={"faithfulness": 0.95, "answer_relevancy": 0.88, "context_precision": 0.82},
        thresholds={"faithfulness": 0.90, "answer_relevancy": 0.85, "context_precision": 0.80},
        passed=True,
        regressions=[],
        per_question=[],
        category_breakdown={},
        organization_id=str(uuid4()),
        triggered_by="manual",
        commit_hash="abcdef",
    )


@pytest.fixture
def mock_report_failure() -> EvalReport:
    """Mock a failed evaluation report."""
    return EvalReport(
        run_id=str(uuid4()),
        dataset="golden",
        dataset_size=50,
        metrics={"faithfulness": 0.88, "answer_relevancy": 0.88, "context_precision": 0.82},
        thresholds={"faithfulness": 0.90, "answer_relevancy": 0.85, "context_precision": 0.80},
        passed=False,
        regressions=[],
        per_question=[],
        category_breakdown={},
        organization_id=str(uuid4()),
        triggered_by="manual",
        commit_hash="abcdef",
    )


@pytest.fixture
def mock_report_regression() -> EvalReport:
    """Mock a successful metrics report that has a regression."""
    return EvalReport(
        run_id=str(uuid4()),
        dataset="golden",
        dataset_size=50,
        metrics={"faithfulness": 0.95, "answer_relevancy": 0.88, "context_precision": 0.82},
        thresholds={"faithfulness": 0.90, "answer_relevancy": 0.85, "context_precision": 0.80},
        passed=True,
        regressions=[{"metric": "faithfulness", "current": 0.95, "previous": 0.99, "delta": -0.04}],
        per_question=[],
        category_breakdown={},
        organization_id=str(uuid4()),
        triggered_by="manual",
        commit_hash="abcdef",
    )


@patch("app.commands.eval.get_db_context")
@patch("app.commands.eval.EvalService")
@patch("app.commands.eval.build_live_answer_fn")
def test_eval_command_success(
    mock_build_fn,
    mock_eval_svc_class,
    mock_db_context,
    mock_report_success,
) -> None:
    """The eval command should exit with 0 on successful evaluation run."""
    # Setup mock DB context manager
    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.first.return_value = None
    mock_db.execute.return_value = mock_result
    mock_db_context.return_value.__aenter__.return_value = mock_db

    # Setup mock EvalService instance
    mock_eval_svc = MagicMock()
    mock_eval_svc.get_golden_dataset.return_value = [{"question": "What?"}]
    mock_eval_svc.run_evaluation = AsyncMock(return_value=mock_report_success)
    mock_eval_svc_class.return_value = mock_eval_svc

    runner = CliRunner()
    result = runner.invoke(run_eval, ["--category", "factoid"])
    
    assert result.exit_code == 0
    assert "EVALUATION PASSED" in result.output
    mock_eval_svc.run_evaluation.assert_called_once()


@patch("app.commands.eval.get_db_context")
@patch("app.commands.eval.EvalService")
@patch("app.commands.eval.build_live_answer_fn")
def test_eval_command_failed_metrics(
    mock_build_fn,
    mock_eval_svc_class,
    mock_db_context,
    mock_report_failure,
) -> None:
    """The eval command should exit with 1 if metrics fall below thresholds."""
    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.first.return_value = None
    mock_db.execute.return_value = mock_result
    mock_db_context.return_value.__aenter__.return_value = mock_db

    mock_eval_svc = MagicMock()
    mock_eval_svc.get_golden_dataset.return_value = [{"question": "What?"}]
    mock_eval_svc.run_evaluation = AsyncMock(return_value=mock_report_failure)
    mock_eval_svc_class.return_value = mock_eval_svc

    runner = CliRunner()
    result = runner.invoke(run_eval)
    
    assert result.exit_code == 1
    assert "EVALUATION FAILED" in result.output


@patch("app.commands.eval.get_db_context")
@patch("app.commands.eval.EvalService")
@patch("app.commands.eval.build_live_answer_fn")
def test_eval_command_failed_regression(
    mock_build_fn,
    mock_eval_svc_class,
    mock_db_context,
    mock_report_regression,
) -> None:
    """The eval command should exit with 1 if a regression is detected."""
    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.first.return_value = None
    mock_db.execute.return_value = mock_result
    mock_db_context.return_value.__aenter__.return_value = mock_db

    mock_eval_svc = MagicMock()
    mock_eval_svc.get_golden_dataset.return_value = [{"question": "What?"}]
    mock_eval_svc.run_evaluation = AsyncMock(return_value=mock_report_regression)
    mock_eval_svc_class.return_value = mock_eval_svc

    runner = CliRunner()
    result = runner.invoke(run_eval)
    
    assert result.exit_code == 1
    assert "REGRESSIONS DETECTED" in result.output
