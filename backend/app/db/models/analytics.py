"""Analytics and usage tracking models."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Column, DateTime, ForeignKey, Text, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlmodel import Field, SQLModel


class SearchQueryLog(SQLModel, table=True):
    """Tracks user queries for analytics and gap detection."""

    __tablename__ = "search_query_logs"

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
    user_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True),
    )
    query_text: str = Field(sa_column=Column(Text, nullable=False))
    result_count: int = Field(default=0)
    response_time_ms: int | None = Field(default=None)
    token_count: int | None = Field(default=None)
    has_answer: bool = Field(default=True)
    user_feedback: str | None = Field(default=None, max_length=20)
    created_at: datetime = Field(
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now(), "nullable": False},
    )

    def __repr__(self) -> str:
        return f"<SearchQueryLog(id={self.id}, org={self.organization_id}, results={self.result_count})>"


class AnalyticsEvent(SQLModel, table=True):
    """Generic event for dashboards and analytics."""

    __tablename__ = "analytics_events"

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
    event_type: str = Field(max_length=100)
    actor_user_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True),
    )
    properties: dict[str, Any] = Field(default={}, sa_column=Column(Text, default="{}"))
    created_at: datetime = Field(
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now(), "nullable": False},
    )

    def __repr__(self) -> str:
        return f"<AnalyticsEvent(id={self.id}, type={self.event_type}, org={self.organization_id})>"


class OnboardingPath(SQLModel, table=True):
    """Generated learning path for new hires."""

    __tablename__ = "onboarding_paths"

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
    created_for_user_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True),
    )
    role: str | None = Field(default=None, max_length=100)
    steps: list[dict[str, Any]] = Field(default=[], sa_column=Column(Text, default="[]"))
    generated_at: datetime = Field(
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now(), "nullable": False},
    )
    completed_steps: int = Field(default=0)
    is_completed: bool = Field(default=False)
    created_at: datetime = Field(
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now(), "nullable": False},
    )

    def __repr__(self) -> str:
        return f"<OnboardingPath(id={self.id}, role={self.role}, completed={self.is_completed})>"
