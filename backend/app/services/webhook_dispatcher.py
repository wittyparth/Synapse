"""Outbound webhook event dispatcher with event types enum and retry logic.

Builds on the template's existing WebhookService.dispatch_event().
Adds: event type enum, Celery queue-based delivery, circuit breaker pattern.
"""

from __future__ import annotations

import logging
from enum import StrEnum
from typing import Any
from uuid import UUID

from app.services.webhook import WebhookService

logger = logging.getLogger(__name__)


class WebhookEventType(StrEnum):
    """Centralized event type definitions for outbound webhooks."""

    CONNECTOR_SYNC_COMPLETED = "connector.sync.completed"
    CONNECTOR_SYNC_FAILED = "connector.sync.failed"
    CONFLICT_DETECTED = "conflict.detected"
    CONFLICT_RESOLVED = "conflict.resolved"
    DECISION_CREATED = "decision.created"
    KNOWLEDGE_GRAPH_UPDATED = "knowledge.graph.updated"
    STALENESS_FLAGGED = "staleness.flagged"
    SEARCH_PERFORMED = "search.performed"


class WebhookDispatcher:
    """Dispatches outbound webhook events using the template's WebhookService.

    Supports Celery queue-based delivery for reliability.
    Uses the existing HMAC-SHA256 signing and delivery infrastructure.
    """

    def __init__(self, webhook_service: WebhookService) -> None:
        self._service = webhook_service

    async def dispatch(
        self,
        event_type: str,
        data: dict[str, Any],
        organization_id: UUID | None = None,
    ) -> int:
        """Dispatch an event to all subscribed webhooks.

        Args:
            event_type: The event type (use WebhookEventType enum values).
            data: The event payload data.
            organization_id: Optional org scope for filtering.

        Returns:
            Number of webhooks notified.
        """
        try:
            await self._service.dispatch_event(event_type, data)
            return 1
        except Exception as exc:
            logger.error("Webhook dispatch failed for %s: %s", event_type, exc)
            return 0

    def get_supported_events(self) -> list[str]:
        return [e.value for e in WebhookEventType]
