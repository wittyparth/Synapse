"""Connector and sync run schemas."""

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import Field

from app.schemas.base import BaseSchema, TimestampSchema


class ConnectorType(StrEnum):
    """Supported external service connector types."""

    NOTION = "notion"
    CONFLUENCE = "confluence"
    GOOGLE_DRIVE = "google_drive"
    SLACK = "slack"
    GITHUB = "github"
    JIRA = "jira"


class SyncMode(StrEnum):
    """Sync mode for connector runs."""

    FULL = "full"
    INCREMENTAL = "incremental"
    WEBHOOK = "webhook"


class SyncStatus(StrEnum):
    """Status of a connector run."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    PARTIAL = "partial"


# --- Connector ---


class ConnectorBase(BaseSchema):
    """Base connector schema."""

    connector_type: ConnectorType
    display_name: str | None = Field(default=None, max_length=128)
    config: dict[str, Any] = Field(default_factory=dict)
    is_connected: bool = False


class ConnectorCreate(ConnectorBase):
    """Schema for creating a connector."""

    organization_id: UUID


class ConnectorUpdate(BaseSchema):
    """Schema for updating a connector."""

    connector_type: ConnectorType | None = None
    display_name: str | None = Field(default=None, max_length=128)
    config: dict[str, Any] | None = None
    is_connected: bool | None = None


class ConnectorRead(ConnectorBase, TimestampSchema):
    """Schema for reading a connector."""

    id: UUID
    organization_id: UUID
    last_sync_at: datetime | None = None
    last_sync_status: str | None = None
    last_error: str | None = None


# --- ConnectorRun ---


class ConnectorRunBase(BaseSchema):
    """Base connector run schema."""

    sync_mode: SyncMode
    status: SyncStatus


class ConnectorRunCreate(ConnectorRunBase):
    """Schema for creating a connector run."""

    connector_id: UUID
    organization_id: UUID


class ConnectorRunUpdate(BaseSchema):
    """Schema for updating a connector run."""

    sync_mode: SyncMode | None = None
    status: SyncStatus | None = None
    items_found: int | None = None
    items_processed: int | None = None
    items_failed: int | None = None
    error_summary: str | None = None


class ConnectorRunRead(ConnectorRunBase, TimestampSchema):
    """Schema for reading a connector run."""

    id: UUID
    connector_id: UUID
    organization_id: UUID
    items_found: int = 0
    items_processed: int = 0
    items_failed: int = 0
    started_at: datetime | None = None
    completed_at: datetime | None = None
    error_summary: str | None = None
