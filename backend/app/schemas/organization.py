"""Organization and membership schemas."""

from enum import StrEnum
from uuid import UUID

from pydantic import Field

from app.schemas.base import BaseSchema, TimestampSchema


class OrganizationMemberRole(StrEnum):
    """Organization member role enumeration."""

    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"
    VIEWER = "viewer"


# --- Organization ---


class OrganizationBase(BaseSchema):
    """Base organization schema."""

    name: str = Field(max_length=255)
    slug: str = Field(max_length=255)
    is_personal: bool = False
    subscription_tier: str = Field(default="free", max_length=50)


class OrganizationCreate(OrganizationBase):
    """Schema for creating an organization."""


class OrganizationUpdate(BaseSchema):
    """Schema for updating an organization."""

    name: str | None = Field(default=None, max_length=255)
    slug: str | None = Field(default=None, max_length=255)
    is_personal: bool | None = None
    subscription_tier: str | None = Field(default=None, max_length=50)


class OrganizationRead(OrganizationBase, TimestampSchema):
    """Schema for reading an organization."""

    id: UUID
    stripe_customer_id: str | None = None
    credits_balance: int = 0


# --- OrganizationMember ---


class OrganizationMemberBase(BaseSchema):
    """Base organization member schema."""

    role: OrganizationMemberRole = OrganizationMemberRole.MEMBER


class OrganizationMemberCreate(OrganizationMemberBase):
    """Schema for creating an organization member."""

    organization_id: UUID
    user_id: UUID


class OrganizationMemberUpdate(BaseSchema):
    """Schema for updating an organization member."""

    role: OrganizationMemberRole | None = None


class OrganizationMemberRead(OrganizationMemberBase, TimestampSchema):
    """Schema for reading an organization member."""

    id: UUID
    organization_id: UUID
    user_id: UUID
