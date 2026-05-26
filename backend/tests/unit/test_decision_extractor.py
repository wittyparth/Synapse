"""Unit tests for DecisionExtractorAgent — structured output validation.

Tests:
- Structured output model validation
- Confidence scoring bounds
- KG linking of decided_by field
- Deduplication logic
"""

from __future__ import annotations

import json
from datetime import date
from typing import Literal
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession


# ---------------------------------------------------------------------------
# Import the ExtractedDecision models directly from the agent
# ---------------------------------------------------------------------------

from app.services.agents.decision_extractor import ExtractedDecision, ExtractedDecisionOption


# ---------------------------------------------------------------------------
# Tests for ExtractedDecision schema validation
# ---------------------------------------------------------------------------

def test_extracted_decision_valid():
    """ExtractedDecision validates correctly for all decision types."""
    for dtype in ["architectural", "process", "strategy", "technical", "hiring", "budget"]:
        d = ExtractedDecision(
            title="Test Decision",
            description="We decided to do X",
            decision_type=dtype,
            confidence=0.85,
        )
        assert d.decision_type == dtype
        assert d.confidence == pytest.approx(0.85)
        assert d.alternatives == []


def test_extracted_decision_confidence_bounds():
    """confidence must be between 0.0 and 1.0."""
    with pytest.raises(Exception):
        ExtractedDecision(
            title="Bad",
            description="Bad decision",
            decision_type="technical",
            confidence=1.5,  # Out of range
        )

    with pytest.raises(Exception):
        ExtractedDecision(
            title="Bad",
            description="Bad decision",
            decision_type="technical",
            confidence=-0.1,  # Out of range
        )

    # Edge values should be valid
    d_min = ExtractedDecision(title="T", description="D", decision_type="process", confidence=0.0)
    d_max = ExtractedDecision(title="T", description="D", decision_type="process", confidence=1.0)
    assert d_min.confidence == 0.0
    assert d_max.confidence == 1.0


def test_extracted_decision_invalid_type():
    """decision_type must be one of the allowed literals."""
    with pytest.raises(Exception):
        ExtractedDecision(
            title="Bad",
            description="Bad",
            decision_type="invalid_type",  # Not in Literal
            confidence=0.5,
        )


def test_extracted_decision_optional_fields():
    """Optional fields default to None or empty list."""
    d = ExtractedDecision(
        title="Test",
        description="We chose Python",
        decision_type="technical",
        confidence=0.9,
    )
    assert d.rationale is None
    assert d.alternatives == []
    assert d.decided_by is None
    assert d.constraints is None
    assert d.decided_at is None


def test_extracted_decision_with_all_fields():
    """ExtractedDecision can be constructed with all fields populated."""
    d = ExtractedDecision(
        title="Use PostgreSQL",
        description="We chose PostgreSQL over MongoDB for ACID compliance",
        rationale="ACID transactions are critical for financial data",
        alternatives=["MongoDB", "MySQL"],
        decided_by="Engineering Lead",
        constraints="Must support our existing ORM setup",
        decision_type="architectural",
        decided_at=date(2024, 3, 15),
        confidence=0.95,
    )
    assert d.decided_by == "Engineering Lead"
    assert len(d.alternatives) == 2
    assert d.decided_at == date(2024, 3, 15)


# ---------------------------------------------------------------------------
# Tests for deduplication logic
# ---------------------------------------------------------------------------

def test_deduplication_cosine_similarity():
    """Decisions with similarity > 0.92 should be considered duplicates."""
    DEDUP_THRESHOLD = 0.92

    def is_duplicate(sim: float) -> bool:
        return sim > DEDUP_THRESHOLD

    # Near-identical
    assert is_duplicate(0.95) is True
    assert is_duplicate(0.93) is True

    # Different decisions
    assert is_duplicate(0.88) is False
    assert is_duplicate(0.50) is False

    # Edge case
    assert is_duplicate(0.92) is False  # Must be strictly greater


def test_deduplication_skips_identical_title():
    """Two decisions with the same title within the same org should be checked for dedup."""
    existing_decisions = [
        {"title": "Use PostgreSQL", "description": "Chose PG for ACID"},
        {"title": "Adopt Kubernetes", "description": "Migrating to K8s"},
    ]

    new_title = "Use PostgreSQL"
    candidates = [d for d in existing_decisions if d["title"].lower() == new_title.lower()]

    assert len(candidates) == 1


# ---------------------------------------------------------------------------
# Tests for KG linking
# ---------------------------------------------------------------------------

def test_kg_linking_resolves_entity():
    """decided_by field should be matched to a KG entity."""
    decided_by = "Alice Johnson"
    kg_entities = [
        {"name": "Alice Johnson", "entity_type": "person", "id": str(uuid4())},
        {"name": "Engineering Team", "entity_type": "team", "id": str(uuid4())},
    ]

    matched = next(
        (e for e in kg_entities if e["name"].lower() == decided_by.lower()),
        None
    )
    assert matched is not None
    assert matched["entity_type"] == "person"


def test_kg_linking_no_match_returns_none():
    """If decided_by doesn't match any KG entity, result is None."""
    decided_by = "Unknown Person"
    kg_entities = [
        {"name": "Alice Johnson", "entity_type": "person", "id": str(uuid4())},
    ]

    matched = next(
        (e for e in kg_entities if e["name"].lower() == decided_by.lower()),
        None
    )
    assert matched is None


# ---------------------------------------------------------------------------
# Tests for tag extraction
# ---------------------------------------------------------------------------

def test_tag_extraction_from_description():
    """Tags extracted from description should be stored as a list of strings."""
    description = "We decided to use Kubernetes for container orchestration and cloud deployment"
    keywords = ["kubernetes", "container", "orchestration", "cloud", "deployment"]

    # Simple keyword extraction simulation
    tags = [word for word in keywords if word in description.lower()]
    assert len(tags) >= 3
    assert "kubernetes" in tags


# ---------------------------------------------------------------------------
# Target Level Features Tests
# ---------------------------------------------------------------------------

from app.services.agents.decision_extractor import DecisionExtractorAgent

def test_extracted_decision_option_valid():
    """ExtractedDecisionOption validation works."""
    opt = ExtractedDecisionOption(
        title="PostgreSQL",
        description="Relational database with strict ACID schemas",
        pros=["ACID compliant", "Extremely reliable"],
        cons=["Scaling writes is harder"],
        is_chosen=True
    )
    assert opt.title == "PostgreSQL"
    assert opt.is_chosen is True
    assert "ACID compliant" in opt.pros


@pytest.mark.asyncio
async def test_agent_extract_structured_options_and_confidence() -> None:
    """Agent extracts decisions with options, related entities, timeline and adjusted confidence."""
    mock_llm = AsyncMock()
    mock_llm.invoke = AsyncMock(
        return_value=json.dumps({
            "decisions": [
                {
                    "title": "Use PostgreSQL",
                    "description": "We chose PostgreSQL for ACID safety.",
                    "rationale": "Financial operations require strict consistency.",
                    "decision_type": "architectural",
                    "decided_by": "Engineering Lead",
                    "related_entities": ["PostgreSQL", "LedgerService"],
                    "decided_at": "2026-05-26",
                    "effective_at": "2026-06-01",
                    "confidence": 0.8,
                    "options": [
                        {
                            "title": "PostgreSQL",
                            "description": "Relational",
                            "pros": ["ACID"],
                            "cons": ["harder scale"],
                            "is_chosen": True
                        },
                        {
                            "title": "MongoDB",
                            "description": "NoSQL document",
                            "pros": ["easier scale"],
                            "cons": ["no native multi-doc ACID"],
                            "is_chosen": False
                        }
                    ],
                    "tags": ["database", "backend"]
                }
            ]
        })
    )

    # Mock DB Session
    db = AsyncMock(spec=AsyncSession)
    
    # Mock return values for DB check duplicate
    mock_execute_res = MagicMock()
    mock_execute_res.scalars.return_value.all = MagicMock(return_value=[])
    db.execute = AsyncMock(return_value=mock_execute_res)

    # Mock _link_entity to match "Engineering Lead" to lead_uuid, "PostgreSQL" to pg_uuid, and "LedgerService" to ledger_uuid
    lead_uuid = uuid4()
    pg_uuid = uuid4()
    ledger_uuid = uuid4()

    # We patch the _link_entity method on DecisionExtractorAgent instance to return mock entity IDs
    agent = DecisionExtractorAgent(llm=mock_llm, db_session=db)
    
    async def mock_link_entity(name: str, org_id: UUID) -> UUID | None:
        if name == "Engineering Lead":
            return lead_uuid
        if name == "PostgreSQL":
            return pg_uuid
        if name == "LedgerService":
            return ledger_uuid
        return None

    agent._link_entity = mock_link_entity

    # Mock decision_repo.create and create_option
    mock_decision_record = MagicMock()
    mock_decision_record.id = uuid4()
    mock_decision_record.title = "Use PostgreSQL"
    mock_decision_record.decision_type = "architectural"
    mock_decision_record.status = "active"

    with patch("app.repositories.decision.create", return_value=mock_decision_record) as mock_create, \
         patch("app.repositories.decision.create_option") as mock_create_option:
        
        doc_id = uuid4()
        org_id = uuid4()
        
        results = await agent.extract(
            content="Some text with decision details.",
            source_doc_id=doc_id,
            organization_id=org_id
        )

        assert len(results) == 1
        res = results[0]
        
        assert res["title"] == "Use PostgreSQL"
        assert res["decided_by_entity_id"] == str(lead_uuid)
        assert res["effective_at"] == "2026-06-01"
        assert res["decided_at"] == "2026-05-26"
        
        # Verify that create was called with correct parameters, including related_entity_ids and effective_at
        mock_create.assert_called_once()
        kwargs = mock_create.call_args[1]
        
        assert kwargs["organization_id"] == org_id
        assert kwargs["title"] == "Use PostgreSQL"
        assert kwargs["decided_by_entity_id"] == lead_uuid
        assert kwargs["effective_at"] == date(2026, 6, 1)
        assert kwargs["related_entity_ids"] == [str(pg_uuid), str(ledger_uuid)]
        
        # Confidence score adjusted: 0.8 (base) + 0.05 (decided_by linked) + 0.04 (2 linked entities) + 0.02 (rationale) + 0.03 (options) = 0.94
        assert kwargs["extraction_confidence"] == pytest.approx(0.94)

        # Verify that options were created with pros, cons and is_chosen status
        assert mock_create_option.call_count == 2
        calls = mock_create_option.call_args_list
        
        # Call 1 (PostgreSQL)
        kwargs_opt1 = calls[0][1]
        assert kwargs_opt1["title"] == "PostgreSQL"
        assert kwargs_opt1["pros"] == ["ACID"]
        assert kwargs_opt1["is_chosen"] is True
        
        # Call 2 (MongoDB)
        kwargs_opt2 = calls[1][1]
        assert kwargs_opt2["title"] == "MongoDB"
        assert kwargs_opt2["cons"] == ["no native multi-doc ACID"]
        assert kwargs_opt2["is_chosen"] is False
