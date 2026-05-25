"""Base connector interface for all external service integrations."""

from __future__ import annotations

import abc
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID


@dataclass
class ConnectorAuthResult:
    """Result of an OAuth authorization flow."""

    access_token: str
    refresh_token: str | None = None
    expires_at: datetime | None = None
    raw_response: dict[str, Any] | None = None


@dataclass
class SyncResult:
    """Result of a connector sync operation."""

    items_found: int = 0
    items_processed: int = 0
    items_failed: int = 0
    new_watermark: str | None = None
    errors: list[str] | None = None
    documents: list[ConnectorDocument] | None = None


@dataclass
class ConnectorDocument:
    """Normalized document from any connector source."""

    external_id: str
    title: str
    content: str
    content_type: str  # markdown|text|html|code|structured
    external_url: str | None = None
    author_name: str | None = None
    author_email: str | None = None
    source_created_at: datetime | None = None
    source_updated_at: datetime | None = None
    language: str | None = None
    metadata: dict[str, Any] | None = None


class PaginatedResult(Protocol):
    """Protocol for paginated API responses."""

    items: list[ConnectorDocument]
    next_cursor: str | None
    has_more: bool


class BaseConnector(abc.ABC):
    """Abstract base for all connectors.

    Subclasses must implement all abstract methods. Each connector handles:
    1. OAuth flow (authorize URL generation + token exchange)
    2. Delta sync (fetch only changed items since last watermark)
    3. Full sync (fetch all items)
    4. Webhook event processing (if applicable)
    """

    def __init__(self, connector_id: UUID, organization_id: UUID, config: dict[str, Any]) -> None:
        self.connector_id = connector_id
        self.organization_id = organization_id
        self.config = config

    # --- OAuth ---

    @abc.abstractmethod
    def get_authorization_url(self, redirect_uri: str, state: str) -> str:
        """Generate the OAuth authorization URL."""

    @abc.abstractmethod
    async def exchange_code(self, code: str, redirect_uri: str) -> ConnectorAuthResult:
        """Exchange authorization code for tokens."""

    @abc.abstractmethod
    async def refresh_access_token(self, refresh_token: str) -> ConnectorAuthResult:
        """Refresh an expired access token."""

    # --- Sync ---

    @abc.abstractmethod
    async def full_sync(self, access_token: str) -> SyncResult:
        """Fetch all items from the source."""

    @abc.abstractmethod
    async def incremental_sync(self, access_token: str, watermark: str | None) -> SyncResult:
        """Fetch only items changed since the given watermark."""

    # --- Webhooks ---

    @abc.abstractmethod
    async def process_webhook(self, payload: dict[str, Any], headers: dict[str, str]) -> SyncResult:
        """Process an incoming webhook event from the source."""

    @abc.abstractmethod
    def verify_webhook_signature(self, payload: bytes, signature: str, secret: str) -> bool:
        """Verify HMAC or other signature on incoming webhook."""

    # --- Utility ---

    @property
    @abc.abstractmethod
    def connector_type(self) -> str:
        """Return the connector type identifier."""

    @property
    @abc.abstractmethod
    def rate_limit_config(self) -> dict[str, Any]:
        """Return rate limit configuration: {requests_per_second, max_retries, backoff_base}."""

    @staticmethod
    @abc.abstractmethod
    def default_config() -> dict[str, Any]:
        """Return default connector-specific configuration."""
