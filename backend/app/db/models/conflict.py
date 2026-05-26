"""Conflict detection models for contradiction tracking."""

import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, Float, ForeignKey, Text, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlmodel import Field, SQLModel

from app.db.base import TimestampMixin


class Conflict(TimestampMixin, SQLModel, table=True):
    """Automatically detected contradiction between knowledge sources."""

    __tablename__ = "conflicts"

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        sa_column=Column(PG_UUID(as_uuid=True), primary_key=True),
    )
    organization_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        )
    )
    # Conflict details
    title: str | None = Field(default=None, max_length=512)
    description: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    severity: str = Field(default="medium", max_length=20)  # low|medium|high|critical
    status: str = Field(
        default="open", max_length=20
    )  # open|acknowledged|resolved|dismissed|false_positive
    # Sources of contradiction
    source_a_type: str | None = Field(default=None, max_length=20)  # decision|document|entity
    source_a_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(PG_UUID(as_uuid=True), nullable=True),
    )
    source_a_excerpt: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    source_b_type: str | None = Field(default=None, max_length=20)
    source_b_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(PG_UUID(as_uuid=True), nullable=True),
    )
    source_b_excerpt: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    # Detection
    detection_method: str | None = Field(default=None, max_length=50)  # agent|rule_based
    detection_confidence: float | None = Field(default=None, sa_type=Float)
    detection_context: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    # Resolution
    resolved_by_user_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True),
    )
    resolved_at: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True), sa_column_kwargs={"nullable": True}
    )
    resolution_note: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    resolution_type: str | None = Field(
        default=None, max_length=50
    )  # source_a_correct|source_b_correct|both_applicable_different_context|newer_wins|stale

    def __repr__(self) -> str:
        return f"<Conflict(id={self.id}, severity={self.severity}, status={self.status})>"


class ConflictEvidence(SQLModel, table=True):
    """Supporting evidence for a detected conflict."""

    __tablename__ = "conflict_evidences"

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        sa_column=Column(PG_UUID(as_uuid=True), primary_key=True),
    )
    conflict_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True), ForeignKey("conflicts.id", ondelete="CASCADE"), nullable=False
        )
    )
    evidence_type: str | None = Field(
        default=None, max_length=50
    )  # document|decision|entity|user_feedback
    evidence_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(PG_UUID(as_uuid=True), nullable=True),
    )
    relevance_score: float | None = Field(default=None, sa_type=Float)
    excerpt: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    created_at: datetime = Field(
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now(), "nullable": False},
    )

    def __repr__(self) -> str:
        return f"<ConflictEvidence(id={self.id}, conflict={self.conflict_id}, type={self.evidence_type})>"


class ExtractedClaim(TimestampMixin, SQLModel, table=True):
    """A claim extracted from a document, used for conflict/contradiction detection."""

    __tablename__ = "extracted_claims"

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        sa_column=Column(PG_UUID(as_uuid=True), primary_key=True),
    )
    organization_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    document_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("unified_documents.id", ondelete="CASCADE"),
            nullable=True,
            index=True,
        )
    )
    claim_text: str = Field(sa_column=Column(Text, nullable=False))
    subject: str | None = Field(default=None, max_length=512)
    predicate: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    certainty: str | None = Field(default="definitive", max_length=20)  # definitive|tentative|ambiguous
    vector_point_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(PG_UUID(as_uuid=True), nullable=True),
    )

    def __repr__(self) -> str:
        return f"<ExtractedClaim(id={self.id}, org={self.organization_id}, document={self.document_id})>"

