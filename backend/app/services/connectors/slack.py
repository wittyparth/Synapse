"""Slack connector — OAuth, sync, and webhook integration."""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.core.config import settings
from app.services.connectors.base import (
    BaseConnector,
    ConnectorAuthResult,
    ConnectorDocument,
    SyncResult,
)

logger = logging.getLogger(__name__)

SLACK_BASE_URL = "https://slack.com/api"
SLACK_OAUTH_AUTHORIZE_URL = "https://slack.com/oauth/v2/authorize"
SLACK_OAUTH_ACCESS_URL = "https://slack.com/api/oauth.v2.access"

SLACK_SCOPES = "channels:history,channels:read,groups:history,groups:read,im:history,im:read,mpim:history,mpim:read,files:read,users:read,users:read.email"

# Slack API rate-limit tiers
# Tier 1: 1 req/s per method (conversations.history, conversations.replies)
# Tier 2: 20 req/min per method (conversations.list, users.list, files.list)
SLACK_RATE_LIMIT_TIER1_RPS = 1
SLACK_RATE_LIMIT_TIER2_RPM = 20

# Pagination defaults
SLACK_PAGE_SIZE = 200

# Webhook acknowledgment window (Slack requires response within 3 seconds)
SLACK_WEBHOOK_TIMEOUT_SECONDS = 3


def _ts_to_datetime(ts: str) -> datetime | None:
    """Convert a Slack timestamp string (e.g. '1234567890.123456') to a UTC datetime."""
    try:
        epoch = float(ts)
        return datetime.fromtimestamp(epoch, tz=UTC)
    except (ValueError, TypeError, OSError):
        return None


def _datetime_to_ts(dt: datetime) -> str:
    """Convert a UTC datetime to a Slack timestamp string."""
    return f"{dt.timestamp():.6f}"


class SlackConnector(BaseConnector):
    """Slack workspace connector.

    Handles OAuth v2 flow, full/incremental sync of channels, messages,
    users, and files, plus webhook event verification and processing.
    """

    def __init__(self, connector_id: UUID, organization_id: UUID, config: dict[str, Any]) -> None:
        super().__init__(connector_id, organization_id, config)
        self._client_id: str = config.get("client_id") or settings.SLACK_CLIENT_ID
        self._client_secret: str = config.get("client_secret") or settings.SLACK_CLIENT_SECRET
        self._client: httpx.AsyncClient | None = None

    def _get_client(self, access_token: str) -> httpx.AsyncClient:
        """Create or return an async HTTP client with Slack auth headers."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=SLACK_BASE_URL,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                timeout=httpx.Timeout(30.0),
            )
        return self._client

    async def _close_client(self) -> None:
        """Close the HTTP client if open."""
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    # ------------------------------------------------------------------
    # OAuth
    # ------------------------------------------------------------------

    def get_authorization_url(self, redirect_uri: str, state: str) -> str:
        """Generate the Slack OAuth v2 authorization URL."""
        params = {
            "client_id": self._client_id,
            "redirect_uri": redirect_uri,
            "state": state,
            "scope": SLACK_SCOPES,
        }
        query = "&".join(f"{k}={v}" for k, v in params.items())
        return f"{SLACK_OAUTH_AUTHORIZE_URL}?{query}"

    @retry(
        retry=retry_if_exception_type(httpx.HTTPError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def exchange_code(self, code: str, redirect_uri: str) -> ConnectorAuthResult:
        """Exchange an OAuth authorization code for access/refresh tokens."""
        async with httpx.AsyncClient() as client:
            response = await client.post(
                SLACK_OAUTH_ACCESS_URL,
                data={
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
            )
            response.raise_for_status()
            body = response.json()

        if not body.get("ok"):
            error = body.get("error", "unknown")
            raise RuntimeError(f"Slack OAuth exchange failed: {error}")

        auth = body.get("authed_user", {})
        return ConnectorAuthResult(
            access_token=body["access_token"],
            refresh_token=auth.get("refresh_token"),
            expires_at=None,  # Slack tokens don't expire by default
            raw_response=body,
        )

    @retry(
        retry=retry_if_exception_type(httpx.HTTPError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def refresh_access_token(self, refresh_token: str) -> ConnectorAuthResult:
        """Refresh an expired Slack access token."""
        async with httpx.AsyncClient() as client:
            response = await client.post(
                SLACK_OAUTH_ACCESS_URL,
                data={
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                },
            )
            response.raise_for_status()
            body = response.json()

        if not body.get("ok"):
            error = body.get("error", "unknown")
            raise RuntimeError(f"Slack token refresh failed: {error}")

        auth = body.get("authed_user", {})
        return ConnectorAuthResult(
            access_token=body["access_token"],
            refresh_token=auth.get("refresh_token", refresh_token),
            expires_at=None,
            raw_response=body,
        )

    # ------------------------------------------------------------------
    # Sync helpers
    # ------------------------------------------------------------------

    @retry(
        retry=retry_if_exception_type(httpx.HTTPError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def _fetch_conversations(
        self,
        client: httpx.AsyncClient,
        types: str = "public_channel,private_channel",
    ) -> list[dict[str, Any]]:
        """Fetch all conversations (channels) with cursor pagination."""
        channels: list[dict[str, Any]] = []
        cursor: str | None = None

        while True:
            params: dict[str, str | int] = {
                "limit": SLACK_PAGE_SIZE,
                "types": types,
            }
            if cursor:
                params["cursor"] = cursor

            response = await client.get("/conversations.list", params=params)
            response.raise_for_status()
            body = response.json()

            if not body.get("ok"):
                error = body.get("error", "unknown")
                raise RuntimeError(f"Slack conversations.list failed: {error}")

            channels.extend(body.get("channels", []))

            response_metadata = body.get("response_metadata", {})
            cursor = response_metadata.get("next_cursor")
            if not cursor:
                break

        return channels

    @retry(
        retry=retry_if_exception_type(httpx.HTTPError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def _fetch_history(
        self,
        client: httpx.AsyncClient,
        channel_id: str,
        oldest: str | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch message history for a channel with cursor pagination."""
        messages: list[dict[str, Any]] = []
        cursor: str | None = None

        while True:
            params: dict[str, str | int] = {
                "channel": channel_id,
                "limit": SLACK_PAGE_SIZE,
            }
            if oldest:
                params["oldest"] = oldest
            if cursor:
                params["cursor"] = cursor

            response = await client.get("/conversations.history", params=params)
            response.raise_for_status()
            body = response.json()

            if not body.get("ok"):
                error = body.get("error", "unknown")
                raise RuntimeError(f"Slack conversations.history failed: {error}")

            messages.extend(body.get("messages", []))

            response_metadata = body.get("response_metadata", {})
            cursor = response_metadata.get("next_cursor")
            if not cursor:
                break

        return messages

    @retry(
        retry=retry_if_exception_type(httpx.HTTPError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def _fetch_users(self, client: httpx.AsyncClient) -> dict[str, dict[str, Any]]:
        """Fetch all workspace users, returned as a lookup dict by user ID."""
        users: dict[str, dict[str, Any]] = {}
        cursor: str | None = None

        while True:
            params: dict[str, str | int] = {"limit": SLACK_PAGE_SIZE}
            if cursor:
                params["cursor"] = cursor

            response = await client.get("/users.list", params=params)
            response.raise_for_status()
            body = response.json()

            if not body.get("ok"):
                error = body.get("error", "unknown")
                raise RuntimeError(f"Slack users.list failed: {error}")

            for user in body.get("members", []):
                users[user["id"]] = user

            response_metadata = body.get("response_metadata", {})
            cursor = response_metadata.get("next_cursor")
            if not cursor:
                break

        return users

    @retry(
        retry=retry_if_exception_type(httpx.HTTPError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def _fetch_files(
        self,
        client: httpx.AsyncClient,
        ts_from: str | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch files with cursor pagination."""
        files: list[dict[str, Any]] = []
        cursor: str | None = None

        while True:
            params: dict[str, str | int] = {"limit": SLACK_PAGE_SIZE}
            if ts_from:
                params["ts_from"] = ts_from
            if cursor:
                params["cursor"] = cursor

            response = await client.get("/files.list", params=params)
            response.raise_for_status()
            body = response.json()

            if not body.get("ok"):
                error = body.get("error", "unknown")
                raise RuntimeError(f"Slack files.list failed: {error}")

            files.extend(body.get("files", []))

            response_metadata = body.get("response_metadata", {})
            cursor = response_metadata.get("next_cursor")
            if not cursor:
                break

        return files

    def _message_to_document(
        self,
        message: dict[str, Any],
        channel: dict[str, Any],
        users: dict[str, dict[str, Any]],
    ) -> ConnectorDocument:
        """Convert a Slack message dict to a ConnectorDocument."""
        ts = message.get("ts", "")
        user_id = message.get("user", "")
        user_info = users.get(user_id, {})

        # Build author info
        author_name = user_info.get("real_name") or user_info.get("name")
        author_email = user_info.get("profile", {}).get("email")

        # Build content — handle thread replies and message types
        msg_type = message.get("type", "message")
        text = message.get("text", "")
        thread_ts = message.get("thread_ts")

        if thread_ts and thread_ts != ts:
            title = f"Thread reply in #{channel.get('name', 'unknown')}"
        else:
            title = f"Message in #{channel.get('name', 'unknown')}"

        # Include thread context if present
        reply_count = message.get("reply_count", 0)
        if reply_count > 0:
            text = f"{text}\n\n[Thread with {reply_count} replies]"

        # Build external URL
        channel_id = channel.get("id", "")
        external_url = None
        if channel_id and ts:
            external_url = (
                f"https://app.slack.com/client/{self.config.get('team_id', '')}/{channel_id}/{ts}"
            )

        # Build metadata
        metadata: dict[str, Any] = {
            "channel_id": channel_id,
            "channel_name": channel.get("name", ""),
            "message_ts": ts,
            "message_type": msg_type,
            "thread_ts": thread_ts,
            "user_id": user_id,
        }
        if message.get("files"):
            metadata["attached_files"] = [
                {"id": f["id"], "name": f.get("name"), "mimetype": f.get("mimetype")}
                for f in message["files"]
            ]

        return ConnectorDocument(
            external_id=f"{channel_id}_{ts}",
            title=title,
            content=text,
            content_type="markdown",
            external_url=external_url,
            author_name=author_name,
            author_email=author_email,
            source_created_at=_ts_to_datetime(ts),
            source_updated_at=_ts_to_datetime(ts),
            metadata=metadata,
        )

    def _file_to_document(
        self,
        file_info: dict[str, Any],
        users: dict[str, dict[str, Any]],
    ) -> ConnectorDocument:
        """Convert a Slack file dict to a ConnectorDocument."""
        file_id = file_info.get("id", "")
        user_id = file_info.get("user", "")
        user_info = users.get(user_id, {})

        author_name = user_info.get("real_name") or user_info.get("name")
        author_email = user_info.get("profile", {}).get("email")

        title = file_info.get("title") or file_info.get("name", "Untitled file")
        external_url = file_info.get("url_private") or file_info.get("permalink")

        created_ts = file_info.get("created")
        updated_ts = file_info.get("timestamp") or created_ts

        metadata: dict[str, Any] = {
            "file_id": file_id,
            "mimetype": file_info.get("mimetype"),
            "size": file_info.get("size"),
            "channels": file_info.get("channels", []),
            "is_public": file_info.get("is_public", False),
        }

        return ConnectorDocument(
            external_id=f"file_{file_id}",
            title=title,
            content=file_info.get("title", "") or "",
            content_type="structured",
            external_url=external_url,
            author_name=author_name,
            author_email=author_email,
            source_created_at=_ts_to_datetime(str(created_ts)) if created_ts else None,
            source_updated_at=_ts_to_datetime(str(updated_ts)) if updated_ts else None,
            metadata=metadata,
        )

    # ------------------------------------------------------------------
    # Sync
    # ------------------------------------------------------------------

    async def full_sync(self, access_token: str) -> SyncResult:
        """Fetch all channels, messages, users, and files from Slack."""
        client = self._get_client(access_token)
        errors: list[str] = []
        items_found = 0
        items_processed = 0
        items_failed = 0
        latest_ts: str | None = None
        documents: list[ConnectorDocument] = []

        try:
            # 1. Fetch all users first (needed for author resolution)
            users = await self._fetch_users(client)

            # 2. Fetch all channels
            channels = await self._fetch_conversations(client)

            # 3. Fetch history for each channel
            for channel in channels:
                channel_id = channel["id"]
                try:
                    messages = await self._fetch_history(client, channel_id)
                    items_found += len(messages)

                    for msg in messages:
                        try:
                            doc = self._message_to_document(msg, channel, users)
                            documents.append(doc)
                            # Track latest timestamp for watermark
                            msg_ts = msg.get("ts", "")
                            if msg_ts and (latest_ts is None or msg_ts > latest_ts):
                                latest_ts = msg_ts
                            items_processed += 1
                        except Exception as exc:
                            items_failed += 1
                            errors.append(f"Failed to process message {msg.get('ts')}: {exc}")

                except Exception as exc:
                    errors.append(f"Failed to fetch history for channel {channel_id}: {exc}")

            # 4. Fetch files
            try:
                files = await self._fetch_files(client)
                items_found += len(files)
                for file_info in files:
                    try:
                        doc = self._file_to_document(file_info, users)
                        documents.append(doc)
                        file_ts = file_info.get("created")
                        if file_ts:
                            file_ts_str = str(file_ts)
                            if latest_ts is None or file_ts_str > latest_ts:
                                latest_ts = file_ts_str
                        items_processed += 1
                    except Exception as exc:
                        items_failed += 1
                        errors.append(f"Failed to process file {file_info.get('id')}: {exc}")
            except Exception as exc:
                errors.append(f"Failed to fetch files: {exc}")

        except Exception as exc:
            errors.append(f"Full sync failed: {exc}")
        finally:
            await self._close_client()

        return SyncResult(
            items_found=items_found,
            items_processed=items_processed,
            items_failed=items_failed,
            new_watermark=latest_ts,
            errors=errors if errors else None,
            documents=documents or None,
        )

    async def incremental_sync(self, access_token: str, watermark: str | None) -> SyncResult:
        """Fetch only messages and files changed since the watermark timestamp."""
        client = self._get_client(access_token)
        errors: list[str] = []
        items_found = 0
        items_processed = 0
        items_failed = 0
        latest_ts: str | None = watermark
        documents: list[ConnectorDocument] = []

        try:
            # Fetch users for author resolution
            users = await self._fetch_users(client)

            # Fetch channels
            channels = await self._fetch_conversations(client)

            # Fetch only new messages per channel using oldest=watermark
            for channel in channels:
                channel_id = channel["id"]
                try:
                    messages = await self._fetch_history(client, channel_id, oldest=watermark)
                    items_found += len(messages)

                    for msg in messages:
                        try:
                            doc = self._message_to_document(msg, channel, users)
                            documents.append(doc)
                            msg_ts = msg.get("ts", "")
                            if msg_ts and (latest_ts is None or msg_ts > latest_ts):
                                latest_ts = msg_ts
                            items_processed += 1
                        except Exception as exc:
                            items_failed += 1
                            errors.append(f"Failed to process message {msg.get('ts')}: {exc}")

                except Exception as exc:
                    errors.append(f"Failed to fetch history for channel {channel_id}: {exc}")

            # Fetch new files since watermark
            try:
                files = await self._fetch_files(client, ts_from=watermark)
                items_found += len(files)
                for file_info in files:
                    try:
                        doc = self._file_to_document(file_info, users)
                        documents.append(doc)
                        file_ts = file_info.get("created")
                        if file_ts:
                            file_ts_str = str(file_ts)
                            if latest_ts is None or file_ts_str > latest_ts:
                                latest_ts = file_ts_str
                        items_processed += 1
                    except Exception as exc:
                        items_failed += 1
                        errors.append(f"Failed to process file {file_info.get('id')}: {exc}")
            except Exception as exc:
                errors.append(f"Failed to fetch files: {exc}")

        except Exception as exc:
            errors.append(f"Incremental sync failed: {exc}")
        finally:
            await self._close_client()

        return SyncResult(
            items_found=items_found,
            items_processed=items_processed,
            items_failed=items_failed,
            new_watermark=latest_ts,
            errors=errors if errors else None,
            documents=documents or None,
        )

    # ------------------------------------------------------------------
    # Webhooks
    # ------------------------------------------------------------------

    def verify_webhook_signature(self, payload: bytes, signature: str, secret: str) -> bool:
        """Verify the HMAC-SHA256 signature on an incoming Slack webhook.

        Slack sends: X-Slack-Signature = v0={timestamp}:{hash}
        We compute: HMAC-SHA256(secret, "v0:{timestamp}:{body}")
        """
        try:
            # Parse the signature: v0=timestamp:hash
            if not signature.startswith("v0="):
                return False

            parts = signature[3:].split(":", 1)
            if len(parts) != 2:
                return False

            timestamp, provided_hash = parts

            # Build the signature base string
            sig_basestring = f"v0:{timestamp}:{payload.decode('utf-8')}"

            # Compute HMAC-SHA256
            computed = hmac.new(
                secret.encode("utf-8"),
                sig_basestring.encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()

            # Constant-time comparison to prevent timing attacks
            return secrets.compare_digest(f"v0={computed}", signature)

        except Exception:
            return False

    async def process_webhook(self, payload: dict[str, Any], headers: dict[str, str]) -> SyncResult:
        """Process an incoming Slack webhook event.

        Slack requires acknowledgment within 3 seconds. This method
        converts the event payload into ConnectorDocument(s) for sync.
        """
        errors: list[str] = []
        items_found = 0
        items_processed = 0
        items_failed = 0
        documents: list[ConnectorDocument] = []

        try:
            event_type = payload.get("type")
            event = payload.get("event", {})
            event_subtype = event.get("subtype")

            # Handle URL verification challenge (Slack sends this when configuring webhooks)
            if event_type == "url_verification":
                return SyncResult(
                    items_found=0,
                    items_processed=0,
                    items_failed=0,
                    new_watermark=None,
                )

            # Handle message events
            if event_type == "event_callback" and event.get("type") == "message":
                # Skip bot messages if configured
                if self.config.get("skip_bot_messages", True) and event.get("bot_id"):
                    return SyncResult(
                        items_found=0,
                        items_processed=0,
                        items_failed=0,
                        new_watermark=None,
                    )

                items_found = 1
                channel_id = event.get("channel", "")
                event.get("ts", "")

                # Build a minimal channel dict for document conversion
                channel = {"id": channel_id, "name": channel_id}
                users: dict[str, dict[str, Any]] = {}

                try:
                    doc = self._message_to_document(event, channel, users)
                    documents.append(doc)
                    items_processed = 1
                except Exception as exc:
                    items_failed = 1
                    errors.append(f"Failed to process webhook message: {exc}")

            # Handle file share events
            elif event_type == "event_callback" and event_subtype == "file_share":
                items_found = 1
                files = event.get("files", [])
                for file_info in files:
                    try:
                        doc = self._file_to_document(file_info, {})
                        documents.append(doc)
                        items_processed += 1
                    except Exception as exc:
                        items_failed += 1
                        errors.append(f"Failed to process webhook file: {exc}")

        except Exception as exc:
            errors.append(f"Webhook processing failed: {exc}")

        return SyncResult(
            items_found=items_found,
            items_processed=items_processed,
            items_failed=items_failed,
            new_watermark=payload.get("event", {}).get("ts"),
            errors=errors if errors else None,
            documents=documents or None,
        )

    # ------------------------------------------------------------------
    # Utility
    # ------------------------------------------------------------------

    @property
    def connector_type(self) -> str:
        """Return the connector type identifier."""
        return "slack"

    @property
    def rate_limit_config(self) -> dict[str, Any]:
        """Return rate limit configuration for Slack API.

        Slack uses tier-based rate limiting:
        - Tier 1: 1 request/second (conversations.history, conversations.replies)
        - Tier 2: 20 requests/minute (conversations.list, users.list, files.list)
        """
        return {
            "requests_per_second": SLACK_RATE_LIMIT_TIER1_RPS,
            "requests_per_minute": SLACK_RATE_LIMIT_TIER2_RPM,
            "max_retries": 3,
            "backoff_base": 2,
            "retry_on_status": [429],
        }

    @staticmethod
    def default_config() -> dict[str, Any]:
        """Return default Slack connector configuration."""
        return {
            "scopes": SLACK_SCOPES,
            "page_size": SLACK_PAGE_SIZE,
            "skip_bot_messages": True,
            "include_private_channels": True,
            "include_files": True,
            "webhook_timeout_seconds": SLACK_WEBHOOK_TIMEOUT_SECONDS,
        }
