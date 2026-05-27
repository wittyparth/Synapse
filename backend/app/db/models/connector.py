"""Connector and sync run models for external service integration."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON as SA_JSON
from sqlalchemy import Column, DateTime, ForeignKey, Text, func, TypeDecorator
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlmodel import Field, SQLModel

from app.db.base import TimestampMixin
from app.services.token_encryption import get_token_encryption_service


class EncryptedText(TypeDecorator):
    """SQLAlchemy TypeDecorator that encrypts text on write and decrypts on read.

    Uses TokenEncryptionService.
    """

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        service = get_token_encryption_service()
        if service.is_encrypted(value):
            return value
        return service.encrypt(value)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        service = get_token_encryption_service()
        if service.is_encrypted(value):
            try:
                return service.decrypt(value)
            except Exception:
                # Fallback to returning original value if decryption fails (e.g. old unencrypted tokens)
                return value
        return value


class ConnectorType(StrEnum):
    """Supported external service connectors."""

    NOTION = "notion"
    CONFLUENCE = "confluence"
    GOOGLE_DRIVE = "google_drive"
    SLACK = "slack"
    GITHUB = "github"
    JIRA = "jira"


class Connector(TimestampMixin, SQLModel, table=True):
    """OAuth credentials and configuration per connector per organization."""

    __tablename__ = "connectors"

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
    connector_type: str = Field(max_length=20)
    display_name: str | None = Field(default=None, max_length=128)
    # OAuth fields
    access_token: str | None = Field(default=None, sa_column=Column(EncryptedText, nullable=True))
    refresh_token: str | None = Field(default=None, sa_column=Column(EncryptedText, nullable=True))
    token_expires_at: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True), sa_column_kwargs={"nullable": True}
    )
    # Connector-specific config
    config: dict[str, Any] = Field(default={}, sa_column=Column(SA_JSON, default={}))
    # Status
    is_connected: bool = Field(default=False)
    last_sync_at: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True), sa_column_kwargs={"nullable": True}
    )
    last_sync_status: str | None = Field(default=None, max_length=20)
    last_error: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    # Rate limiting state
    rate_limit_remaining: int | None = Field(default=None)
    rate_limit_reset_at: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True), sa_column_kwargs={"nullable": True}
    )

    def __repr__(self) -> str:
        return (
            f"<Connector(id={self.id}, type={self.connector_type}, connected={self.is_connected})>"
        )


class ConnectorRun(SQLModel, table=True):
    """Individual sync job for a connector."""

    __tablename__ = "connector_runs"

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        sa_column=Column(PG_UUID(as_uuid=True), primary_key=True),
    )
    connector_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True), ForeignKey("connectors.id", ondelete="CASCADE"), nullable=False
        )
    )
    organization_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        )
    )
    sync_mode: str = Field(max_length=20)  # full|incremental|webhook
    status: str = Field(max_length=20)  # pending|running|completed|failed|partial
    items_found: int = Field(default=0)
    items_processed: int = Field(default=0)
    items_failed: int = Field(default=0)
    started_at: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True), sa_column_kwargs={"nullable": True}
    )
    completed_at: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True), sa_column_kwargs={"nullable": True}
    )
    error_summary: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    details: dict[str, Any] = Field(default={}, sa_column=Column(SA_JSON, default={}))
    created_at: datetime = Field(
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now(), "nullable": False},
    )

    def __repr__(self) -> str:
        return f"<ConnectorRun(id={self.id}, connector={self.connector_id}, status={self.status})>"
