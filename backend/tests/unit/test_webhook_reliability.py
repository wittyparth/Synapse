"""Tests for the Webhook Dispatcher and reliable delivery worker tasks."""

from __future__ import annotations

import json
import hashlib
import hmac
from datetime import datetime, UTC, timedelta
from unittest.mock import MagicMock, AsyncMock, patch
from uuid import uuid4

import pytest
import httpx

from app.db.models.webhook import Webhook, WebhookDelivery
from app.services.webhook_dispatcher import WebhookDispatcher, WebhookEventType
from app.worker.tasks.webhook_tasks import deliver_webhook


class AsyncContextManagerMock:
    def __init__(self, value: object) -> None:
        self.value = value

    async def __aenter__(self) -> object:
        return self.value

    async def __aexit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        pass


@pytest.mark.asyncio
async def test_dispatch_queues_and_creates_records() -> None:
    """Test that dispatch queues the celery task and creates DB records."""
    org_id = uuid4()
    mock_webhook = Webhook(
        id=uuid4(),
        name="Test Webhook",
        url="https://example.com/webhook",
        secret="test-secret",
        events=["conflict.detected"],
        is_active=True,
    )

    # Mock DB session execution
    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = [mock_webhook]
    mock_db.execute.return_value = mock_result

    # Mock DB session factory
    db_session_factory = MagicMock()
    db_session_factory.return_value.__aenter__.return_value = mock_db

    # Mock Redis client
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None

    dispatcher = WebhookDispatcher(
        webhook_service=MagicMock(),
        db_session_factory=db_session_factory,
        redis_client=mock_redis,
    )

    with patch("app.worker.tasks.webhook_tasks.deliver_webhook.delay") as mock_delay:
        count = await dispatcher.dispatch(
            event_type=WebhookEventType.CONFLICT_DETECTED,
            data={"test": "data"},
            organization_id=org_id,
        )

        assert count == 1
        mock_db.add.assert_called_once()
        added_delivery = mock_db.add.call_args[0][0]
        assert isinstance(added_delivery, WebhookDelivery)
        assert added_delivery.webhook_id == mock_webhook.id
        assert added_delivery.event_type == "conflict.detected"
        assert json.loads(added_delivery.payload) == {"test": "data"}

        mock_delay.assert_called_once_with(str(added_delivery.id))
        mock_db.commit.assert_called_once()


@pytest.mark.asyncio
async def test_dispatch_skips_when_circuit_open() -> None:
    """Test that dispatch skips queuing when the circuit breaker is open."""
    org_id = uuid4()
    mock_webhook = Webhook(
        id=uuid4(),
        name="Test Webhook",
        url="https://example.com/webhook",
        secret="test-secret",
        events=["conflict.detected"],
        is_active=True,
    )

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = [mock_webhook]
    mock_db.execute.return_value = mock_result

    db_session_factory = MagicMock()
    db_session_factory.return_value.__aenter__.return_value = mock_db

    # Mock Redis with active open circuit state
    mock_redis = AsyncMock()
    circuit_data = json.dumps({
        "failures": 5,
        "opened_at": datetime.now(UTC).timestamp(),
    })
    mock_redis.get.return_value = circuit_data

    dispatcher = WebhookDispatcher(
        webhook_service=MagicMock(),
        db_session_factory=db_session_factory,
        redis_client=mock_redis,
    )

    with patch("app.worker.tasks.webhook_tasks.deliver_webhook.delay") as mock_delay:
        count = await dispatcher.dispatch(
            event_type=WebhookEventType.CONFLICT_DETECTED,
            data={"test": "data"},
            organization_id=org_id,
        )

        assert count == 0
        mock_db.add.assert_not_called()
        mock_delay.assert_not_called()


@pytest.mark.asyncio
async def test_dispatch_proceeds_when_circuit_open_but_timeout_passed() -> None:
    """Test that dispatch proceeds to queue tasks if the open timeout has elapsed."""
    org_id = uuid4()
    mock_webhook = Webhook(
        id=uuid4(),
        name="Test Webhook",
        url="https://example.com/webhook",
        secret="test-secret",
        events=["conflict.detected"],
        is_active=True,
    )

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = [mock_webhook]
    mock_db.execute.return_value = mock_result

    db_session_factory = MagicMock()
    db_session_factory.return_value.__aenter__.return_value = mock_db

    # Mock Redis with old open circuit state (6 minutes ago)
    mock_redis = AsyncMock()
    six_minutes_ago = (datetime.now(UTC) - timedelta(minutes=6)).timestamp()
    circuit_data = json.dumps({
        "failures": 5,
        "opened_at": six_minutes_ago,
    })
    mock_redis.get.return_value = circuit_data

    dispatcher = WebhookDispatcher(
        webhook_service=MagicMock(),
        db_session_factory=db_session_factory,
        redis_client=mock_redis,
    )

    with patch("app.worker.tasks.webhook_tasks.deliver_webhook.delay") as mock_delay:
        count = await dispatcher.dispatch(
            event_type=WebhookEventType.CONFLICT_DETECTED,
            data={"test": "data"},
            organization_id=org_id,
        )

        assert count == 1
        mock_db.add.assert_called_once()
        mock_delay.assert_called_once()


def test_deliver_webhook_success() -> None:
    """Test that deliver_webhook successfully dispatches, signs, and resets circuit breaker."""
    webhook_id = uuid4()
    delivery_id = uuid4()

    mock_webhook = Webhook(
        id=webhook_id,
        name="Test Webhook",
        url="https://example.com/webhook",
        secret="test-secret",
        events=["conflict.detected"],
        is_active=True,
    )

    mock_delivery = WebhookDelivery(
        id=delivery_id,
        webhook_id=webhook_id,
        event_type="conflict.detected",
        payload=json.dumps({"test": "data"}),
        attempt_count=1,
        success=False,
        created_at=datetime.now(UTC),
    )

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.get.side_effect = lambda model_class, ident: {
        Webhook: mock_webhook,
        WebhookDelivery: mock_delivery,
    }.get(model_class)

    mock_get = AsyncMock(return_value=None)
    mock_delete = AsyncMock()
    mock_set = AsyncMock()

    mock_response = MagicMock(spec=httpx.Response)
    mock_response.status_code = 200
    mock_response.text = "OK"

    db_context = AsyncContextManagerMock(mock_db)

    # Mock request and retries on mock task self
    mock_task_self = MagicMock()
    mock_task_self.request.retries = 0

    with patch("app.db.session.get_worker_db_context", return_value=db_context), \
         patch("app.worker.tasks.webhook_tasks.sync_redis_get_async", mock_get), \
         patch("app.worker.tasks.webhook_tasks.sync_redis_delete_async", mock_delete), \
         patch("app.worker.tasks.webhook_tasks.sync_redis_set_async", mock_set), \
         patch("httpx.AsyncClient") as MockHttpClientClass:

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_response
        MockHttpClientClass.return_value.__aenter__.return_value = mock_client

        # Run task via its undecorated function
        deliver_webhook.__wrapped__.__func__(mock_task_self, str(delivery_id))

        # Check HTTP post details
        mock_client.post.assert_called_once()
        post_args, post_kwargs = mock_client.post.call_args
        assert post_args[0] == "https://example.com/webhook"
        assert post_kwargs["content"] == mock_delivery.payload.encode("utf-8")

        headers = post_kwargs["headers"]
        assert headers["Content-Type"] == "application/json"
        assert headers["X-Synapse-Event"] == "conflict.detected"

        expected_sig = hmac.new(
            b"test-secret",
            mock_delivery.payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        assert headers["X-Synapse-Signature"] == f"sha256={expected_sig}"

        # Verify DB updates
        assert mock_delivery.success is True
        assert mock_delivery.response_status == 200
        assert mock_delivery.response_body == "OK"
        assert mock_delivery.delivered_at is not None
        assert mock_delivery.error_message is None

        # Verify Redis deletion
        mock_delete.assert_called_once()
        mock_db.commit.assert_called()


def test_deliver_webhook_failure_and_retry() -> None:
    """Test that failed webhook attempts increment the failures counter and queue a retry."""
    webhook_id = uuid4()
    delivery_id = uuid4()

    mock_webhook = Webhook(
        id=webhook_id,
        name="Test Webhook",
        url="https://example.com/webhook",
        secret="test-secret",
        events=["conflict.detected"],
        is_active=True,
    )

    mock_delivery = WebhookDelivery(
        id=delivery_id,
        webhook_id=webhook_id,
        event_type="conflict.detected",
        payload=json.dumps({"test": "data"}),
        attempt_count=1,
        success=False,
        created_at=datetime.now(UTC),
    )

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.get.side_effect = lambda model_class, ident: {
        Webhook: mock_webhook,
        WebhookDelivery: mock_delivery,
    }.get(model_class)

    mock_get = AsyncMock(return_value=json.dumps({"failures": 2, "opened_at": None}))
    mock_delete = AsyncMock()
    mock_set = AsyncMock()

    mock_response = MagicMock(spec=httpx.Response)
    mock_response.status_code = 500
    mock_response.text = "Internal Error"

    db_context = AsyncContextManagerMock(mock_db)

    # Mock request and retries on mock task self
    mock_task_self = MagicMock()
    mock_task_self.request.retries = 1

    with patch("app.db.session.get_worker_db_context", return_value=db_context), \
         patch("app.worker.tasks.webhook_tasks.sync_redis_get_async", mock_get), \
         patch("app.worker.tasks.webhook_tasks.sync_redis_delete_async", mock_delete), \
         patch("app.worker.tasks.webhook_tasks.sync_redis_set_async", mock_set), \
         patch("httpx.AsyncClient") as MockHttpClientClass:

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_response
        MockHttpClientClass.return_value.__aenter__.return_value = mock_client

        deliver_webhook.__wrapped__.__func__(mock_task_self, str(delivery_id))

        # Check DB states
        assert mock_delivery.success is False
        assert mock_delivery.response_status == 500
        assert mock_delivery.error_message == "HTTP 500"

        # Check Redis updates (failures incremented to 3)
        mock_set.assert_called_once()
        set_args, _ = mock_set.call_args
        set_data = json.loads(set_args[1])
        assert set_data["failures"] == 3
        assert set_data["opened_at"] is None

        # Check DB retry record
        mock_db.add.assert_called_once()
        retry_delivery = mock_db.add.call_args[0][0]
        assert isinstance(retry_delivery, WebhookDelivery)
        assert retry_delivery.attempt_count == 2

        # Check task retry trigger (countdown 5 ** 1 = 5)
        mock_task_self.retry.assert_called_once_with(countdown=5, args=[str(retry_delivery.id)])


def test_deliver_webhook_opens_circuit_breaker_after_max_failures() -> None:
    """Test that circuit breaker opens in Redis after 5 consecutive failures."""
    webhook_id = uuid4()
    delivery_id = uuid4()

    mock_webhook = Webhook(
        id=webhook_id,
        name="Test Webhook",
        url="https://example.com/webhook",
        secret="test-secret",
        events=["conflict.detected"],
        is_active=True,
    )

    mock_delivery = WebhookDelivery(
        id=delivery_id,
        webhook_id=webhook_id,
        event_type="conflict.detected",
        payload=json.dumps({"test": "data"}),
        attempt_count=1,
        success=False,
        created_at=datetime.now(UTC),
    )

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.get.side_effect = lambda model_class, ident: {
        Webhook: mock_webhook,
        WebhookDelivery: mock_delivery,
    }.get(model_class)

    mock_get = AsyncMock(return_value=json.dumps({"failures": 4, "opened_at": None}))
    mock_delete = AsyncMock()
    mock_set = AsyncMock()

    db_context = AsyncContextManagerMock(mock_db)

    # Mock request and retries on mock task self
    mock_task_self = MagicMock()
    mock_task_self.request.retries = 0

    with patch("app.db.session.get_worker_db_context", return_value=db_context), \
         patch("app.worker.tasks.webhook_tasks.sync_redis_get_async", mock_get), \
         patch("app.worker.tasks.webhook_tasks.sync_redis_delete_async", mock_delete), \
         patch("app.worker.tasks.webhook_tasks.sync_redis_set_async", mock_set), \
         patch("httpx.AsyncClient", side_effect=httpx.RequestError("Network fail")):

        deliver_webhook.__wrapped__.__func__(mock_task_self, str(delivery_id))

        assert mock_delivery.success is False
        assert mock_delivery.error_message == "Request failed: Network fail"

        # Verify Redis state is OPEN
        mock_set.assert_called_once()
        set_args, _ = mock_set.call_args
        set_data = json.loads(set_args[1])
        assert set_data["failures"] == 5
        assert set_data["opened_at"] is not None


def test_deliver_webhook_skips_when_circuit_open() -> None:
    """Test that the Celery task skips execution immediately if the circuit breaker is currently open."""
    webhook_id = uuid4()
    delivery_id = uuid4()

    mock_webhook = Webhook(
        id=webhook_id,
        name="Test Webhook",
        url="https://example.com/webhook",
        secret="test-secret",
        events=["conflict.detected"],
        is_active=True,
    )

    mock_delivery = WebhookDelivery(
        id=delivery_id,
        webhook_id=webhook_id,
        event_type="conflict.detected",
        payload=json.dumps({"test": "data"}),
        attempt_count=1,
        success=False,
        created_at=datetime.now(UTC),
    )

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.get.side_effect = lambda model_class, ident: {
        Webhook: mock_webhook,
        WebhookDelivery: mock_delivery,
    }.get(model_class)

    mock_get = AsyncMock(return_value=json.dumps({
        "failures": 5,
        "opened_at": datetime.now(UTC).timestamp(),
    }))
    mock_delete = AsyncMock()
    mock_set = AsyncMock()

    db_context = AsyncContextManagerMock(mock_db)

    # Mock request and retries on mock task self
    mock_task_self = MagicMock()
    mock_task_self.request.retries = 0

    with patch("app.db.session.get_worker_db_context", return_value=db_context), \
         patch("app.worker.tasks.webhook_tasks.sync_redis_get_async", mock_get), \
         patch("app.worker.tasks.webhook_tasks.sync_redis_delete_async", mock_delete), \
         patch("app.worker.tasks.webhook_tasks.sync_redis_set_async", mock_set), \
         patch("httpx.AsyncClient") as MockHttpClientClass:

        deliver_webhook.__wrapped__.__func__(mock_task_self, str(delivery_id))

        MockHttpClientClass.assert_not_called()
        assert mock_delivery.response_status == 503
        assert mock_delivery.error_message == "Circuit breaker open"
        mock_task_self.retry.assert_not_called()


def test_deliver_webhook_proceeds_when_circuit_open_but_timeout_passed() -> None:
    """Test that the Celery task proceeds with delivery in half-open state if the reset timeout passed."""
    webhook_id = uuid4()
    delivery_id = uuid4()

    mock_webhook = Webhook(
        id=webhook_id,
        name="Test Webhook",
        url="https://example.com/webhook",
        secret="test-secret",
        events=["conflict.detected"],
        is_active=True,
    )

    mock_delivery = WebhookDelivery(
        id=delivery_id,
        webhook_id=webhook_id,
        event_type="conflict.detected",
        payload=json.dumps({"test": "data"}),
        attempt_count=1,
        success=False,
        created_at=datetime.now(UTC),
    )

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.get.side_effect = lambda model_class, ident: {
        Webhook: mock_webhook,
        WebhookDelivery: mock_delivery,
    }.get(model_class)

    six_minutes_ago = (datetime.now(UTC) - timedelta(minutes=6)).timestamp()
    mock_get = AsyncMock(return_value=json.dumps({
        "failures": 5,
        "opened_at": six_minutes_ago,
    }))
    mock_delete = AsyncMock()
    mock_set = AsyncMock()

    mock_response = MagicMock(spec=httpx.Response)
    mock_response.status_code = 200
    mock_response.text = "OK"

    db_context = AsyncContextManagerMock(mock_db)

    # Mock request and retries on mock task self
    mock_task_self = MagicMock()
    mock_task_self.request.retries = 0

    with patch("app.db.session.get_worker_db_context", return_value=db_context), \
         patch("app.worker.tasks.webhook_tasks.sync_redis_get_async", mock_get), \
         patch("app.worker.tasks.webhook_tasks.sync_redis_delete_async", mock_delete), \
         patch("app.worker.tasks.webhook_tasks.sync_redis_set_async", mock_set), \
         patch("httpx.AsyncClient") as MockHttpClientClass:

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_response
        MockHttpClientClass.return_value.__aenter__.return_value = mock_client

        deliver_webhook.__wrapped__.__func__(mock_task_self, str(delivery_id))

        mock_client.post.assert_called_once()
        assert mock_delivery.success is True
        mock_delete.assert_called_once()
