"""Tests for the evaluation harness."""

from __future__ import annotations

import pytest

from app.services.eval_service import GOLDEN_DATASET, EvalService


class TestGoldenDataset:
    def test_golden_dataset_has_50_questions(self) -> None:
        assert len(GOLDEN_DATASET) == 50

    def test_golden_dataset_has_factoid_questions(self) -> None:
        questions = [e for e in GOLDEN_DATASET if e.get("category") == "factoid"]
        assert len(questions) >= 18  # ~40%, allow slight margin

    def test_golden_dataset_has_synthesis_questions(self) -> None:
        questions = [e for e in GOLDEN_DATASET if e.get("category") == "synthesis"]
        assert len(questions) >= 12  # ~30%

    def test_golden_dataset_has_multi_hop(self) -> None:
        questions = [e for e in GOLDEN_DATASET if e.get("category") == "multi_hop"]
        assert len(questions) >= 8  # ~20%

    def test_golden_dataset_has_adversarial(self) -> None:
        questions = [e for e in GOLDEN_DATASET if e.get("category") == "adversarial"]
        assert len(questions) >= 4  # ~10%

    def test_every_entry_has_question_and_ground_truth(self) -> None:
        for entry in GOLDEN_DATASET:
            assert entry.get("question"), f"Missing question in entry: {entry}"
            assert entry.get("ground_truth"), f"Missing ground_truth in: {entry['question'][:50]}"


class TestEvalService:
    def test_get_golden_dataset(self) -> None:
        svc = EvalService()
        dataset = svc.get_golden_dataset()
        assert len(dataset) == 50

    def test_get_dataset_by_category(self) -> None:
        svc = EvalService()
        factoid = svc.get_dataset_by_category("factoid")
        assert all(e.get("category") == "factoid" for e in factoid)
        assert len(factoid) >= 18

    @pytest.mark.asyncio
    async def test_ragas_smoke_test(self) -> None:
        """Verify the eval service runs without errors."""
        svc = EvalService()
        result = await svc.run_ragas_smoke_test()
        assert result["dataset"] == "smoke_test"
        assert result["dataset_size"] == 3
        assert "metrics" in result
        assert "passed" in result
        assert len(result["per_question"]) == 3
        # Smoke test with dummy answers will likely fail thresholds
        # but the service should return without errors
        assert result["passed"] in (True, False)

    @pytest.mark.asyncio
    async def test_run_evaluation_with_custom_answer_fn(self) -> None:
        svc = EvalService()
        dataset = [
            {"question": "What is the capital of France?", "ground_truth": "Paris", "contexts": []},
            {"question": "What color is the sky?", "ground_truth": "Blue", "contexts": []},
        ]

        async def answer_fn(question: str) -> dict:
            return {"answer": "I don't know", "contexts": []}

        result = await svc.run_evaluation(
            answer_fn=answer_fn,
            dataset=dataset,
            dataset_name="custom_test",
        )
        assert result["dataset"] == "custom_test"
        assert result["dataset_size"] == 2
        assert "metrics" in result
        assert len(result["per_question"]) == 2

    @pytest.mark.asyncio
    async def test_run_evaluation_handles_answer_error(self) -> None:
        svc = EvalService()
        dataset = [
            {"question": "What is X?", "ground_truth": "Y", "contexts": []},
        ]

        async def failing_fn(question: str) -> dict:
            msg = "Simulated failure"
            raise RuntimeError(msg)

        result = await svc.run_evaluation(
            answer_fn=failing_fn,
            dataset=dataset,
        )
        # Should not crash — errors are caught per-question
        assert result["dataset_size"] == 1
        assert len(result["per_question"]) == 1
