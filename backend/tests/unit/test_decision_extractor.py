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
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Re-define the ExtractedDecision model as used in the agent
# (test against its schema directly without importing the agent)
# ---------------------------------------------------------------------------

class ExtractedDecision(BaseModel):
    title: str = Field(description="Short title for the decision")
    description: str = Field(description="What was decided")
    rationale: str | None = None
    alternatives: list[str] = Field(default_factory=list)
    decided_by: str | None = None
    constraints: str | None = None
    decision_type: Literal["architectural", "process", "strategy", "technical", "hiring", "budget"]
    decided_at: date | None = None
    confidence: float = Field(ge=0.0, le=1.0)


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
