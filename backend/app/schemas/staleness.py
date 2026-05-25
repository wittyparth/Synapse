"""Staleness detection schemas."""

from datetime import datetime
from uuid import UUID

from pydantic import Field

from app.schemas.base import BaseSchema, TimestampSchema

# --- StalenessReview ---


class StalenessReviewBase(BaseSchema):
    """Base staleness review schema."""

    resource_type: str = Field(max_length=20)
    resource_id: UUID
    resource_title: str | None = Field(default=None, max_length=512)
    staleness_score: float | None = None
    status: str = Field(default="pending_review", max_length=20)


class StalenessReviewCreate(StalenessReviewBase):
    """Schema for creating a staleness review."""

    organization_id: UUID


class StalenessReviewUpdate(BaseSchema):
    """Schema for updating a staleness review."""

    resource_type: str | None = Field(default=None, max_length=20)
    resource_id: UUID | None = None
    resource_title: str | None = Field(default=None, max_length=512)
    staleness_score: float | None = None
    status: str | None = Field(default=None, max_length=20)
    has_contradiction: bool | None = None
    contradiction_summary: str | None = None
    review_note: str | None = None


class StalenessReviewRead(StalenessReviewBase, TimestampSchema):
    """Schema for reading a staleness review."""

    id: UUID
    organization_id: UUID
    age_days: int | None = None
    last_updated_at: datetime | None = None
    has_contradiction: bool = False
    contradiction_with_id: UUID | None = None
    contradiction_summary: str | None = None
    assigned_to_user_id: UUID | None = None
    reviewed_by_user_id: UUID | None = None
    reviewed_at: datetime | None = None
    review_note: str | None = None
