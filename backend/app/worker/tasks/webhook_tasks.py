"""Celery tasks for reliable webhook delivery."""

import hashlib
import hmac
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
from celery import shared_task
from celery.exceptions import MaxRetriesExceededError
from sqlalchemy import select

from app.db.models.webhook import Webhook, WebhookDelivery
from app.db.session import SessionLocal

logger = logging.getLogger(__name__)

# Redis client configuration for sync tasks
import redis
from app.core.config import settings

sync_redis = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)

MAX_FAILURES = 5


@shared_task(bind=True, max_retries=5)
def deliver_webhook(self: Any, delivery_id: str) -> None:
    """Deliver a webhook payload reliably.
    
    Includes circuit breaker checks, HMAC signing, and exponential retry.
    """
    db = SessionLocal()
    try:
        # Load delivery
        delivery = db.get(WebhookDelivery, UUID(delivery_id))
        if not delivery:
            logger.error(f"WebhookDelivery {delivery_id} not found.")
            return

        # Load webhook
        webhook = db.get(Webhook, delivery.webhook_id)
        if not webhook:
            logger.error(f"Webhook {delivery.webhook_id} not found.")
            delivery.error_message = "Webhook deleted before delivery"
            db.commit()
            return

        url_hash = hashlib.md5(webhook.url.encode()).hexdigest()
        circuit_key = f"circuit:{url_hash}"

        # Check circuit breaker
        circuit_data = sync_redis.get(circuit_key)
        if circuit_data:
            state = json.loads(circuit_data)
            opened_at = state.get("opened_at")
            if opened_at is not None:
                # Circuit is open
                logger.warning(f"Circuit breaker OPEN for {webhook.url}. Failing delivery.")
                delivery.error_message = "Circuit breaker open"
                delivery.response_status = 503
                db.commit()
                return

        # Prepare request
        payload_bytes = delivery.payload.encode("utf-8")
        signature = hmac.new(webhook.secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()
        
        headers = {
            "Content-Type": "application/json",
            "X-Synapse-Event": delivery.event_type,
            "X-Synapse-Signature": f"sha256={signature}",
            "User-Agent": "Synapse-Webhook-Dispatcher/1.0"
        }

        # Send HTTP POST
        try:
            with httpx.Client(timeout=10.0) as client:
                response = client.post(webhook.url, content=payload_bytes, headers=headers)
                
                delivery.response_status = response.status_code
                delivery.response_body = response.text[:1000]  # truncate
                
                if 200 <= response.status_code < 300:
                    # Success
                    delivery.success = True
                    delivery.delivered_at = datetime.now(UTC)
                    delivery.error_message = None
                    
                    # Reset circuit breaker
                    sync_redis.delete(circuit_key)
                    db.commit()
                    logger.info(f"Successfully delivered webhook to {webhook.url}")
                    return
                else:
                    delivery.error_message = f"HTTP {response.status_code}"
                    
        except httpx.RequestError as exc:
            delivery.error_message = f"Request failed: {exc}"
            
        # If we got here, delivery failed
        db.commit()
        
        # Increment circuit breaker
        current_data = sync_redis.get(circuit_key)
        state = json.loads(current_data) if current_data else {"failures": 0, "opened_at": None}
        state["failures"] += 1
        
        if state["failures"] >= MAX_FAILURES:
            state["opened_at"] = datetime.now(UTC).timestamp()
            logger.error(f"Webhook {webhook.url} failed {MAX_FAILURES} times. Circuit OPEN.")
            
        sync_redis.set(circuit_key, json.dumps(state))

        # Retry logic
        try:
            # countdown: 1, 5, 25, 125, 625
            countdown = 5 ** self.request.retries
            
            # Create a new delivery record for the retry
            retry_delivery = WebhookDelivery(
                webhook_id=webhook.id,
                event_type=delivery.event_type,
                payload=delivery.payload,
                attempt_count=delivery.attempt_count + 1,
                created_at=datetime.now(UTC)
            )
            db.add(retry_delivery)
            db.commit()
            
            self.retry(countdown=countdown, args=[str(retry_delivery.id)])
        except MaxRetriesExceededError:
            logger.error(f"Max retries exceeded for webhook delivery to {webhook.url}")

    finally:
        db.close()


@shared_task
def cleanup_failed_deliveries() -> None:
    """Cleanup old failed deliveries after 30 days."""
    db = SessionLocal()
    try:
        thirty_days_ago = datetime.now(UTC) - timedelta(days=30)
        
        # Delete deliveries older than 30 days
        from sqlalchemy import delete
        stmt = delete(WebhookDelivery).where(WebhookDelivery.created_at < thirty_days_ago)
        result = db.execute(stmt)
        db.commit()
        
        logger.info(f"Cleaned up {result.rowcount} old webhook deliveries")
    finally:
        db.close()
