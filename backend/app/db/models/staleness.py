"""Staleness detection model for tracking outdated knowledge."""

import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, Float, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlmodel import Field, SQLModel

from app.db.base import TimestampMixin


class StalenessReview(TimestampMixin, SQLModel, table=True):
    """Documents, decisions, or entities flagged as stale."""

    __tablename__ = "staleness_reviews"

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
    # What's stale
    resource_type: str = Field(max_length=20)  # document|decision|entity
    resource_id: uuid.UUID = Field(
        sa_column=Column(PG_UUID(as_uuid=True), nullable=False),
    )
    resource_title: str | None = Field(default=None, max_length=512)
    # Staleness metrics
    age_days: int | None = Field(default=None)
    last_updated_at: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True), sa_column_kwargs={"nullable": True}
    )
    staleness_score: float | None = Field(default=None, sa_type=Float)  # 0-1, higher = more stale
    # Contradiction with newer info
    has_contradiction: bool = Field(default=False)
    contradiction_with_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(PG_UUID(as_uuid=True), nullable=True),
    )
    contradiction_summary: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    # Review queue
    status: str = Field(
        default="pending_review", max_length=20
    )  # pending_review|reviewed_keep|reviewed_archive|auto_archived
    assigned_to_user_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True),
    )
    reviewed_by_user_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True),
    )
    reviewed_at: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True), sa_column_kwargs={"nullable": True}
    )
    review_note: str | None = Field(default=None, sa_column=Column(Text, nullable=True))

    def __repr__(self) -> str:
        return (
            f"<StalenessReview(id={self.id}, resource={self.resource_type}:{self.resource_id}, "
            f"score={self.staleness_score})>"
        )
