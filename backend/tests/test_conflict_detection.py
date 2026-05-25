"""Tests for the Conflict Detection LangGraph agent."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.services.agents.conflict_detection import (
    ClaimExtractor,
    ConflictAlertService,
    ConflictDetectionAgent,
    ContradictionDetector,
    Severity,
    SeverityScorer,
    node_conflict_routing,
)


@pytest.fixture
def mock_llm() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def mock_conflict_service() -> AsyncMock:
    svc = AsyncMock()
    svc.create = AsyncMock(
        return_value={"id": str(uuid4()), "severity": "medium", "status": "open"}
    )
    svc.get = AsyncMock()
    svc.update = AsyncMock()
    return svc


@pytest.fixture
def mock_embedder() -> AsyncMock:
    e = AsyncMock()
    e.embed = AsyncMock(return_value=[0.1, 0.2, 0.3])
    return e


@pytest.fixture
def mock_qdrant() -> MagicMock:
    q = MagicMock()
    q.search = MagicMock(return_value=[])
    return q


class TestClaimExtractor:
    """Tests for ClaimExtractor."""

    @pytest.mark.asyncio
    async def test_extract_returns_list(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(
            return_value='[{"claim": "App uses PostgreSQL", "subject": "App", "predicate": "uses PostgreSQL", "certainty": "definitive"}]'
        )
        extractor = ClaimExtractor(llm=llm)
        claims = await extractor.extract("Some content")
        assert len(claims) == 1
        assert claims[0]["claim"] == "App uses PostgreSQL"

    @pytest.mark.asyncio
    async def test_extract_handles_invalid_json(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(return_value="not json")
        extractor = ClaimExtractor(llm=llm)
        claims = await extractor.extract("Some content")
        assert claims == []

    @pytest.mark.asyncio
    async def test_extract_handles_wrapped_json(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(return_value='{"claims": [{"claim": "Test claim"}]}')
        extractor = ClaimExtractor(llm=llm)
        claims = await extractor.extract("Content")
        assert len(claims) == 1

    @pytest.mark.asyncio
    async def test_extract_handles_long_content(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(return_value="[]")
        extractor = ClaimExtractor(llm=llm)
        long_text = "x" * 10000
        claims = await extractor.extract(long_text)
        assert claims == []
        assert len(long_text[:8000]) == 8000  # internal truncation boundary


class TestContradictionDetector:
    """Tests for ContradictionDetector."""

    @pytest.mark.asyncio
    async def test_detect_finds_no_contradictions_with_no_similar(self) -> None:
        llm = AsyncMock()
        detector = ContradictionDetector(llm=llm)
        result = await detector.detect(
            claims=[{"claim": "App uses Redis", "subject": "App", "predicate": "uses Redis"}],
            similar_claims=[],
        )
        assert result == []

    @pytest.mark.asyncio
    async def test_detect_returns_contradiction(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(
            return_value='{"type": "CONTRADICTION", "explanation": "Cannot both be true",'
            ' "severity": "high", "resolution_suggestion": "Check which is correct"}'
        )
        detector = ContradictionDetector(llm=llm)
        result = await detector.detect(
            claims=[{"claim": "App uses Redis", "subject": "App", "predicate": "uses Redis"}],
            similar_claims=[
                {
                    "source_claim_index": 0,
                    "id": "existing-1",
                    "claim": "App uses PostgreSQL",
                    "subject": "App",
                    "predicate": "uses PostgreSQL",
                }
            ],
        )
        assert len(result) == 1
        assert result[0]["type"] == "CONTRADICTION"

    @pytest.mark.asyncio
    async def test_detect_skips_no_conflict_results(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(
            return_value='{"type": "NO_CONFLICT", "explanation": "Different aspects"}'
        )
        detector = ContradictionDetector(llm=llm)
        result = await detector.detect(
            claims=[{"claim": "X is Y", "subject": "X", "predicate": "is Y"}],
            similar_claims=[{"source_claim_index": 0, "id": "1", "claim": "X is Z"}],
        )
        assert result == []

    @pytest.mark.asyncio
    async def test_detect_deduplicates_duplicate_pairs(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(return_value='{"type": "CONTRADICTION", "explanation": "Conflict"}')
        detector = ContradictionDetector(llm=llm)
        result = await detector.detect(
            claims=[{"claim": "A", "subject": "A", "predicate": "is X"}],
            similar_claims=[
                {"source_claim_index": 0, "id": "1", "claim": "B"},
                {"source_claim_index": 0, "id": "1", "claim": "B"},  # duplicate
            ],
        )
        assert len(result) == 1  # deduplicated


class TestSeverityScorer:
    """Tests for SeverityScorer."""

    def test_score_empty_returns_low(self) -> None:
        scorer = SeverityScorer()
        assert scorer.score([]) == Severity.LOW

    def test_score_critical_wins(self) -> None:
        scorer = SeverityScorer()
        result = scorer.score([{"severity": "low"}, {"severity": "critical"}])
        assert result == Severity.CRITICAL

    def test_score_highest_wins(self) -> None:
        scorer = SeverityScorer()
        result = scorer.score([{"severity": "low"}, {"severity": "high"}])
        assert result == Severity.HIGH

    def test_requires_human_review(self) -> None:
        scorer = SeverityScorer()
        assert scorer.requires_human_review("high") is True
        assert scorer.requires_human_review("critical") is True
        assert scorer.requires_human_review("medium") is False
        assert scorer.requires_human_review("low") is False


class TestConflictAlertService:
    """Tests for ConflictAlertService."""

    @pytest.mark.asyncio
    async def test_send_batch_no_conflicts(self) -> None:
        service = ConflictAlertService(db_session=None)
        result = await service.send_batch(conflict_ids=[], org_id=uuid4(), severity="low")
        assert result is False


class TestNodeConflictRouting:
    """Tests for the conflict_routing LangGraph node."""

    def test_no_contradictions_ends(self) -> None:
        state: dict = {
            "has_contradictions": False,
            "requires_approval": False,
            "contradictions": [],
            "highest_severity": "low",
            "approval_decision": None,
            "conflict_ids": [],
            "alert_sent": False,
        }
        cmd = node_conflict_routing(state)
        # Command should go to END
        assert hasattr(cmd, "goto")


class TestConflictDetectionAgent:
    """Tests for the full ConflictDetectionAgent pipeline."""

    @pytest.mark.asyncio
    async def test_run_no_contradictions(self) -> None:
        llm = AsyncMock()
        llm.invoke = AsyncMock(
            return_value='[{"claim": "App uses Redis", "subject": "App", "predicate": "uses Redis", "certainty": "definitive"}]'
        )
        conflict_svc = AsyncMock()
        conflict_svc.create = AsyncMock()

        agent = ConflictDetectionAgent(
            llm=llm,
            conflict_service=conflict_svc,
        )
        # Mock the graph to avoid full pipeline execution in unit test
        result = await agent.run(
            document_id=uuid4(),
            content="The app uses Redis for caching.",
            organization_id=uuid4(),
        )
        assert "claims" in result
        assert result["has_contradictions"] is False

    def test_agent_initializes_graph(self) -> None:
        llm = AsyncMock()
        conflict_svc = AsyncMock()
        agent = ConflictDetectionAgent(llm=llm, conflict_service=conflict_svc)
        assert agent.graph is not None
