"""Celery tasks for reliable webhook delivery."""

import asyncio
import hashlib
import hmac
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import redis
from celery import shared_task
from celery.exceptions import MaxRetriesExceededError

from app.core.config import settings
from app.db.models.webhook import Webhook, WebhookDelivery

logger = logging.getLogger(__name__)

# Redis client configuration for sync tasks
sync_redis = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)

MAX_FAILURES = 5
RESET_TIMEOUT_SECONDS = 300


class TriggerRetryException(Exception):
    """Custom exception to bubble up retry signal from async context."""

    def __init__(self, countdown: int, next_delivery_id: str) -> None:
        self.countdown = countdown
        self.next_delivery_id = next_delivery_id


async def sync_redis_get_async(key: str) -> str | None:
    """Helper to run redis get asynchronously."""
    return await asyncio.to_thread(sync_redis.get, key)


async def sync_redis_set_async(key: str, value: str) -> None:
    """Helper to run redis set asynchronously."""
    await asyncio.to_thread(sync_redis.set, key, value)


async def sync_redis_delete_async(key: str) -> None:
    """Helper to run redis delete asynchronously."""
    await asyncio.to_thread(sync_redis.delete, key)


async def _run_deliver_webhook(delivery_id: str, retries: int) -> None:
    """Async execution of webhook delivery."""
    from app.db.session import get_worker_db_context

    async with get_worker_db_context() as db:
        # Load delivery
        delivery = await db.get(WebhookDelivery, UUID(delivery_id))
        if not delivery:
            logger.error(f"WebhookDelivery {delivery_id} not found.")
            return

        # Load webhook
        webhook = await db.get(Webhook, delivery.webhook_id)
        if not webhook:
            logger.error(f"Webhook {delivery.webhook_id} not found.")
            delivery.error_message = "Webhook deleted before delivery"
            delivery.success = False
            await db.commit()
            return

        url_hash = hashlib.md5(webhook.url.encode()).hexdigest()
        circuit_key = f"circuit:{url_hash}"

        # Check circuit breaker
        circuit_data = await sync_redis_get_async(circuit_key)
        if circuit_data:
            state = json.loads(circuit_data)
            opened_at = state.get("opened_at")
            if opened_at is not None:
                # Circuit is open
                opened_time = datetime.fromtimestamp(opened_at, tz=UTC)
                if (datetime.now(UTC) - opened_time).total_seconds() < RESET_TIMEOUT_SECONDS:
                    logger.warning(f"Circuit breaker OPEN for {webhook.url}. Failing delivery.")
                    delivery.error_message = "Circuit breaker open"
                    delivery.response_status = 503
                    delivery.success = False
                    await db.commit()
                    return
                else:
                    logger.info(f"Circuit breaker HALF-OPEN for {webhook.url}. Proceeding with delivery.")

        # Prepare request
        payload_bytes = delivery.payload.encode("utf-8")
        signature = hmac.new(webhook.secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()

        headers = {
            "Content-Type": "application/json",
            "X-Synapse-Event": delivery.event_type,
            "X-Synapse-Signature": f"sha256={signature}",
            "User-Agent": "Synapse-Webhook-Dispatcher/1.0",
        }

        # Send HTTP POST
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(webhook.url, content=payload_bytes, headers=headers)

                delivery.response_status = response.status_code
                delivery.response_body = response.text[:1000]  # truncate

                if 200 <= response.status_code < 300:
                    # Success
                    delivery.success = True
                    delivery.delivered_at = datetime.now(UTC)
                    delivery.error_message = None

                    # Reset circuit breaker
                    await sync_redis_delete_async(circuit_key)
                    await db.commit()
                    logger.info(f"Successfully delivered webhook to {webhook.url}")
                    return
                else:
                    delivery.error_message = f"HTTP {response.status_code}"
                    delivery.success = False

        except httpx.RequestError as exc:
            delivery.error_message = f"Request failed: {exc}"
            delivery.success = False

        # If we got here, delivery failed
        await db.commit()

        # Increment circuit breaker
        current_data = await sync_redis_get_async(circuit_key)
        state = json.loads(current_data) if current_data else {"failures": 0, "opened_at": None}
        state["failures"] += 1

        if state["failures"] >= MAX_FAILURES:
            state["opened_at"] = datetime.now(UTC).timestamp()
            logger.error(f"Webhook {webhook.url} failed {MAX_FAILURES} times. Circuit OPEN.")

        await sync_redis_set_async(circuit_key, json.dumps(state))

        # Create a new delivery record for the retry
        retry_delivery = WebhookDelivery(
            webhook_id=webhook.id,
            event_type=delivery.event_type,
            payload=delivery.payload,
            attempt_count=delivery.attempt_count + 1,
            created_at=datetime.now(UTC),
        )
        db.add(retry_delivery)
        await db.commit()

        countdown = 5**retries
        raise TriggerRetryException(countdown, str(retry_delivery.id))


@shared_task(bind=True, max_retries=5)
def deliver_webhook(self: Any, delivery_id: str) -> None:
    """Deliver a webhook payload reliably.

    Includes circuit breaker checks, HMAC signing, and exponential retry.
    """
    try:
        asyncio.run(_run_deliver_webhook(delivery_id, self.request.retries))
    except TriggerRetryException as exc:
        try:
            self.retry(countdown=exc.countdown, args=[exc.next_delivery_id])
        except MaxRetriesExceededError:
            logger.error("Max retries exceeded for webhook delivery task.")
    except Exception as exc:
        logger.exception(f"Webhook delivery task failed: {exc}")


@shared_task
def cleanup_failed_deliveries() -> None:
    """Cleanup old failed deliveries after 30 days."""
    try:
        asyncio.run(_run_cleanup_failed_deliveries())
    except Exception as exc:
        logger.exception(f"Cleanup failed deliveries task failed: {exc}")


async def _run_cleanup_failed_deliveries() -> None:
    from app.db.session import get_worker_db_context
    from sqlalchemy import delete

    async with get_worker_db_context() as db:
        thirty_days_ago = datetime.now(UTC) - timedelta(days=30)
        stmt = delete(WebhookDelivery).where(WebhookDelivery.created_at < thirty_days_ago)
        result = await db.execute(stmt)
        await db.commit()
        logger.info(f"Cleaned up {result.rowcount} old webhook deliveries")
