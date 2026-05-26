"""Pydantic state models for the Synapse reasoning agent system."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Research Agent Models
# ---------------------------------------------------------------------------


class RetrievedDocument(BaseModel):
    """A single document retrieved from vector search."""

    content: str
    score: float
    title: str = ""
    source_type: str = "unknown"
    source_id: str = ""
    doc_id: str = ""


class GraphEntityRef(BaseModel):
    """Entity reference from the knowledge graph."""

    id: str
    name: str
    entity_type: str
    description: str = ""
    neighbors: list[GraphEntityRef] = Field(default_factory=list)


class DecisionRef(BaseModel):
    """Decision record from the decision store."""

    id: str
    title: str
    description: str = ""
    status: str = ""
    outcome: str | None = None
    confidence: float = 1.0


class Source(BaseModel):
    """Attribution source for a piece of information."""

    kind: str  # "document" | "graph_entity" | "decision"
    id: str
    title: str = ""
    excerpt: str = ""
    relevance_score: float = 0.0


@dataclass
class ResearchState:
    """Mutable state for the research agent graph.

    Uses a dataclass (not Pydantic) because LangGraph's StateGraph
    works cleanly with frozen dataclasses + field-level defaults.
    """

    query: str
    org_id: UUID
    documents: list[RetrievedDocument] = field(default_factory=list)
    graph_entities: list[GraphEntityRef] = field(default_factory=list)
    decisions: list[DecisionRef] = field(default_factory=list)
    research_draft: str | None = None
    reflection: str | None = None
    iteration: int = 0
    max_iterations: int = 3
    sources: list[Source] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Critic Agent Models
# ---------------------------------------------------------------------------


class VerifiedClaim(BaseModel):
    """A single claim extracted from the research draft with verification."""

    claim: str
    supported: bool
    confidence: float = Field(ge=0.0, le=1.0)
    sources: list[str] = Field(default_factory=list)
    gap: str | None = None


class Contradiction(BaseModel):
    """A detected contradiction between sources."""

    topic: str
    claim_a: str
    source_a: str
    claim_b: str
    source_b: str
    severity: str = "medium"  # "low" | "medium" | "high"


class KnowledgeGap(BaseModel):
    """A gap in the available information."""

    topic: str
    question: str = ""
    severity: str = "medium"

    def to_prompt_fragment(self) -> str:
        return f"[KNOWLEDGE GAP: {self.topic} — {self.question}]"


class CriticOutput(BaseModel):
    """Structured output from the critic agent."""

    verified_claims: list[VerifiedClaim] = Field(default_factory=list)
    contradictions: list[Contradiction] = Field(default_factory=list)
    knowledge_gaps: list[KnowledgeGap] = Field(default_factory=list)
    overall_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    summary: str = ""


# ---------------------------------------------------------------------------
# Synthesis Agent Models
# ---------------------------------------------------------------------------


class AnswerSegment(BaseModel):
    """A segment of the final answer with attribution."""

    text: str
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    sources: list[str] = Field(default_factory=list)


class SynthesisOutput(BaseModel):
    """Final structured answer from the synthesis agent."""

    answer: str
    segments: list[AnswerSegment] = Field(default_factory=list)
    overall_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    knowledge_gaps: list[KnowledgeGap] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    entities: list[dict[str, Any]] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Streaming Event Models
# ---------------------------------------------------------------------------


class StreamEvent(BaseModel):
    """Event yielded during streaming response."""

    type: str  # "token" | "research_progress" | "critic_progress" | "citations" | "done"
    data: Any


# ---------------------------------------------------------------------------
# Proactive Mining Models
# ---------------------------------------------------------------------------


class KnowledgeGapReport(BaseModel):
    """A knowledge gap discovered during background mining."""

    org_id: UUID
    query: str
    missing_topics: list[str] = Field(default_factory=list)
    suggested_sources: list[str] = Field(default_factory=list)
    frequency: int = 1


class EmergingContradiction(BaseModel):
    """A contradiction detected across sources during background mining."""

    org_id: UUID
    topic: str
    sources: list[str] = Field(default_factory=list)
    conflicting_claims: list[str] = Field(default_factory=list)
    severity: str = "medium"
