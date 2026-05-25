"""Organization and membership models for multi-tenant support."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import Column, DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlmodel import Field, Relationship, SQLModel

from app.db.base import TimestampMixin


class OrganizationMemberRole(StrEnum):
    """Organization member role hierarchy."""

    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"
    VIEWER = "viewer"


class Organization(TimestampMixin, SQLModel, table=True):
    """Multi-tenant organization."""

    __tablename__ = "organizations"

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        sa_column=Column(PG_UUID(as_uuid=True), primary_key=True),
    )
    name: str = Field(max_length=255)
    slug: str = Field(sa_column=Column(String(255), unique=True, index=True, nullable=False))
    is_personal: bool = Field(default=False)
    created_by_user_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True),
    )
    stripe_customer_id: str | None = Field(default=None, max_length=255)
    subscription_tier: str = Field(default="free", max_length=50)
    credits_balance: int = Field(default=0)
    settings: dict[str, Any] = Field(default={}, sa_column=Column(Text, default="{}"))

    members: list["OrganizationMember"] = Relationship(back_populates="organization")

    def __repr__(self) -> str:
        return f"<Organization(id={self.id}, name={self.name}, slug={self.slug})>"


class OrganizationMember(TimestampMixin, SQLModel, table=True):
    """Membership linking users to organizations."""

    __tablename__ = "organization_members"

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
    user_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        )
    )
    role: str = Field(default=OrganizationMemberRole.MEMBER.value, max_length=50)
    joined_at: datetime = Field(
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now(), "nullable": False},
    )

    organization: Organization = Relationship(back_populates="members")

    def __repr__(self) -> str:
        return f"<OrganizationMember(org={self.organization_id}, user={self.user_id}, role={self.role})>"
