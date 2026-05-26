"""Analytics and usage tracking schemas."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import Field

from app.schemas.base import BaseSchema, TimestampSchema

# --- SearchQueryLog ---


class SearchQueryLogBase(BaseSchema):
    """Base search query log schema."""

    query_text: str
    result_count: int = 0
    response_time_ms: int | None = None
    has_answer: bool = True
    user_feedback: str | None = Field(default=None, max_length=20)


class SearchQueryLogCreate(SearchQueryLogBase):
    """Schema for creating a search query log."""

    organization_id: UUID


class SearchQueryLogUpdate(BaseSchema):
    """Schema for updating a search query log."""

    query_text: str | None = None
    result_count: int | None = None
    response_time_ms: int | None = None
    has_answer: bool | None = None
    user_feedback: str | None = Field(default=None, max_length=20)


class SearchQueryLogRead(SearchQueryLogBase, TimestampSchema):
    """Schema for reading a search query log."""

    id: UUID
    organization_id: UUID
    user_id: UUID | None = None
    token_count: int | None = None


# --- AnalyticsEvent ---


class AnalyticsEventBase(BaseSchema):
    """Base analytics event schema."""

    event_type: str = Field(max_length=100)
    properties: dict[str, Any] = Field(default_factory=dict)


class AnalyticsEventCreate(AnalyticsEventBase):
    """Schema for creating an analytics event."""

    organization_id: UUID


class AnalyticsEventUpdate(BaseSchema):
    """Schema for updating an analytics event."""

    event_type: str | None = Field(default=None, max_length=100)
    properties: dict[str, Any] | None = None


class AnalyticsEventRead(AnalyticsEventBase, TimestampSchema):
    """Schema for reading an analytics event."""

    id: UUID
    organization_id: UUID
    actor_user_id: UUID | None = None


# --- OnboardingPath ---


class OnboardingPathBase(BaseSchema):
    """Base onboarding path schema."""

    role: str | None = Field(default=None, max_length=100)
    steps: list = Field(default_factory=list)
    is_completed: bool = False


class OnboardingPathCreate(OnboardingPathBase):
    """Schema for creating an onboarding path."""

    organization_id: UUID


class OnboardingPathUpdate(BaseSchema):
    """Schema for updating an onboarding path."""

    role: str | None = Field(default=None, max_length=100)
    steps: list | None = None
    is_completed: bool | None = None
    completed_steps: int | None = None


class OnboardingPathRead(OnboardingPathBase, TimestampSchema):
    """Schema for reading an onboarding path."""

    id: UUID
    organization_id: UUID
    created_for_user_id: UUID | None = None
    generated_at: datetime | None = None
    completed_steps: int = 0


class OnboardingAskRequest(BaseSchema):
    """Schema for onboarding Q&A requests."""

    question: str
