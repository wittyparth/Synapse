"""Conflict detection schemas."""

from datetime import datetime
from uuid import UUID

from pydantic import Field

from app.schemas.base import BaseSchema, TimestampSchema

# --- Conflict ---


class ConflictBase(BaseSchema):
    """Base conflict schema."""

    title: str | None = Field(default=None, max_length=512)
    description: str | None = None
    severity: str = Field(default="medium", max_length=20)
    status: str = Field(default="open", max_length=20)
    source_a_type: str | None = Field(default=None, max_length=20)
    source_a_id: UUID | None = None
    source_b_type: str | None = Field(default=None, max_length=20)
    source_b_id: UUID | None = None
    detection_method: str | None = Field(default=None, max_length=50)


class ConflictCreate(ConflictBase):
    """Schema for creating a conflict."""

    organization_id: UUID


class ConflictUpdate(BaseSchema):
    """Schema for updating a conflict."""

    title: str | None = Field(default=None, max_length=512)
    description: str | None = None
    severity: str | None = Field(default=None, max_length=20)
    status: str | None = Field(default=None, max_length=20)
    source_a_type: str | None = Field(default=None, max_length=20)
    source_a_id: UUID | None = None
    source_b_type: str | None = Field(default=None, max_length=20)
    source_b_id: UUID | None = None
    detection_method: str | None = Field(default=None, max_length=50)
    resolution_note: str | None = None
    resolution_type: str | None = Field(default=None, max_length=50)


class ConflictRead(ConflictBase, TimestampSchema):
    """Schema for reading a conflict."""

    id: UUID
    organization_id: UUID
    source_a_excerpt: str | None = None
    source_b_excerpt: str | None = None
    detection_confidence: float | None = None
    detection_context: str | None = None
    resolved_by_user_id: UUID | None = None
    resolved_at: datetime | None = None
    resolution_note: str | None = None
    resolution_type: str | None = None


# --- ConflictEvidence ---


class ConflictEvidenceBase(BaseSchema):
    """Base conflict evidence schema."""

    evidence_type: str | None = Field(default=None, max_length=50)
    evidence_id: UUID | None = None
    relevance_score: float | None = None
    excerpt: str | None = None


class ConflictEvidenceCreate(ConflictEvidenceBase):
    """Schema for creating conflict evidence."""

    conflict_id: UUID


class ConflictEvidenceUpdate(BaseSchema):
    """Schema for updating conflict evidence."""

    evidence_type: str | None = Field(default=None, max_length=50)
    evidence_id: UUID | None = None
    relevance_score: float | None = None
    excerpt: str | None = None


class ConflictEvidenceRead(ConflictEvidenceBase, TimestampSchema):
    """Schema for reading conflict evidence."""

    id: UUID
    conflict_id: UUID
