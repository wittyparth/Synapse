"""Decision memory schemas."""

from datetime import date, datetime
from uuid import UUID

from pydantic import Field

from app.schemas.base import BaseSchema, TimestampSchema

# --- Decision ---


class DecisionBase(BaseSchema):
    """Base decision schema."""

    title: str = Field(max_length=512)
    description: str | None = None
    context: str | None = None
    decision_type: str | None = Field(default=None, max_length=50)
    status: str = Field(default="active", max_length=20)
    decided_at: date | None = None
    effective_at: date | None = None
    tags: list[str] = Field(default_factory=list)


class DecisionCreate(DecisionBase):
    """Schema for creating a decision."""

    organization_id: UUID | None = None  # Injected by route from OrgID dependency


class DecisionUpdate(BaseSchema):
    """Schema for updating a decision."""

    title: str | None = Field(default=None, max_length=512)
    description: str | None = None
    context: str | None = None
    decision_type: str | None = Field(default=None, max_length=50)
    status: str | None = Field(default=None, max_length=20)
    decided_at: date | None = None
    effective_at: date | None = None
    tags: list[str] | None = None


class DecisionRead(DecisionBase, TimestampSchema):
    """Schema for reading a decision."""

    id: UUID
    organization_id: UUID
    decided_by_user_id: UUID | None = None
    decided_by_entity_id: UUID | None = None
    stakeholders: list = Field(default_factory=list)
    source_document_ids: list = Field(default_factory=list)
    extraction_confidence: float = 1.0
    related_entity_ids: list = Field(default_factory=list)


# --- DecisionOption ---


class DecisionOptionBase(BaseSchema):
    """Base decision option schema."""

    title: str = Field(max_length=512)
    description: str | None = None
    pros: list[str] = Field(default_factory=list)
    cons: list[str] = Field(default_factory=list)
    is_chosen: bool = False
    rank: int | None = None


class DecisionOptionCreate(DecisionOptionBase):
    """Schema for creating a decision option."""

    decision_id: UUID | None = None  # Injected by route from path param


class DecisionOptionUpdate(BaseSchema):
    """Schema for updating a decision option."""

    title: str | None = Field(default=None, max_length=512)
    description: str | None = None
    pros: list[str] | None = None
    cons: list[str] | None = None
    is_chosen: bool | None = None
    rank: int | None = None


class DecisionOptionRead(DecisionOptionBase, TimestampSchema):
    """Schema for reading a decision option."""

    id: UUID
    decision_id: UUID


# --- DecisionOutcome ---


class DecisionOutcomeBase(BaseSchema):
    """Base decision outcome schema."""

    rating: str | None = Field(default=None, max_length=20)
    summary: str | None = None
    evidence: str | None = None


class DecisionOutcomeCreate(DecisionOutcomeBase):
    """Schema for creating a decision outcome."""

    decision_id: UUID | None = None  # Injected by route from path param


class DecisionOutcomeUpdate(BaseSchema):
    """Schema for updating a decision outcome."""

    rating: str | None = Field(default=None, max_length=20)
    summary: str | None = None
    evidence: str | None = None


class DecisionOutcomeRead(DecisionOutcomeBase, TimestampSchema):
    """Schema for reading a decision outcome."""

    id: UUID
    decision_id: UUID
    documented_by_user_id: UUID | None = None
    documented_at: datetime | None = None
