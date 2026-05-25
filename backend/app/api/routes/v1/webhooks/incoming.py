"""Incoming webhook receiver endpoints for external service integrations."""

from __future__ import annotations

import json
import logging
from typing import Any, cast

from fastapi import APIRouter, Request, status
from sqlalchemy import ColumnElement, select

from app.api.deps import DBSession
from app.core.exceptions import AuthenticationError, BadRequestError, NotFoundError
from app.db.models.connector import Connector
from app.services.connector_service import ConnectorService
from app.worker.celery_app import celery_app

logger = logging.getLogger(__name__)

router = APIRouter()

VALID_CONNECTOR_TYPES = {"notion", "slack", "github", "confluence", "jira", "google_drive"}

# Common webhook signature headers used by different services
_SIGNATURE_HEADERS = (
    "x-hub-signature-256",
    "x-slack-signature",
    "x-notion-signature",
    "x-hub-signature",
)

# Common config keys where webhook secrets may be stored
_SECRET_KEYS = ("webhook_secret", "signing_secret", "client_secret")


def _get_signature(headers: dict[str, str]) -> str:
    """Extract webhook signature from common headers."""
    for header_name in _SIGNATURE_HEADERS:
        if header_name in headers:
            return headers[header_name]
    return ""


def _get_webhook_secret(config: dict[str, Any] | str) -> str | None:
    """Extract webhook secret from connector config."""
    parsed_config: dict[str, Any]
    if isinstance(config, str):
        try:
            parsed_config = cast(dict[str, Any], json.loads(config))
        except json.JSONDecodeError:
            return None
    else:
        parsed_config = config

    for key in _SECRET_KEYS:
        if key in parsed_config:
            value = parsed_config[key]
            if isinstance(value, str) and value:
                return value
    return None


async def _find_and_verify_connector(
    connector_type: str,
    body: bytes,
    headers: dict[str, str],
    db: DBSession,
) -> bool:
    """Find connected connectors and verify webhook signature.

    Args:
        connector_type: The connector type to look up.
        body: Raw request body bytes.
        headers: Request headers.
        db: Database session.

    Returns:
        True if any connector verifies the signature.

    Raises:
        NotFoundError: If no active connector is found for the type.
    """
    result = await db.execute(
        select(Connector).where(
            cast(ColumnElement[bool], cast(object, Connector.connector_type == connector_type)),
            cast(ColumnElement[bool], cast(object, Connector.is_connected == True)),  # noqa: E712
        )
    )
    connectors = list(result.scalars().all())

    if not connectors:
        raise NotFoundError(
            message=f"No active connector found for type: {connector_type}",
            details={"connector_type": connector_type},
        )

    connector_service = ConnectorService(db)
    signature = _get_signature(headers)

    for connector in connectors:
        try:
            impl = await connector_service._get_connector_instance(connector)
            secret = _get_webhook_secret(connector.config)
            if secret and signature and impl.verify_webhook_signature(body, signature, secret):
                return True
        except Exception as e:
            logger.warning(
                "Webhook signature verification failed for connector %s: %s",
                connector.id,
                e,
            )
            continue

    return False


def _parse_json_body(body: bytes) -> dict[str, Any]:
    """Parse raw body bytes as JSON.

    Args:
        body: Raw request body.

    Returns:
        Parsed JSON dict.

    Raises:
        BadRequestError: If body is not valid JSON.
    """
    try:
        return json.loads(body.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise BadRequestError(
            message="Invalid JSON body",
            details={"error": str(e)},
        ) from e


@router.post(
    "/incoming/{connector_type}",
    status_code=status.HTTP_202_ACCEPTED,
)
async def receive_webhook(
    connector_type: str,
    request: Request,
    db: DBSession,
) -> Any:
    """Generic incoming webhook receiver for all connector types.

    Reads the raw request body as bytes for HMAC signature verification,
    then delegates payload processing to a Celery background task.
    """
    if connector_type not in VALID_CONNECTOR_TYPES:
        raise NotFoundError(
            message=f"Unknown connector type: {connector_type}",
            details={"valid_types": list(VALID_CONNECTOR_TYPES)},
        )

    body = await request.body()
    headers = dict(request.headers)

    verified = await _find_and_verify_connector(connector_type, body, headers, db)

    if not verified:
        raise AuthenticationError(message="Invalid webhook signature")

    payload = _parse_json_body(body)
    celery_app.send_task(
        "app.worker.tasks.connector_tasks.process_connector_webhook_task",
        args=[connector_type, json.dumps(payload), json.dumps(headers)],
    )

    return {
        "status": "received",
        "connector_type": connector_type,
    }


@router.post(
    "/incoming/slack/events",
    status_code=status.HTTP_202_ACCEPTED,
)
async def receive_slack_events(
    request: Request,
    db: DBSession,
) -> Any:
    """Slack-specific Events API receiver.

    Handles Slack URL verification challenge and event callbacks.
    """
    body = await request.body()
    payload = _parse_json_body(body)

    # Handle Slack URL verification challenge
    if payload.get("type") == "url_verification":
        return {"challenge": payload.get("challenge")}

    # Verify signature for other events
    headers = dict(request.headers)
    verified = await _find_and_verify_connector("slack", body, headers, db)

    if not verified:
        raise AuthenticationError(message="Invalid Slack signature")

    celery_app.send_task(
        "app.worker.tasks.connector_tasks.process_connector_webhook_task",
        args=["slack", json.dumps(payload), json.dumps(headers)],
    )

    return {
        "status": "received",
        "connector_type": "slack",
    }


@router.post(
    "/incoming/github/events",
    status_code=status.HTTP_202_ACCEPTED,
)
async def receive_github_events(
    request: Request,
    db: DBSession,
) -> Any:
    """GitHub-specific webhook receiver.

    Verifies X-Hub-Signature-256, handles ping events, and queues
    processing for push, pull_request, and issues events.
    """
    body = await request.body()
    headers = dict(request.headers)
    event_type = headers.get("x-github-event", "")

    # Handle GitHub ping events
    if event_type == "ping":
        return {"status": "pong"}

    # Verify signature
    verified = await _find_and_verify_connector("github", body, headers, db)

    if not verified:
        raise AuthenticationError(message="Invalid GitHub signature")

    # Queue processing only for supported event types
    if event_type in {"push", "pull_request", "issues"}:
        payload = _parse_json_body(body)
        celery_app.send_task(
            "app.worker.tasks.connector_tasks.process_connector_webhook_task",
            args=["github", json.dumps(payload), json.dumps(headers)],
        )

    return {
        "status": "received",
        "connector_type": "github",
        "event": event_type,
    }
